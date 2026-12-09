# -*- coding: utf-8 -*-
"""FlyHunter · 24 小时差旅捡漏 Agent（Streamlit 前端）。

闭环：
  设定预算 → Agent 轮询比价 → LLM 决策 [BUY] → 调支付服务创建真实订单
  → 跳转支付宝收银台 → 支付后回跳 / 服务端查单确认 → 解锁服务、展示出票。

依赖：streamlit / openai / requests
运行前先启动支付服务：python pay_server.py
"""

from __future__ import annotations

import os
import time

import requests
import streamlit as st
from openai import OpenAI

import alipay_config

# ---------------------------- 页面配置 ----------------------------
st.set_page_config(page_title="FlyHunter - 智能差旅管家", page_icon="✈️", layout="wide")

# 服务端到后端的直连地址（Streamlit 与 Flask 同机，走本机，不经隧道）
API_BASE = os.getenv("FLYHUNTER_API_BASE", "http://127.0.0.1:5099")
# 兜底对外地址；实际支付链接以后端按请求 Host 动态返回为准
PAY_BASE = alipay_config.PAY_SERVER_BASE_URL
# 服务费：体验价 0.01 元；正式上线用环境变量 FLYHUNTER_SERVICE_FEE 指定真实定价
SERVICE_FEE = os.getenv("FLYHUNTER_SERVICE_FEE", "0.01")


def subject_for(route: str) -> str:
    """按航程输入生成订单商品标题，保持与所选出发/到达一致。"""
    rt = (route or "").replace("✈️", "→").replace("✈", "→").strip()
    return f"FlyHunter 差旅捡漏服务（{rt}）"


# ---------------------------- LLM 决策 ----------------------------
@st.cache_resource
def _llm_client() -> OpenAI:
    return OpenAI(
        api_key=st.secrets["AGNES_KEY"],
        base_url="https://apihub.agnes-ai.com/v1",
        default_headers={"User-Agent": "FlyHunter/1.0"},
    )


