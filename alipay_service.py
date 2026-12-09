"""支付宝统一收单接口封装（AI 网页应用收款 / webpay）。

接口清单：
- alipay.trade.page.pay           下单并跳转支付（页面跳转类，必须 page_execute）
- alipay.trade.query              交易查询（支付结果兜底确认）
- alipay.trade.refund             退款
- alipay.trade.fastpay.refund.query 退款查询
- alipay.trade.close              关闭未支付交易

SDK：alipay-sdk-python
"""

from __future__ import annotations

import json
import logging
import re
from decimal import Decimal, InvalidOperation

from alipay.aop.api.AlipayClientConfig import AlipayClientConfig
from alipay.aop.api.DefaultAlipayClient import DefaultAlipayClient
from alipay.aop.api.domain.AlipayTradeCloseModel import AlipayTradeCloseModel
from alipay.aop.api.domain.AlipayTradeFastpayRefundQueryModel import AlipayTradeFastpayRefundQueryModel
from alipay.aop.api.domain.AlipayTradePagePayModel import AlipayTradePagePayModel
from alipay.aop.api.domain.AlipayTradeQueryModel import AlipayTradeQueryModel
from alipay.aop.api.domain.AlipayTradeRefundModel import AlipayTradeRefundModel
from alipay.aop.api.request.AlipayTradeCloseRequest import AlipayTradeCloseRequest
from alipay.aop.api.request.AlipayTradeFastpayRefundQueryRequest import AlipayTradeFastpayRefundQueryRequest
from alipay.aop.api.request.AlipayTradePagePayRequest import AlipayTradePagePayRequest
from alipay.aop.api.request.AlipayTradeQueryRequest import AlipayTradeQueryRequest
from alipay.aop.api.request.AlipayTradeRefundRequest import AlipayTradeRefundRequest
from alipay.aop.api.util.SignatureUtils import get_sign_content, verify_with_rsa

from alipay_config import AlipayConfig, get_config

logger = logging.getLogger("alipay_service")

PRODUCT_CODE = "FAST_INSTANT_TRADE_PAY"  # 网站支付固定值

_client: DefaultAlipayClient | None = None


def build_client(cfg: AlipayConfig | None = None) -> DefaultAlipayClient:
    """按当前配置构造 SDK 客户端；沙箱与生产只切换配置。"""
    global _client
    if _client is not None and cfg is None:
        return _client

    cfg = cfg or get_config()
    client_config = AlipayClientConfig()
    client_config.server_url = cfg.gateway
    client_config.app_id = cfg.app_id
    client_config.app_private_key = cfg.app_private_key   # PKCS#1 裸 base64
    client_config.alipay_public_key = cfg.alipay_public_key
    client_config.charset = cfg.charset
    client_config.sign_type = cfg.sign_type
    client_config.timeout = 15
    client = DefaultAlipayClient(alipay_client_config=client_config)
    if cfg is None:
        _client = client
    return client


def _extract_node(resp_text: str, method: str) -> dict:
    """从异常携带的响应报文里解析出对应业务节点（验签降级用）。"""
    node_key = method.replace(".", "_") + "_response"
    try:
        data = json.loads(resp_text)
        node = data.get(node_key)
        if isinstance(node, dict):
            return node
        return {"raw": data}
    except (ValueError, TypeError):
        return {"raw": resp_text[:500]}


def _as_dict(resp) -> dict:
    """统一把 SDK 响应转成普通字典（该 SDK 的 execute() 返回 JSON 字符串）。"""
    if isinstance(resp, dict):
        return dict(resp)
    if isinstance(resp, (str, bytes)):
        try:
            data = json.loads(resp)
            return data if isinstance(data, dict) else {"raw": data}
        except (ValueError, TypeError):
            return {"raw": resp}
    if hasattr(resp, "__dict__"):
        return {key.lstrip("_"): value for key, value in vars(resp).items()}
    return {"raw": resp}


def _post_safe(request, method: str) -> dict:
    """发起同步调用；响应验签失败时从异常报文降级解析业务节点，不直接崩。"""
    try:
        return _as_dict(build_client().execute(request))
    except Exception as exc:  # ResponseException 或网络异常
        msg = str(exc)
        # 异常消息里通常带原始响应 JSON，尝试降级解析
        match = re.search(r"\{.*\}", msg, re.S)
        if match:
            logger.warning("响应验签/解析降级：%s", msg[:200])
            node = _extract_node(match.group(0), method)
            return node
        raise


