"""支付宝 AI 网页应用收款 —— 配置加载器。

凭据来源优先级：
1. 环境变量（生产部署 / 本地调试推荐）：
   ALIPAY_APP_ID / ALIPAY_APP_PRIVATE_KEY / ALIPAY_PUBLIC_KEY /
   ALIPAY_SELLER_ID / ALIPAY_GATEWAY
2. 项目根目录 `.alipay-sandbox.json`（支付宝沙箱一键配置生成，禁止提交 Git）
3. 项目根目录 `alipay_local_keys.py`（本地兜底，结构见文件内示例）

私钥兼容 PKCS#1（RSA PRIVATE KEY）与 PKCS#8（PRIVATE KEY）两种 PEM，
加载时统一转换为 SDK 所需的 PKCS#1 裸 base64；传入完整 PEM 头或纯 base64 均可。
"""

from __future__ import annotations

import base64
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    load_pem_private_key,
)

PROJECT_ROOT = Path(__file__).resolve().parent
SANDBOX_CONFIG_PATH = PROJECT_ROOT / ".alipay-sandbox.json"
LOCAL_KEYS_PATH = PROJECT_ROOT / "alipay_local_keys.py"

SANDBOX_GATEWAY = "https://openapi-sandbox.dl.alipaydev.com/gateway.do"
PRODUCTION_GATEWAY = "https://openapi.alipay.com/gateway.do"

# 支付服务（pay_server.py）对外地址，用于拼接 return_url / notify_url
PAY_SERVER_BASE_URL = os.getenv("FLYHUNTER_PAY_BASE_URL", "http://127.0.0.1:5001").rstrip("/")


def _pem_body(raw: str) -> str:
    """提取 PEM 的 base64 正文：先正则剥离 BEGIN/END 标记片段，再取编码字符。

    兼容标记单独成行、或与 base64 挤在同一行两种写法。
    """
    text = re.sub(r"-----BEGIN [A-Z0-9 ]+-----", "", raw or "")
    text = re.sub(r"-----END [A-Z0-9 ]+-----", "", text)
    return "".join(re.findall(r"[A-Za-z0-9+/=]", text))


def _wrap_pem(body: str, label: str) -> str:
    """把裸 base64 包成标准 PEM（按 64 字符换行，含头尾）。"""
    lines = "\n".join(body[i:i + 64] for i in range(0, len(body), 64))
    return f"-----BEGIN {label}-----\n{lines}\n-----END {label}-----\n"


def normalize_private_key(raw: str) -> str:
    """把 PKCS#1 / PKCS#8 私钥统一转成完整 PKCS#1 PEM（SDK 签名工具要求）。

    SDK 内部用 rsa.PrivateKey.load_pkcs1(format='PEM')，只认 PKCS#1；
    这里先用 cryptography 读出密钥，再导出 TraditionalOpenSSL(PKCS#1) 完整 PEM。
    """
    body = _pem_body(raw)
    if not body:
        raise RuntimeError("应用私钥为空，请检查 ALIPAY_APP_PRIVATE_KEY 或沙箱配置。")

    # 先按 PKCS#8 尝试解析；失败再按 PKCS#1 解析
    pem8 = _wrap_pem(body, "PRIVATE KEY")
    try:
        sk = load_pem_private_key(pem8.encode(), None)
    except Exception:
        pem1 = _wrap_pem(body, "RSA PRIVATE KEY")
        sk = load_pem_private_key(pem1.encode(), None)

    return sk.private_bytes(
        Encoding.PEM, PrivateFormat.TraditionalOpenSSL, NoEncryption()
    ).decode()


def normalize_public_key(raw: str) -> str:
    """公钥统一返回完整 SPKI PEM（SDK 验签工具会自行补 PUBLIC KEY 头）。"""
    body = _pem_body(raw)
    if not body:
        raise RuntimeError("支付宝公钥为空，请检查 ALIPAY_PUBLIC_KEY 或沙箱配置。")
    return _wrap_pem(body, "PUBLIC KEY")


