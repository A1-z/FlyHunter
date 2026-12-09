"""FlyHunter 支付服务（支付宝 AI 网页应用收款 · webpay）。

职责：
1. POST /api/orders        创建待支付订单（前端/Agent 调用）
2. GET  /pay/<out_trade_no> 生成并返回支付宝收银台自动提交表单（顶层页面，非 iframe）
3. POST /alipay/notify     接收支付宝异步通知：验签 → 字段校验 → 幂等入库 → 返回 success
4. GET  /alipay/return     同步回跳结果页：验签 → 服务端查单 → 展示最终结果
5. GET  /orders/<no>/status JSON 状态查询，供前端轮询
6. GET  /api/orders        最近订单列表（调试/演示）

启动：
    python pay_server.py            # 默认 0.0.0.0:5001
"""

from __future__ import annotations

import os
import time
import uuid
from decimal import Decimal, InvalidOperation
from string import Template

from flask import Flask, Response, jsonify, redirect, request
from werkzeug.middleware.proxy_fix import ProxyFix

import alipay_config
import alipay_service as pay
import order_store
from web_ui import PAGE_HTML

app = Flask(__name__)
# 经反向代理/隧道（TLS 终止在隧道侧）时，信任转发头还原 scheme 与 host
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)


def _base_url() -> str:
    """还原外部可访问的站点地址。本机直连用 http；经隧道/反代的外部域名一律 https。"""
    host = request.host
    if host.startswith("127.0.0.1") or host.startswith("localhost"):
        return f"http://{host}"
    return f"https://{host}"

# 单笔金额合理区间（元），防止前端误传；演示收款单笔控制在 1 元以内
AMOUNT_MIN = Decimal("0.01")
AMOUNT_MAX = Decimal("1.00")

PAGE = Template("""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>FlyHunter · 支付宝支付</title>
<style>
body{margin:0;background:#0B1526;color:#E8EDF5;font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
display:flex;align-items:center;justify-content:center;min-height:100vh}
.card{background:#101E38;border:1px solid #23364F;border-radius:16px;padding:40px 44px;max-width:520px;width:88%;
box-shadow:0 20px 60px rgba(0,0,0,.45)}
h1{font-size:20px;margin:0 0 8px} .tag{color:#B8862E;font-size:12px;letter-spacing:2px;margin-bottom:18px}
.row{display:flex;justify-content:space-between;padding:10px 0;border-bottom:1px dashed #23364F;font-size:14px;color:#9FB0C7}
.row b{color:#E8EDF5;font-weight:600}
.amount{font-size:34px;color:#B8862E;margin:16px 0 4px}
.state{margin-top:22px;padding:12px 14px;border-radius:10px;font-size:14px;background:#16263F;color:#9FB0C7}
.ok{background:rgba(23,160,102,.14);color:#37D69B} .bad{background:rgba(214,76,76,.14);color:#FF8A8A}
a.back{display:inline-block;margin-top:18px;color:#7FA8FF;text-decoration:none;font-size:14px}
</style></head><body><div class="card">
<div class="tag">FLYHUNTER · 支付宝安全支付</div>
<h1>$title</h1>
<div class="amount">¥ $amount</div>
<div class="row"><span>订单号</span><b>$out_trade_no</b></div>
<div class="row"><span>商品</span><b>$subject</b></div>
<div class="state $cls">$state</div>
$extra
</div></body></html>""")


def _page(title, amount, out_trade_no, subject, state, cls="", extra=""):
    return PAGE.substitute(
        title=title, amount=amount, out_trade_no=out_trade_no,
        subject=subject, state=state, cls=cls, extra=extra,
    )


def _new_out_trade_no() -> str:
    return "FH" + time.strftime("%Y%m%d%H%M%S") + uuid.uuid4().hex[:6]


def _parse_amount(raw) -> Decimal | None:
    try:
        amount = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        return None
    if amount < AMOUNT_MIN or amount > AMOUNT_MAX:
        return None
    return amount.quantize(Decimal("0.01"))


@app.get("/healthz")
def healthz():
    cfg_ok = True
    detail = "ok"
    try:
        pay.get_config()
    except Exception as exc:
        cfg_ok = False
        detail = str(exc)[:120]
    return jsonify({"ok": cfg_ok, "service": "flyhunter-pay", "config": detail})


@app.post("/api/orders")
def create_order():
    """创建待支付订单。入参 JSON：subject（商品标题）、amount（金额字符串）。"""
    payload = request.get_json(silent=True) or {}
    subject = str(payload.get("subject", "")).strip()
    amount = _parse_amount(payload.get("amount"))

    if not subject:
        return jsonify({"ok": False, "error": "商品标题 subject 不能为空"}), 400
    if amount is None:
        return jsonify({"ok": False, "error": "金额非法：需在 0.01 ~ 1.00 元之间，两位小数"}), 400

    out_trade_no = _new_out_trade_no()
    order_store.create_order(out_trade_no, f"{amount:.2f}", subject)
    # 支付链接跟随当前请求的 Host（穿透/反代域名变化时自动适配）
    pay_url = f"{_base_url()}/pay/{out_trade_no}"
    return jsonify({
        "ok": True,
        "out_trade_no": out_trade_no,
        "amount": f"{amount:.2f}",
        "subject": subject,
        "pay_url": pay_url,
        "status": "CREATED",
    })