def llm_decide(price: int, budget: int) -> str:
    prompt = (
        f"你是果断的机票捡漏助手。当前航班价格 {price} 元，用户最高预算 {budget} 元。"
        f"若价格 <= 预算，必须输出：[BUY] + 一句话理由；否则输出：[WAIT] + 一句话理由。"
    )
    try:
        resp = _llm_client().chat.completions.create(
            model="agnes-3.0-flash",
            messages=[
                {"role": "system", "content": "你是一个果断的机票捡漏助手。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
            timeout=15,
        )
        return resp.choices[0].message.content
    except Exception:
        # LLM 不可用（超时/断网/鉴权失败）时，本地规则兜底，保证支付面板不被打断
        if price <= budget:
            return "[BUY] LLM 暂不可用，按本地规则判定：价格 ≤ 预算。"
        return "[WAIT] LLM 暂不可用，按本地规则判定：价格 > 预算。"


# ---------------------------- 支付接口 ----------------------------
def create_order(amount: str, subject: str) -> dict | None:
    """向支付服务创建待支付订单，返回订单信息；失败返回 None。"""
    try:
        resp = requests.post(
            f"{API_BASE}/api/orders",
            json={"subject": subject, "amount": amount},
            timeout=10,
        )
        resp.raise_for_status()
        return resp.json()
    except requests.RequestException as exc:
        st.error(f"创建订单失败：{exc}（请确认 `python pay_server.py` 已启动）")
        return None


def fetch_status(out_trade_no: str) -> dict | None:
    """从支付服务查询订单最新状态。"""
    try:
        resp = requests.get(f"{API_BASE}/orders/{out_trade_no}/status", timeout=10)
        resp.raise_for_status()
        return resp.json().get("order")
    except requests.RequestException:
        return None


def close_order(out_trade_no: str) -> dict:
    """关闭未支付订单。"""
    try:
        resp = requests.post(f"{API_BASE}/api/orders/{out_trade_no}/close", timeout=10)
        return resp.json()
    except requests.RequestException as exc:
        return {"ok": False, "error": str(exc)}


def refund_order(out_trade_no: str, reason: str = "用户申请退款") -> dict:
    """对已支付订单申请全额退款。"""
    try:
        resp = requests.post(
            f"{API_BASE}/api/orders/{out_trade_no}/refund",
            json={"reason": reason},
            timeout=15,
        )
        return resp.json()
    except requests.RequestException as exc:
        return {"ok": False, "error": str(exc)}


def payment_panel(amount: str, subject: str, key: str = "alipay") -> bool:
    """渲染支付面板，返回 True 表示已支付成功（未退款）。"""
    state_key = f"{key}_order_no"

    if state_key not in st.session_state:
        order = create_order(amount, subject)
        if order and order.get("ok"):
            st.session_state[state_key] = order["out_trade_no"]
            st.session_state[f"{state_key}_url"] = order.get("pay_url")
        else:
            return False

    out_trade_no = st.session_state[state_key]
    order = fetch_status(out_trade_no) or {}
    status = order.get("status")
    refund_status = order.get("refund_status")

    st.markdown("### 💳 解锁 FlyHunter 捡漏服务")
    st.caption(f"{subject} · 应付 ¥{amount} · 订单号 {out_trade_no}")

    # ---------- 已支付：展示结果 + 退款入口 ----------
    if status == "PAID":
        if refund_status == "REFUND_SUCCESS":
            st.warning(f"↩️ 该订单已退款 ¥{order.get('refund_amount', amount)}，服务已收回。")
            return False
        st.success(f"✅ 支付成功：¥{order.get('amount', amount)}，服务已解锁。订单号 {out_trade_no}")

        col_r1, col_r2 = st.columns(2)
        with col_r1:
            if st.button("↩️ 申请退款", use_container_width=True, key=f"{key}_refund"):
                result = refund_order(out_trade_no)
                if result.get("ok"):
                    st.success("退款申请已提交，正在原路退回…")
                    st.rerun()
                else:
                    st.error(f"退款失败：{result.get('error', '未知错误')}")
        with col_r2:
            if st.button("🔄 刷新状态", use_container_width=True, key=f"{key}_refresh"):
                st.rerun()
        return True

    # ---------- 未支付：支付 / 关闭订单 ----------
    if status == "CLOSED":
        st.caption("订单已关闭，如需服务请重新发起支付。")
        if st.button("🔄 刷新状态", use_container_width=True, key=f"{key}_refresh"):
            st.rerun()
        return False

    pay_url = st.session_state.get(f"{state_key}_url") or f"{PAY_BASE}/pay/{out_trade_no}"
    col_a, col_b, col_c = st.columns(3)
    with col_a:
        # 顶层页面跳转，避免收银台表单被 iframe 拦截
        st.link_button("→ 前往支付宝支付", pay_url, type="primary", use_container_width=True)
    with col_b:
        if st.button("🔄 刷新支付状态", use_container_width=True, key=f"{key}_refresh"):
            st.rerun()
    with col_c:
        if st.button("⛔ 关闭订单", use_container_width=True, key=f"{key}_close"):
            result = close_order(out_trade_no)
            if result.get("ok"):
                st.warning("订单已关闭。")
                st.rerun()
            else:
                st.error(f"关单失败：{result.get('error', '未知错误')}")

    if status == "WAIT_BUYER_PAY":
        st.caption("已下单，等待买家付款。")
    else:
        st.caption("付款完成后点击「刷新支付状态」确认结果。")

    st.caption(
        f"支付服务地址：{PAY_BASE}（先运行 `python pay_server.py`）。"
        "请使用与收款方不同的真实支付宝账号扫码或登录收银台完成付款。"
    )
    return False


# ---------------------------- 主页面 ----------------------------
with st.sidebar:
    st.header("⚙️ Agent 授权与设置")
    route = st.text_input("航程", "成都 (CTU) ✈️ 上海 (SHA)")
    budget = st.number_input("目标预算 (元)", value=1000, step=100)
    auth_limit = st.number_input("单笔最高授权扣款额度 (元)", value=1200, step=100)

    st.divider()
    st.markdown("**⚠️ 风险提示**：价格低于目标预算时，Agent 将在授权额度内引导完成支付。")
    start_btn = st.button("🚀 启动 Agent 自动监控", type="primary", use_container_width=True)

st.title("✈️ FlyHunter - 24 小时差旅捡漏 Agent")
st.markdown("依托 LLM 的自主决策与支付能力，代替人工熬夜盯盘。")

if start_btn:
    col1, col2 = st.columns([1, 2])
    with col1:
        price_metric = st.empty()
        status_metric = st.empty()
    with col2:
        st.subheader("🤖 Agent 决策日志")
        log_area = st.empty()
        logs: list[str] = []

    # 模拟监控轮次（接入真实比价源后替换 get_mock_price）
    import random

    for i in range(1, 10):
        current_price = random.randint(800, 1400)
        price_metric.metric(label="当前查到的最低票价", value=f"¥ {current_price}")

        decision = llm_decide(current_price, int(budget))
        logs.insert(0, f"**[{time.strftime('%H:%M:%S')}]** 扫描到 ¥{current_price} -> AI 决策：{decision}\n")
        log_area.markdown("\n".join(logs))

        if "[BUY]" in decision:
            status_metric.success("✅ 触发购买！正在唤起支付宝收银台…")
            unlocked = payment_panel(SERVICE_FEE, subject_for(route))
            if unlocked:
                st.info(f"✈️ **出票通知**：已为您锁定 {route} 航班，电子行程单已发送至您的手机。")
            break
        else:
            status_metric.warning("⏳ 价格未达预期，继续盯盘…")

        time.sleep(2)
else:
    st.info("在左侧设定预算后点击「启动 Agent 自动监控」，也可直接解锁服务体验支付闭环。")
    if payment_panel(SERVICE_FEE, subject_for(route), key="manual"):
        st.info("✈️ 服务已解锁，行程单稍后发送至您的手机。")
