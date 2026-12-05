import streamlit as st
import time
import random
from openai import OpenAI

# 页面配置（设置标题和宽屏模式）
st.set_page_config(page_title="FlyHunter - 智能差旅管家", page_icon="✈️", layout="wide")

# 初始化大模型 (使用你刚才调通的 Agnes AI)
    client = OpenAI(api_key=st.secrets["AGNES_KEY"],base_url="https://apihub.agnes-ai.com/v1")
)

# --- 侧边栏：用户设定 ---
with st.sidebar:
    st.header("⚙️ Agent 授权与设置")
    route = st.text_input("航程", "成都 (CTU) ✈️ 上海 (SHA)")
    budget = st.number_input("目标预算 (元)", value=1000, step=100)
    auth_limit = st.number_input("单笔最高授权扣款额度 (元)", value=1200, step=100)

    st.divider()
    st.markdown("**⚠️ 风险提示**：开启监控后，当价格低于目标预算，Agent 将在授权额度内**自动完成支付**。")
    start_btn = st.button("🚀 启动 Agent 自动监控", type="primary", use_container_width=True)

# --- 主页面：监控大屏 ---
st.title("✈️ FlyHunter - 24小时 差旅捡漏 Agent")
st.markdown("依托 LLM 的自主决策与支付能力，代替人工熬夜盯盘。")

if start_btn:
    col1, col2 = st.columns([1, 2])

    with col1:
        st.subheader("📊 实时价格监控")
        price_metric = st.empty()  # 用于动态更新价格
        status_metric = st.empty()

    with col2:
        st.subheader("🤖 Agent 决策日志")
        log_area = st.empty()  # 用于动态更新日志
        logs = []

    # 模拟监控循环
    for i in range(1, 10):
        current_price = random.randint(800, 1400)

        # 更新 UI 价格
        price_metric.metric(label="当前查到的最低票价", value=f"¥ {current_price}")

        # 调用大模型
        prompt = f"当前航班价格{current_price}元，用户最高预算{budget}元，单笔授权上限{auth_limit}元。判断是否购买。如果买输出：[BUY] + 理由。不买输出：[WAIT] + 理由。"

        response = client.chat.completions.create(
            model="agnes-3.0-flash",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1
        )
        decision = response.choices[0].message.content

        # 记录日志
        log_text = f"**[{time.strftime('%H:%M:%S')}]** 扫描到价格 ¥{current_price} -> AI 决策：{decision}\n"
        logs.insert(0, log_text)  # 最新的日志放最上面
        log_area.markdown("\n".join(logs))

        # 判断是否触发购买
        if "[BUY]" in decision:
            status_metric.success("✅ 触发自动购买！")
            st.balloons()  # 放气球

            # --- 下面是新增的 Agent Pay 模拟支付动画 ---
            st.warning("🔔 检测到极佳低价！Agent 正在向绑定的支付账户发起免密扣款请求...")

            # 模拟进度条
            progress_text = "正在建立安全加密连接，验证授权额度..."
            my_bar = st.progress(0, text=progress_text)
            for percent_complete in range(100):
                time.sleep(0.02)
                my_bar.progress(percent_complete + 1, text=progress_text)

            time.sleep(0.5)
            my_bar.empty()

            # 展示支付成功画面
            st.success(f"🎉 **支付成功！** 已从您的授权账户扣款：¥{current_price}")
            st.info(f"✈️ **出票通知**：已为您锁定成都-上海航班，电子行程单已发送至您的手机。")

            # 如果你有收款码，可以取消下面这行的注释，换成你自己的图片路径
            # st.image("你的收款码图片.png", width=200, caption="真实收款测试（0.01元）")

            break
        else:
            status_metric.warning("⏳ 价格未达预期，继续盯盘...")

        time.sleep(2)  # 暂停2秒，模拟真实网络请求