def _ok(result: dict) -> bool:
    return str(result.get("code")) == "10000"


def create_page_pay_form(
    out_trade_no: str,
    total_amount: str,
    subject: str,
    return_url: str | None = None,
    notify_url: str | None = None,
    http_method: str = "POST",
) -> str:
    """生成支付宝收银台自动提交表单（HTML 字符串）。

    alipay.trade.page.pay 属于页面跳转类接口，必须用 page_execute()；
    用 execute() 拿不到可用支付表单。
    """
    cfg = get_config()
    request = AlipayTradePagePayRequest()

    resolved_notify = notify_url if notify_url is not None else cfg.notify_url
    if resolved_notify:
        request.notify_url = resolved_notify  # 没有公网地址时不传，由查单兜底

    request.return_url = return_url or cfg.return_url

    model = AlipayTradePagePayModel()
    model.out_trade_no = out_trade_no
    model.total_amount = total_amount
    model.subject = subject
    model.product_code = PRODUCT_CODE
    request.biz_model = model

    return build_client().page_execute(request, http_method=http_method)


def query_trade(out_trade_no: str | None = None, trade_no: str | None = None) -> dict:
    """查询交易。SDK 调用成功只代表查询成功，业务状态需自行映射。"""
    model = AlipayTradeQueryModel()
    if trade_no:
        model.trade_no = trade_no
    else:
        model.out_trade_no = out_trade_no
    request = AlipayTradeQueryRequest()
    request.biz_model = model
    return _post_safe(request, "alipay.trade.query")


def refund(
    out_trade_no: str,
    refund_amount: str,
    out_request_no: str,
    trade_no: str | None = None,
    refund_reason: str | None = None,
) -> dict:
    """退款。同一次退款重试必须复用原 out_request_no，防止重复退款。"""
    model = AlipayTradeRefundModel()
    if trade_no:
        model.trade_no = trade_no
    else:
        model.out_trade_no = out_trade_no
    model.refund_amount = refund_amount
    model.out_request_no = out_request_no
    if refund_reason:
        model.refund_reason = refund_reason
    request = AlipayTradeRefundRequest()
    request.biz_model = model
    return _post_safe(request, "alipay.trade.refund")


def refund_query(out_trade_no: str, out_request_no: str) -> dict:
    """退款查询。只有 refund_status=REFUND_SUCCESS 才算退款成功。"""
    model = AlipayTradeFastpayRefundQueryModel()
    model.out_trade_no = out_trade_no
    model.out_request_no = out_request_no
    request = AlipayTradeFastpayRefundQueryRequest()
    request.biz_model = model
    return _post_safe(request, "alipay.trade.fastpay.refund.query")


def close_trade(out_trade_no: str | None = None, trade_no: str | None = None) -> dict:
    """关闭未支付交易；关闭后不可继续支付。"""
    model = AlipayTradeCloseModel()
    if trade_no:
        model.trade_no = trade_no
    else:
        model.out_trade_no = out_trade_no
    request = AlipayTradeCloseRequest()
    request.biz_model = model
    return _post_safe(request, "alipay.trade.close")


def verify_notify(params: dict) -> bool:
    """异步通知验签：使用当前 SDK 的签名工具，不手写 RSA 实现。"""
    data = {k: v for k, v in params.items() if k not in ("sign", "sign_type")}
    sign = params.get("sign")
    if not sign:
        return False
    content = get_sign_content(data)
    return verify_with_rsa(get_config().alipay_public_key, content.encode("utf-8"), sign)


def verify_return_params(params: dict) -> bool:
    """同步回跳参数验签（口径与异步通知一致）。"""
    return verify_notify(params)


def amount_text(value) -> str | None:
    """金额规范化到两位小数字符串，用于比较。"""
    if value is None:
        return None
    try:
        return f"{Decimal(str(value).strip()):.2f}"
    except (InvalidOperation, ValueError):
        return None


def trade_status_of(result: dict) -> str:
    """把查询响应映射成业务状态：PAID / WAIT_BUYER_PAY / CLOSED / UNKNOWN。"""
    if not _ok(result):
        return "UNKNOWN"
    status = (result.get("trade_status") or "").upper()
    if status in ("TRADE_SUCCESS", "TRADE_FINISHED"):
        return "PAID"
    if status == "WAIT_BUYER_PAY":
        return "WAIT_BUYER_PAY"
    if status == "TRADE_CLOSED":
        return "CLOSED"
    return "UNKNOWN"
