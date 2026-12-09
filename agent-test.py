import os
import random
import time
from openai import OpenAI

# 1. 初始化大模型 (这里以 DeepSeek 为例，极度便宜且聪明)
# 如果你用 Kimi，base_url 改为 "https://api.moonshot.cn/v1"，model 改为 "moonshot-v1-8k"
# API Key 从环境变量 AGNES_KEY 读取，不要硬编码提交到仓库。
client = OpenAI(
    api_key=os.environ.get("AGNES_KEY", ""),
    base_url="https://apihub.agnes-ai.com/v1",
    default_headers={"User-Agent":'MyApp/1.0'},
)


# 2. 模拟航班价格波动（基础价1200，随机上下浮动300）
def get_mock_price():
    base_price = 1200
    fluctuation = random.randint(-300, 300)
    return base_price + fluctuation


# 3. 让大模型做决策
def llm_decide(price, budget):
    prompt = f"""
    你是一个智能差旅管家。当前航班价格是 {price} 元，用户的最高预算是 {budget} 元。
    请判断是否应该立即购买。
    要求：如果价格 <= 预算，必须输出：[BUY] + 简短购买理由；如果价格 > 预算，必须输出：[WAIT] + 简短等待理由。
    """

    response = client.chat.completions.create(
        model="agnes-3.0-flash",  # 如果用Kimi则改成 "moonshot-v1-8k"
        messages=[
            {"role": "system", "content": "你是一个果断的机票捡漏助手。"},
            {"role": "user", "content": prompt}
        ],
        temperature=0.1  # 调低温度，让AI回答更稳定
    )

    return response.choices[0].message.content


# 4. 主循环：开启监控
def main():
    user_budget = 1000  # 用户设定的预算
    print(f"🚀 Agent 已启动！正在为您监控机票，目标预算：{user_budget} 元...\n")

    # 模拟监控 5 次
    for i in range(1, 6):
        current_price = get_mock_price()
        print(f"--- 第 {i} 次扫描 ---")
        print(f"当前查到价格：{current_price} 元")

        # 让大模型判断
        decision = llm_decide(current_price, user_budget)
        print(f"🤖 AI 决策：{decision}")

        # 如果包含 [BUY] 标记，触发支付（下一步做）
        if "[BUY]" in decision:
            print("💸 [ACTION] 触发自动支付逻辑！")
            # 真实支付API调用写在这里
            break

        print("继续盯盘中...\n")
        time.sleep(2)  # 模拟等待时间


if __name__ == "__main__":
    main()