@app.get("/api/orders")
def list_orders():
    return jsonify({"ok": True, "orders": order_store.list_orders()})


@app.get("/")
def index():
    return Response(PAGE_HTML, mimetype="text/html")


@app.get("/pay/<out_trade_no>")
def pay_page(out_trade_no: str):
    order = order_store.get_order(out_trade_no)
    if order is None:
        return _page("订单不存在", "-", out_trade_no, "-", "未找到该订单，请回到应用重新发起支付。", "bad"), 404
    if order["status"] == "PAID":
        return redirect(f"/alipay/return?out_trade_no={out_trade_no}")

    # 页面跳转类接口返回 HTML 表单，直接整页返回给浏览器自动提交，
    # 不能用 URL 跳转（否则只会看到参数串）。
    return_url = pay.get_config().return_url
    form_html = pay.create_page_pay_form(
        out_trade_no=order["out_trade_no"],
        total_amount=order["amount"],
        subject=order["subject"],
        return_url=return_url,
    )
    return Response(form_html, mimetype="text/html")


@app.post("/alipay/notify")
def alipay_notify():
    # 支付宝通知是 POST 表单，不是 JSON
    params = request.form.to_dict(flat=True)
    try:
        if not pay.verify_notify(params):
            return Response("fail", mimetype="text/plain")

        cfg = pay.get_config()
        if params.get("app_id") != cfg.app_id:
            return Response("fail", mimetype="text/plain")

        out_trade_no = params.get("out_trade_no") or ""
        order = order_store.get_order(out_trade_no)
        if order is None:
            return Response("fail", mimetype="text/plain")

        # 金额与收款方校验，均以运行时配置为准
        if pay.amount_text(order["amount"]) != pay.amount_text(params.get("total_amount")):
            return Response("fail", mimetype="text/plain")
        seller_id = params.get("seller_id")
        if cfg.seller_id and seller_id and seller_id != cfg.seller_id:
            return Response("fail", mimetype="text/plain")

        first_time = order_store.record_notify_once(
            params.get("notify_id") or f"{out_trade_no}-{params.get('trade_no','')}-{params.get('trade_status','')}",
            out_trade_no,
            params.get("trade_no"),
            params.get("trade_status"),
            params,
        )
        if not first_time:
            return Response("success", mimetype="text/plain")

        trade_status = (params.get("trade_status") or "").upper()
        is_paid = trade_status in ("TRADE_SUCCESS", "TRADE_FINISHED")
        # 退款 / 关单 / 分账事件不是付款成功
        is_other_event = bool(params.get("out_biz_no") or params.get("gmt_refund") or params.get("refund_fee"))
        if is_paid and not is_other_event:
            order_store.mark_paid(out_trade_no, params.get("trade_no"), params.get("buyer_id"))
        elif trade_status == "TRADE_CLOSED":
            order_store.set_status(out_trade_no, "CLOSED")

        return Response("success", mimetype="text/plain")
    except Exception:
        # 异常只返回 fail，由支付宝按策略重试；不泄露内部细节
        return Response("fail", mimetype="text/plain")


@app.get("/alipay/return")
def alipay_return():
    params = request.args.to_dict(flat=True)
    out_trade_no = params.get("out_trade_no", "")
    if not out_trade_no:
        # 无订单上下文的中性状态：不暴露订单信息，也不判定支付成功
        return _page("等待支付结果", "-", "-", "-", "请从应用发起支付后再回到此页。")
    order = order_store.get_order(out_trade_no)
    if order is None:
        return _page("订单不存在", "-", out_trade_no or "-", "-", "未找到该订单。", "bad"), 404

    # 同步回跳参数不作为支付成功依据：先验签，再服务端主动查单
    sign_ok = pay.verify_return_params(params) if params.get("sign") else False
    state_text, cls = "正在确认支付结果…", ""
    try:
        result = pay.query_trade(out_trade_no=out_trade_no)
        status = pay.trade_status_of(result)
        if status == "PAID" and pay.amount_text(result.get("total_amount")) == pay.amount_text(order["amount"]):
            order_store.mark_paid(out_trade_no, result.get("trade_no"), result.get("buyer_user_id"))
            state_text, cls = "支付成功，服务已解锁 ✅", "ok"
        elif status == "WAIT_BUYER_PAY":
            state_text, cls = "订单已创建，等待支付", ""
        elif status == "CLOSED":
            order_store.set_status(out_trade_no, "CLOSED")
            state_text, cls = "订单已关闭", "bad"
        else:
            state_text, cls = "支付结果确认中，请稍后刷新本页或回到应用重试", ""
    except Exception:
        state_text, cls = "查单暂时失败，可回到应用点击「刷新支付状态」重试", "bad"

    extra = "" if sign_ok else '<div class="row"><span>回跳验签</span><b>未通过（已改用服务端查单确认）</b></div>'
    return _page("支付结果", order["amount"], out_trade_no, order["subject"], state_text, cls, extra)


