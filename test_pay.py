# -*- coding: utf-8 -*-
"""支付宝连通性自检（命令行）。

用法：
    python test_pay.py            # 自检：验证 APPID / 私钥 / 网关权限
    python test_pay.py --query <商户订单号>   # 查询指定订单，拿支付宝交易号

凭据由 alipay_config 统一加载（环境变量 / .alipay-sandbox.json / alipay_local_keys.py）。
"""

from __future__ import annotations

import sys

import alipay_service as pay

HINTS = {
    "40006": "ISV 权限不足：该 APPID 未签约对应接口。个人体验先走沙箱；生产需企业/个体户签约。",
    "40001": "参数缺失或格式错误，先看 sub_msg。",
    "40002": "签名验证失败：私钥与 APPID 不配对，或私钥复制时丢了字符。",
    "40004": "业务处理失败，常见是订单不存在（说明签名和权限都没问题）。",
    "20000": "服务不可用，稍后重试或检查网关地址是否与环境匹配。",
}


def _explain(node: dict) -> None:
    code = str(node.get("code", ""))
    sub_code = str(node.get("sub_code", "")).lower()
    print(f"\n[诊断] code={code}  sub_code={node.get('sub_code')}  msg={node.get('msg')}")
    if "invalid-app-id" in sub_code:
        print("  → APPID 无效：填错，或生产/沙箱 APPID 混用了（沙箱必须配沙箱 APPID）。")
    elif "insufficient" in sub_code or code == "40006":
        print("  → " + HINTS["40006"])
    elif "sign" in sub_code:
        print("  → 签名验证失败：私钥与后台上传的应用公钥不配对，或私钥丢字符。")
    elif code == "10000":
        print("  → 调用成功，签名链路完全正常。")
    elif code in HINTS:
        print("  → " + HINTS[code])


def main() -> int:
    if "--query" in sys.argv:
        no = sys.argv[sys.argv.index("--query") + 1]
        node = pay.query_trade(out_trade_no=no)
        print("查询结果：")
        for k, v in node.items():
            print(f"  {k}: {v}")
        if node.get("code") == "10000" and node.get("trade_no"):
            print(f"\n支付宝交易号 trade_no = {node['trade_no']}（长度 {len(node['trade_no'])}）")
        return 0

    cfg = pay.get_config()
    print(f"正在自检（{'沙箱' if cfg.is_sandbox else '生产'}）…")
    print(f"网关：{cfg.gateway}")
    print(f"APPID：{cfg.app_id}")
    try:
        node = pay.query_trade(out_trade_no="SELFCHECK0001")
    except Exception as exc:
        print(f"[失败] 请求没能发出：{exc}")
        print("  检查：网络能否访问外网、网关地址是否写对。")
        return 1

    _explain(node)
    if str(node.get("sub_code", "")).upper().endswith("TRADE_NOT_EXIST"):
        print("\n[结论] 通过。签名正确、APPID 有权调用，只是这个订单号不存在（预期行为）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
