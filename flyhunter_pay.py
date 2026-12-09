"""FlyHunter × 支付宝 AI 网页应用收款 —— Streamlit 可复用支付面板。

通过 HTTP 调用支付服务（pay_server.py）完成：
1. 创建待支付订单（SQLite 持久化，由服务端落库）
2. 跳转支付服务 /pay/<订单号>，由服务端签名并生成支付宝收银台表单
3. 支付完成后由服务端查单确认最终状态（回跳与异步通知更新同一张订单）

在其他 Streamlit 页面里直接调用：
    from flyhunter_pay import payment_panel
    unlocked = payment_panel("差旅捡漏服务", "0.01")
"""

from __future__ import annotations

import os

import requests
import streamlit as st

import alipay_config

PAY_BASE = alipay_config.PAY_SERVER_BASE_URL
SERVICE_FEE = os.getenv("FLYHUNTER_SERVICE_FEE", "0.01")


def _create_order(amount: str, subject: str) -> dict | None:
    try:
        resp = requests.post(
            f"{PAY_BASE}/api/orders",
            json={"subject": subject, "amount": amount},
            timeout=10,
        )
        resp.raise_for_status()
        return resp.json()
    except requests.RequestException as exc:
        st.error(f"创建订单失败：{exc}（请确认 `python pay_server.py` 已启动）")
        return None


def _fetch_status(out_trade_no: str) -> dict | None:
    try:
        resp = requests.get(f"{PAY_BASE}/orders/{out_trade_no}/status", timeout=10)
        resp.raise_for_status()
        return resp.json().get("order")
    except requests.RequestException:
        return None


def payment_panel(subject: str, amount: str = SERVICE_FEE, key: str = "alipay") -> bool:
    """渲染支付面板，返回 True 表示已支付成功。"""
    state_key = f"{key}_order_no"

    if state_key not in st.session_state:
        order = _create_order(amount, subject)
        if order and order.get("ok"):
            st.session_state[state_key] = order["out_trade_no"]
        else:
            return False

    out_trade_no = st.session_state[state_key]
    order = _fetch_status(out_trade_no) or {}
    status = order.get("status")

    if status == "PAID":
        st.success(f"✅ 支付成功：¥{order.get('amount', amount)}，服务已解锁。订单号 {out_trade_no}")
        return True

    st.markdown("### 💳 解锁 FlyHunter 捡漏服务")
    st.caption(f"{subject} · 应付 ¥{amount} · 订单号 {out_trade_no}")

    pay_url = f"{PAY_BASE}/pay/{out_trade_no}"
    col_a, col_b = st.columns(2)
    with col_a:
        # 顶层页面跳转，避免收银台表单被 iframe 拦截
        st.link_button("→ 前往支付宝支付", pay_url, type="primary", use_container_width=True)
    with col_b:
        if st.button("🔄 刷新支付状态", use_container_width=True, key=f"{key}_refresh"):
            st.rerun()

    if status == "WAIT_BUYER_PAY":
        st.caption("已下单，等待买家付款。")
    elif status == "CLOSED":
        st.caption("订单已关闭，请重新发起。")
    else:
        st.caption("付款完成后点击「刷新支付状态」确认结果。")

    st.caption(
        f"支付服务地址：{PAY_BASE}（先运行 `python pay_server.py`）。"
        "沙箱环境请在收银台使用沙箱买家账号登录。"
    )
    return False


def reset_order(key: str = "alipay") -> None:
    st.session_state.pop(f"{key}_order_no", None)