@dataclass(frozen=True)
class AlipayConfig:
    app_id: str
    app_private_key: str          # PKCS#1 裸 base64，不带 PEM 头尾
    alipay_public_key: str
    seller_id: str | None
    gateway: str
    is_sandbox: bool
    charset: str = "utf-8"
    sign_type: str = "RSA2"

    @property
    def return_url(self) -> str:
        return os.getenv("ALIPAY_RETURN_URL", f"{PAY_SERVER_BASE_URL}/alipay/return")

    @property
    def notify_url(self) -> str | None:
        # 未配置公网可达地址时返回 None，下单时省略该字段，由服务端主动查单兜底
        value = os.getenv("ALIPAY_NOTIFY_URL", "").strip()
        return value or None


def _from_env() -> AlipayConfig | None:
    app_id = os.getenv("ALIPAY_APP_ID", "").strip()
    private_key = os.getenv("ALIPAY_APP_PRIVATE_KEY", "").strip()
    public_key = os.getenv("ALIPAY_PUBLIC_KEY", "").strip()
    if not (app_id and private_key and public_key):
        return None
    gateway = os.getenv("ALIPAY_GATEWAY", PRODUCTION_GATEWAY).strip() or PRODUCTION_GATEWAY
    return AlipayConfig(
        app_id=app_id,
        app_private_key=normalize_private_key(private_key),
        alipay_public_key=normalize_public_key(public_key),
        seller_id=os.getenv("ALIPAY_SELLER_ID", "").strip() or None,
        gateway=gateway,
        is_sandbox="sandbox" in gateway,
    )


def _from_sandbox_file() -> AlipayConfig | None:
    if not SANDBOX_CONFIG_PATH.exists():
        return None
    data = json.loads(SANDBOX_CONFIG_PATH.read_text(encoding="utf-8"))
    apps = data.get("appIds") or []
    if not apps:
        return None
    entry = apps[0]
    gateway = SANDBOX_GATEWAY if "sandbox" in SANDBOX_GATEWAY else PRODUCTION_GATEWAY
    return AlipayConfig(
        app_id=entry["appId"],
        app_private_key=normalize_private_key(entry["appPrivatePkcsKey"]),
        alipay_public_key=normalize_public_key(entry["alipayPublicKey"]),
        seller_id=entry.get("pid") or None,
        gateway=os.getenv("ALIPAY_GATEWAY", gateway).strip() or gateway,
        is_sandbox=True,
    )


def _from_local_keys() -> AlipayConfig | None:
    if not LOCAL_KEYS_PATH.exists():
        return None
    import importlib.util

    spec = importlib.util.spec_from_file_location("alipay_local_keys", LOCAL_KEYS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    app_id = getattr(module, "ALIPAY_APP_ID", "").strip()
    private_key = getattr(module, "ALIPAY_APP_PRIVATE_KEY", "").strip()
    public_key = getattr(module, "ALIPAY_PUBLIC_KEY", "").strip()
    if not (app_id and private_key and public_key):
        return None
    use_sandbox = bool(getattr(module, "USE_SANDBOX", True))
    gateway = SANDBOX_GATEWAY if use_sandbox else PRODUCTION_GATEWAY
    return AlipayConfig(
        app_id=app_id,
        app_private_key=normalize_private_key(private_key),
        alipay_public_key=normalize_public_key(public_key),
        seller_id=getattr(module, "ALIPAY_SELLER_ID", None),
        gateway=os.getenv("ALIPAY_GATEWAY", gateway).strip() or gateway,
        is_sandbox=use_sandbox,
    )


_cache: AlipayConfig | None = None


def get_config() -> AlipayConfig:
    global _cache
    if _cache is None:
        _cache = _from_env() or _from_sandbox_file() or _from_local_keys()
        if _cache is None:
            raise RuntimeError(
                "未找到支付宝配置：请通过环境变量 ALIPAY_APP_ID / ALIPAY_APP_PRIVATE_KEY / "
                "ALIPAY_PUBLIC_KEY 提供，或放置 .alipay-sandbox.json，或参考 alipay_local_keys.py.example 新建本地密钥文件。"
            )
    return _cache
