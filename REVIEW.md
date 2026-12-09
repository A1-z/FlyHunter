# FlyHunter · 评审快速启动说明（PAYATHON 2026 · Vibe Pay）

> 24 小时差旅捡漏 Agent：设定航程/预算/授权额度 → Agent 比价与 LLM 决策 `[BUY]/[WAIT]` → 接入支付宝网页收款 → 支付结果服务端查单确认 → 解锁出票 → 支持退款/关单。

## 一、技术栈与目录

- 前端：纯 HTTP 单页（`web_ui.py`，Flask 同源，无 WebSocket）；备选 Streamlit（`app.py`）
- 后端：Flask 支付服务（`pay_server.py`），兼首页入口
- 订单持久化：SQLite（`order_store.py`，本地文件，随运行生成）
- 签名/验签：官方 `alipay-sdk-python`（RSA2）

| 文件 | 职责 |
| --- | --- |
| `web_ui.py` | 纯 HTTP 单页前端：Agent 监控、决策、支付卡片、状态轮询（浏览器 JS 同源调用） |
| `pay_server.py` | Flask 支付服务 + 首页 `/`：建单、收银台表单、异步通知、回跳结果、状态查询、关单、退款 |
| `app.py` | 备选 Streamlit 前端：Agent 监控、LLM 决策、支付面板、状态确认 |
| `alipay_config.py` | 配置加载（环境变量 / 沙箱 JSON / 本地密钥文件），私钥格式规范化 |
| `alipay_service.py` | 收单接口封装：page.pay / query / refund / close / 验签 / 状态映射 |
| `order_store.py` | SQLite 订单与通知事件持久化（幂等、重启不丢单） |
| `flyhunter_pay.py` | 可复用的 Streamlit 支付面板组件 |
| `h5_pay.py` | 备选：手机网站支付（wap.pay）直连脚本 |
| `agent-test.py` | 独立的 LLM 决策自测脚本（不接支付） |
| `test_pay.py` | 网关签名自检脚本 |
| `alipay_local_keys.py.example` | 本地密钥模板（复制为 `alipay_local_keys.py` 后填写） |

## 二、环境准备

建议 Python 3.13 / 3.14。

```powershell
cd 项目目录
python -m pip install -r requirements.txt
```

依赖：`streamlit`、`openai`、`flask`、`requests`、`alipay-sdk-python`、`cryptography`、`pycryptodome`、`qrcode`。

## 三、配置说明（三选一，优先级从高到低）

1. 环境变量：`ALIPAY_APP_ID` / `ALIPAY_APP_PRIVATE_KEY` / `ALIPAY_PUBLIC_KEY` / `ALIPAY_SELLER_ID` / `ALIPAY_GATEWAY`
2. 项目根目录 `.alipay-sandbox.json`
3. 本地密钥文件 `alipay_local_keys.py`（由 `alipay_local_keys.py.example` 复制填写）

> 交付源码包内**不含真实私钥与 LLM Key**；联调演示以部署环境 / 主办方提供的沙箱凭据为准。前端 LLM 密钥字段为 `AGNES_KEY`（位于 `.streamlit/secrets.toml`）；该端点不可用时，前端自动按「价格 ≤ 预算」本地规则兜底，不打断支付面板。

## 四、启动服务

支付服务兼单页首页（端口可由 `FLYHUNTER_PAY_PORT` 指定，示例 5099）：

```powershell
python pay_server.py
# 健康检查：http://127.0.0.1:5099/healthz
# 单页首页：http://127.0.0.1:5099/
```

备选 Streamlit 前端（端口 8501，需 `streamlit`/`openai`）：

```powershell
python -m streamlit run app.py --server.port 8501
```

## 五、真实收款演示步骤

本项目已接入支付宝生产「电脑网站支付」，演示单笔金额锁定 ¥0.01（不超过 1 元）。

1. 打开单页首页 `http://127.0.0.1:5099/`，左侧设定预算与授权额度。
2. 点「🚀 启动 Agent 自动监控」，价格 ≤ 预算即判 `[BUY]`，弹出支付卡片（未启动也有手动解锁入口）。
3. 点「→ 前往支付宝支付」，跳到支付宝生产收银台；用**与收款方不同的真实支付宝账号**扫码或登录完成付款（¥0.01）。
4. 付款后自动回跳本地结果页，显示「支付成功，服务已解锁 ✅」；回首页点「🔄 刷新支付状态」确认 PAID。
5. 已支付订单可演示「↩️ 申请退款」；未支付订单可演示「⛔ 关闭订单」。

## 六、支付服务接口清单

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/` | 纯 HTTP 单页前端（同源，浏览器 JS 调下列接口） |
| GET | `/healthz` | 配置与服务健康检查 |
| POST | `/api/orders` | 创建待支付订单，入参 `{subject, amount}` |
| GET | `/api/orders` | 最近订单列表 |
| GET | `/pay/<out_trade_no>` | 生成支付宝收银台自动提交表单（顶层 HTML） |
| POST | `/alipay/notify` | 支付宝异步通知（验签 → 校验 → 幂等入库） |
| GET | `/alipay/return` | 支付完成同步回跳结果页（服务端查单确认） |
| GET | `/orders/<out_trade_no>/status` | 订单 JSON 状态查询（前端轮询） |
| POST | `/api/orders/<out_trade_no>/close` | 关闭未支付订单（已支付不可关） |
| POST | `/api/orders/<out_trade_no>/refund` | 已支付订单申请退款（金额不超实付，请求号幂等） |
| GET | `/api/orders/<out_trade_no>/refund/query` | 查询退款状态 |

## 七、关键设计

- **回跳参数不作付款依据**：一律以服务端主动查单（`alipay.trade.query`）为准，金额二次比对。
- **通知幂等**：同一 `notify_id` 只处理一次；重复通知直接回 `success`。
- **金额/收款方校验**：通知与回跳都核对订单金额、`seller_id`，防止串单。
- **查单兜底**：未配置公网 `notify_url` 时，靠回跳与前端轮询主动查单确认结果。

## 八、接入说明与边界

- 已接入支付宝生产收款（电脑网站支付 / 快捷即时到账），回跳与通知均经服务端验签、金额与收款方二次校验，并以服务端主动查单为准。
- 演示收款单笔锁定 0.01 ~ 1.00 元、两位小数，超限拒绝；退款同区间。
- 交付源码包内**不含应用私钥、支付宝公钥与 LLM Key**；生产凭据由部署环境通过环境变量注入。前端 LLM 端点不可用时，自动按「价格 ≤ 预算」本地规则兜底，不打断支付面板。
- 收款商户为本人实名签约账号；买家需为不同支付宝账号，同一账号不能给自己付款。
