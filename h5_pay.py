# -*- coding: utf-8 -*-
"""
【备选脚本】手机网站支付 alipay.trade.wap.pay 直连。
主链路（建单 → 收银台 → 通知 → 回跳 → 查单）见 pay_server.py / app.py。
本脚本纯标准库 + pycryptodome 手写 RSA2 签名，不依赖 alipay-sdk-python。

依赖安装：
    pip install pycryptodome

运行：
    python alipay_wap_pay.py          # 打印可跳转的 H5 长链接 + 生成 POST 表单
    python alipay_wap_pay.py --query  # 查询上一笔订单，拿到 28 位交易号

安全提示：私钥不要硬编码进要提交的仓库，可用环境变量 ALIPAY_APP_PRIVATE_KEY 传入。
"""

import argparse
import base64
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime

from Crypto.Hash import SHA256
from Crypto.PublicKey import RSA
from Crypto.Signature import pkcs1_15

# ============================ 变量区：改这里 ============================
APP_ID = "9021000173681301"          # 你的 APPID

# 应用私钥：PKCS8(-----BEGIN PRIVATE KEY-----) 或 PKCS1(-----BEGIN RSA PRIVATE KEY-----) 都支持
# 去掉头尾标记、只留 base64 也可以，脚本会自动补
# 私钥从环境变量 ALIPAY_APP_PRIVATE_KEY 读取，不要把真实私钥硬编码进提交仓库。
APP_PRIVATE_KEY = os.environ.get("ALIPAY_APP_PRIVATE_KEY", "")

# 支付宝公钥：用于校验异步通知/返回参数，本脚本的支付发起环节不强制使用
ALIPAY_PUBLIC_KEY = """-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAqNL+zI8KQEy+T6O/232UUGmYv23493+lfg7xb6g3LIsCJPR76dAxbMCuRARyZR+2Tyqwq1DWxRly3fKO9ZuL4yTU47LmEMrLe2cGK6tJ80nKZWFl7R1cLbMvx81GgQarn5zqGaCAXyHN28jUhchOEu/CsPZ5PtNGWaCc1ZqwjIoLlBzFH6S3gknedhD2YKhADBTsQjPh0ljOiv33k3maaCXvbr80wkDkGDlilsPGmFtPXZE7xgJtHiuDevd3eVg2VfCEpyoCqT6NBWkjIgF4BzPL9V8VvJszQwXEDE4ZsO7JZAG5ZX45IdhW4kmGMPv/5yqK2P/B8zAvTlU62vwKDQIDAQAB-----END PUBLIC KEY-----"""

# ---------- 环境开关：没有企业资质就先跑沙箱 ----------
# True  = 沙箱（个人实名账号即可，支持 wap.pay，trade_no 同样是 28 位）
# False = 生产环境（必须企业/个体户签约手机网站支付）
USE_SANDBOX = True

GATEWAY_PROD = "https://openapi.alipay.com/gateway.do"
GATEWAY_SANDBOX = "https://openapi-sandbox.dl.alipaydev.com/gateway.do"
GATEWAY = GATEWAY_SANDBOX if USE_SANDBOX else GATEWAY_PROD

NOTIFY_URL = ""   # 可选：异步通知地址，必须公网可访问（本机调试可留空）
RETURN_URL = ""   # 可选：支付完成后浏览器跳回的页面

TOTAL_AMOUNT = "0.01"
SUBJECT = "FlyHunter测试"
# =======================================================================


# ------------------------------ 密钥处理 ------------------------------
def _to_pem(raw: str, label: str) -> str:
    """把裸 base64 或者不完整的 PEM 补成标准 PEM 格式"""
    raw = (raw or "").strip()
    if "-----BEGIN" in raw:
        return raw if raw.endswith("\n") else raw + "\n"
    body = "".join(raw.split())
    lines = "\n".join(body[i:i + 64] for i in range(0, len(body), 64))
    return "-----BEGIN %s-----\n%s\n-----END %s-----\n" % (label, lines, label)


def load_private_key(raw: str) -> RSA.RsaKey:
    """兼容 PKCS8 / PKCS1 两种私钥格式"""
    for label in ("PRIVATE KEY", "RSA PRIVATE KEY"):
        try:
            return RSA.import_key(_to_pem(raw, label))
        except (ValueError, IndexError, TypeError):
            continue
    raise ValueError("应用私钥解析失败：请确认是从支付宝密钥工具导出的、未加密的 PEM 私钥")


def load_public_key(raw: str) -> RSA.RsaKey:
    return RSA.import_key(_to_pem(raw, "PUBLIC KEY"))


