# -*- coding: utf-8 -*-
"""生产环境启动器（本地运行，私钥不进源码包）。

职责：
1. 从 prod/ 目录读取应用私钥与支付宝公钥（PEM）；
2. 注入生产环境变量（APPID / 网关 / 回跳 / 通知地址）；
3. 以同进程方式启动 pay_server.py。

公网域名通过环境变量 FLYHUNTER_PAY_BASE_URL 提供（隧道或正式 HTTPS 域名）；
未提供时回跳/通知地址留空，由服务端主动查单兜底。
"""

from __future__ import annotations

import os
import pathlib
import runpy

ROOT = pathlib.Path(__file__).resolve().parent
PROD = ROOT / "prod"

os.environ.setdefault("ALIPAY_APP_ID", "2021007130627667")
os.environ["ALIPAY_APP_PRIVATE_KEY"] = (PROD / "app_private_key.pem").read_text(encoding="utf-8")
os.environ["ALIPAY_PUBLIC_KEY"] = (PROD / "alipay_public_key.pem").read_text(encoding="utf-8")
os.environ.setdefault("ALIPAY_GATEWAY", "https://openapi.alipay.com/gateway.do")

BASE = os.environ.get("FLYHUNTER_PAY_BASE_URL", "").strip().rstrip("/")
if BASE:
    os.environ.setdefault("FLYHUNTER_PAY_BASE_URL", BASE)
    os.environ.setdefault("ALIPAY_RETURN_URL", f"{BASE}/alipay/return")
    os.environ.setdefault("ALIPAY_NOTIFY_URL", f"{BASE}/alipay/notify")

os.environ.setdefault("FLYHUNTER_PAY_PORT", "5099")

runpy.run_path(str(ROOT / "pay_server.py"), run_name="__main__")