@app.get("/orders/<out_trade_no>/status")
def order_status(out_trade_no: str):
    order = order_store.get_order(out_trade_no)
    if order is None:
        return jsonify({"found": False}), 404
    return jsonify({"found": True, "order": order})


@app.post("/api/orders/<out_trade_no>/close")
def close_order(out_trade_no: str):
    """关闭未支付订单；已支付订单不可关闭。"""
    order = order_store.get_order(out_trade_no)
    if order is None:
        return jsonify({"ok": False, "error": "订单不存在"}), 404
    if order["status"] == "PAID":
        return jsonify({"ok": False, "error": "订单已支付，不能关闭"}), 400
    if order["status"] == "CLOSED":
        return jsonify({"ok": True, "status": "CLOSED", "message": "订单已关闭"}), 200

    try:
        result = pay.close_trade(out_trade_no=out_trade_no, trade_no=order.get("trade_no"))
    except Exception as exc:
        return jsonify({"ok": False, "error": f"关单请求异常：{exc}"}), 502

    code = str(result.get("code", ""))
    sub_code = str(result.get("sub_code", ""))
    # 网关成功，或订单本就不存在（视为已关闭）
    if code == "10000" or sub_code.upper().endswith("TRADE_NOT_EXIST"):
        order_store.set_status(out_trade_no, "CLOSED")
        return jsonify({"ok": True, "status": "CLOSED", "message": "订单已关闭"}), 200

    return jsonify({
        "ok": False,
        "error": result.get("sub_msg") or result.get("msg") or "关单失败",
        "result": result,
    }), 502


@app.post("/api/orders/<out_trade_no>/refund")
def refund_order(out_trade_no: str):
    """申请退款；仅已支付订单可退，金额不超过实付，退款请求号幂等复用。"""
    order = order_store.get_order(out_trade_no)
    if order is None:
        return jsonify({"ok": False, "error": "订单不存在"}), 404
    if order["status"] != "PAID":
        return jsonify({"ok": False, "error": "订单未支付，不能退款"}), 400
    if order["refund_status"] == "REFUND_SUCCESS":
        return jsonify({"ok": False, "error": "该订单已退款，请勿重复申请"}), 409

    payload = request.get_json(silent=True) or {}
    refund_amount = _parse_amount(payload.get("refund_amount") or order["amount"])
    if refund_amount is None:
        return jsonify({"ok": False, "error": "退款金额非法：需在 0.01 ~ 1.00 元之间"}), 400
    if refund_amount > Decimal(order["amount"]):
        return jsonify({"ok": False, "error": "退款金额不能超过实付金额"}), 400

    # 复用已有退款请求号，保证支付宝侧幂等，避免重复退款
    out_request_no = order.get("out_request_no") or (
        "RF" + time.strftime("%Y%m%d%H%M%S") + uuid.uuid4().hex[:6]
    )
    reason = str(payload.get("reason") or "用户申请退款").strip()

    try:
        result = pay.refund(
            out_trade_no=out_trade_no,
            refund_amount=f"{refund_amount:.2f}",
            out_request_no=out_request_no,
            trade_no=order.get("trade_no"),
            refund_reason=reason,
        )
    except Exception as exc:
        return jsonify({"ok": False, "error": f"退款请求异常：{exc}"}), 502

    order_store.save_out_request_no(out_trade_no, out_request_no)

    code = str(result.get("code", ""))
    refund_status = str(result.get("refund_status", "")).upper()
    success = code == "10000" and (refund_status == "REFUND_SUCCESS" or result.get("fund_change") == "Y")

    if success:
        order_store.mark_refunded(out_trade_no, f"{refund_amount:.2f}", out_request_no)
        return jsonify({
            "ok": True,
            "status": "REFUND_SUCCESS",
            "refund_amount": f"{refund_amount:.2f}",
            "trade_no": result.get("trade_no"),
            "out_request_no": out_request_no,
        }), 200

    order_store.set_refund_status(out_trade_no, "REFUND_FAILED")
    return jsonify({
        "ok": False,
        "error": result.get("sub_msg") or result.get("msg") or "退款失败",
        "result": result,
    }), 502


@app.get("/api/orders/<out_trade_no>/refund/query")
def refund_query(out_trade_no: str):
    """查询退款状态（基于退款请求号）。"""
    order = order_store.get_order(out_trade_no)
    if order is None:
        return jsonify({"ok": False, "error": "订单不存在"}), 404
    if not order.get("out_request_no"):
        return jsonify({"ok": False, "error": "该订单尚无退款请求号"}), 400

    result = pay.refund_query(out_trade_no, order["out_request_no"])
    return jsonify({"ok": True, "order": order, "result": result})


if __name__ == "__main__":
    order_store.init_db()
    host = os.getenv("FLYHUNTER_PAY_HOST", "0.0.0.0")
    # 云端平台（Render/Railway 等）会注入 PORT；本地用 FLYHUNTER_PAY_PORT，默认 5001
    port = int(os.getenv("PORT") or os.getenv("FLYHUNTER_PAY_PORT", "5001"))
    app.run(host=host, port=port)