# ------------------------------ 签名逻辑 ------------------------------
def build_sign_content(params: dict) -> str:
    """
    待签名串规则：
      1. 去掉 sign 字段
      2. 去掉空值（None / 空字符串）
      3. 按参数名 ASCII 字典序升序
      4. 拼成 k1=v1&k2=v2，注意：这里用的是【原始值】，不做 URL 编码
    """
    items = sorted(
        (k, v) for k, v in params.items()
        if k != "sign" and v is not None and str(v) != ""
    )
    return "&".join("%s=%s" % (k, v) for k, v in items)


def rsa2_sign(content: str, private_key: RSA.RsaKey) -> str:
    """SHA256withRSA 签名，返回 base64 字符串"""
    digest = SHA256.new(content.encode("utf-8"))
    signature = pkcs1_15.new(private_key).sign(digest)
    return base64.b64encode(signature).decode("ascii")


def rsa2_verify(content: str, signature_b64: str, public_key: RSA.RsaKey) -> bool:
    """验签（异步通知、同步返回、查询响应都可以用）"""
    try:
        digest = SHA256.new(content.encode("utf-8"))
        pkcs1_15.new(public_key).verify(digest, base64.b64decode(signature_b64))
        return True
    except (ValueError, TypeError):
        return False


# ------------------------------ 组装请求 ------------------------------
def new_out_trade_no() -> str:
    """商户订单号：必须全局唯一，这里用时间戳 + 微秒防重"""
    return "FLY%d%03d" % (int(time.time()), int(time.time() * 1000) % 1000)


def build_common_params(method: str) -> dict:
    params = {
        "app_id": APP_ID,
        "method": method,
        "format": "JSON",
        "charset": "utf-8",
        "sign_type": "RSA2",
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "version": "1.0",
        "notify_url": NOTIFY_URL,
        "return_url": RETURN_URL,
    }
    return {k: v for k, v in params.items() if v not in (None, "")}


def build_wap_pay_url(out_trade_no: str) -> str:
    """生成手机网站支付的跳转 URL"""
    biz_content = {
        "out_trade_no": out_trade_no,
        "total_amount": TOTAL_AMOUNT,
        "subject": SUBJECT,
        "product_code": "QUICK_WAP_WAY",   # 手机网站支付固定值
    }

    params = build_common_params("alipay.trade.wap.pay")
    params["biz_content"] = json.dumps(
        biz_content, ensure_ascii=False, separators=(",", ":")
    )

    private_key = load_private_key(APP_PRIVATE_KEY)
    params["sign"] = rsa2_sign(build_sign_content(params), private_key)

    # 生成 URL 时才做 URL 编码（quote_plus 会把空格变 +，支付宝接受）
    return GATEWAY + "?" + urllib.parse.urlencode(
        params, quote_via=urllib.parse.quote_plus
    )


def build_html_form(out_trade_no: str) -> str:
    """支付宝官方返回的就是 POST 自提交表单，这里手动构造一份"""
    biz_content = {
        "out_trade_no": out_trade_no,
        "total_amount": TOTAL_AMOUNT,
        "subject": SUBJECT,
        "product_code": "QUICK_WAP_WAY",
    }
    params = build_common_params("alipay.trade.wap.pay")
    params["biz_content"] = json.dumps(
        biz_content, ensure_ascii=False, separators=(",", ":")
    )
    private_key = load_private_key(APP_PRIVATE_KEY)
    params["sign"] = rsa2_sign(build_sign_content(params), private_key)

    inputs = "\n".join(
        '  <input type="hidden" name="%s" value="%s" />'
        % (k, str(v).replace("&", "&amp;").replace('"', "&quot;")
                          .replace("<", "&lt;").replace(">", "&gt;"))
        for k, v in params.items()
    )
    return (
        '<!DOCTYPE html>\n<html><head><meta charset="utf-8" />'
        '<title>FlyHunter 支付</title></head>\n'
        '<body onload="document.forms[0].submit()">\n'
        '<form action="%s" method="POST">\n%s\n'
        '  <button type="submit">前往支付</button>\n</form>\n</body></html>'
        % (GATEWAY, inputs)
    )


# ------------------------------ 查单：拿 28 位交易号 ------------------------------
def alipay_post(method: str, biz_content: dict, need_sign_verify: bool = False) -> dict:
    """向网关发一个 POST 请求，返回业务响应体"""
    params = build_common_params(method)
    params["biz_content"] = json.dumps(
        biz_content, ensure_ascii=False, separators=(",", ":")
    )
    private_key = load_private_key(APP_PRIVATE_KEY)
    params["sign"] = rsa2_sign(build_sign_content(params), private_key)

    body = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(
        GATEWAY, data=body, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded;charset=utf-8"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read().decode("utf-8")

    data = json.loads(raw)

    # 响应节点名形如 alipay_trade_query_response
    node_key = method.replace(".", "_") + "_response"
    node = data.get(node_key)
    if node is None:
        raise RuntimeError("网关返回异常：%s" % raw[:500])

    # 可选：校验响应签名
    if need_sign_verify and data.get("sign"):
        content = raw[raw.index("{", raw.index(node_key)): raw.rindex("}") + 1]
        try:
            pub = load_public_key(ALIPAY_PUBLIC_KEY)
            if not rsa2_verify(content, data["sign"], pub):
                print("[warn] 响应验签未通过，请检查 ALIPAY_PUBLIC_KEY 是否为支付宝公钥")
        except Exception as exc:
            print("[warn] 响应验签跳过：%s" % exc)

    return node


def query_trade(out_trade_no: str) -> dict:
    return alipay_post("alipay.trade.query", {"out_trade_no": out_trade_no}, True)


# ------------------------------ 错误诊断 ------------------------------
HINTS = {
    "40006": "ISV权限不足：该 APPID 没有签约这个接口。wap.pay 必须有企业/个体户资质并签约，个人号请改用沙箱（USE_SANDBOX=True）。",
    "40001": "参数缺失或格式错误，先看 sub_msg。",
    "40002": "签名验证失败：私钥与 APPID 不配对，或私钥复制时丢了字符。",
    "40004": "业务处理失败，常见是订单不存在（说明签名和权限都没问题）。",
    "20000": "服务不可用，稍后重试或检查网关地址是否与环境匹配。",
}


def explain(node: dict) -> None:
    code = str(node.get("code", ""))
    sub_code = str(node.get("sub_code", ""))
    print("\n[诊断] code=%s  sub_code=%s" % (code, sub_code))
    low = sub_code.lower()
    if "invalid-app-id" in low:
        print("  → APPID 无效：填错，或者生产/沙箱的 APPID 混用了（沙箱必须配沙箱 APPID）。")
    elif "insufficient" in low or code == "40006":
        print("  → " + HINTS["40006"])
    elif "sign" in low:
        print("  → 签名验证失败：私钥与 APPID 不配对，或私钥复制时丢了字符。")
    elif code == "10000":
        print("  → 调用成功，签名链路完全正常。")
    elif code in HINTS:
        print("  → " + HINTS[code])


def self_check() -> int:
    """用一次极轻量的查单请求探测：签名是否有效、APPID 是否有权限"""
    print("正在自检（环境：%s）..." % ("沙箱" if USE_SANDBOX else "生产"))
    print("网关：%s" % GATEWAY)
    try:
        node = alipay_post("alipay.trade.query", {"out_trade_no": "SELFCHECK0001"}, False)
    except Exception as exc:
        print("[失败] 请求没能发出：%s" % exc)
        print("  检查：网络能否访问外网、网关地址是否写对。")
        return 1
    explain(node)
    if str(node.get("sub_code", "")).upper().endswith("TRADE_NOT_EXIST"):
        print("\n[结论] 通过。签名正确、APPID 有权调用，只是这个订单号不存在（预期行为）。")
        return 0
    return 0


# ------------------------------ 主流程 ------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(description="支付宝手机网站支付直连测试")
    parser.add_argument("--query", metavar="OUT_TRADE_NO",
                        help="查询指定商户订单号，成功后可拿到 28 位支付宝交易号")
    parser.add_argument("--html", action="store_true",
                        help="同时把 POST 表单写成本地 pay.html")
    parser.add_argument("--check", action="store_true",
                        help="只做自检：验证 APPID / 私钥 / 接口权限是否可用")
    args = parser.parse_args()

    if args.check:
        return self_check()

    if args.query:
        node = query_trade(args.query)
        print("查询结果：")
        print(json.dumps(node, ensure_ascii=False, indent=2))
        if node.get("code") == "10000" and node.get("trade_no"):
            print("\n28 位支付宝交易号 trade_no = %s  (长度 %d)"
                  % (node["trade_no"], len(node["trade_no"])))
        return 0

    out_trade_no = new_out_trade_no()

    print("=" * 78)
    print("商户订单号 out_trade_no : %s" % out_trade_no)
    print("金额                    : %s 元" % TOTAL_AMOUNT)
    print("商品标题                : %s" % SUBJECT)
    print("接口                    : alipay.trade.wap.pay (QUICK_WAP_WAY)")
    print("=" * 78)

    url = build_wap_pay_url(out_trade_no)
    print("\n【H5 支付链接】手机浏览器直接打开（或生成二维码扫码）：\n")
    print(url)

    print("\n" + "-" * 78)
    print("提示：链接 5 分钟内有效（timestamp 过期会报 invalid-timestamp），请立即打开。")
    print("付款成功后，用下面的命令查回 28 位交易号：")
    print("    python %s --query %s" % (os.path.basename(__file__), out_trade_no))

    if args.html:
        html = build_html_form(out_trade_no)
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pay.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        print("\n表单已写入：%s" % path)

    return 0


if __name__ == "__main__":
    sys.exit(main())