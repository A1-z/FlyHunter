# FlyHunter · 24 小时差旅捡漏 Agent × 支付宝 AI 网页应用收款

PAYATHON 2026 · Vibe Pay 赛道：为可运行的 AI 应用接入收款，让创意成为可经营的产品。

本项目是一个「AI 比价决策 → 引导真实支付宝付款 → 支付结果确认 → 解锁服务」的完整闭环示例，
主入口为 Flask 同源纯 HTTP 单页（`web_ui.py`，无 WebSocket，适配隧道与云端托管），支付服务在 `pay_server.py`，
订单持久化用 SQLite，签名/验签走官方 `alipay-sdk-python`。另保留 `app.py`（Streamlit 版）作为备选前端。

---

## 一、支付链路（发现 → 使用 → 付款 → 交付）

```
用户打开 Streamlit 前端
   │  设定航程 / 预算 / 授权额度
   ▼
Agent 轮询比价 → LLM 决策 [BUY] / [WAIT]
   │  决策 [BUY]
   ▼
前端 POST 支付服务 /api/orders  ──► SQLite 创建待支付订单
   │  返回 out_trade_no + pay_url
   ▼
前端跳转 /pay/<订单号>  ──► 服务端用应用私钥 RSA2 签名，生成支付宝收银台自动提交表单
   │  顶层页面跳转（非 iframe）
   ▼
支付宝收银台（真实买家账号扫码/登录付款）
   │  ├─ 异步通知 POST /alipay/notify  ：验签 → 金额/收款方校验 → 幂等入库 → 返回 success
   │  └─ 同步回跳 GET  /alipay/return  ：验签 → 服务端主动查单 → 金额比对 → 展示结果
   ▼
前端轮询 /orders/<订单号>/status  ：PAID 即解锁服务、展示出票信息
```

关键设计：
- **同步回跳参数不作为付款成功依据**，一律以服务端主动查单（`alipay.trade.query`）为准。
- **通知幂等**：同一 `notify_id` 只处理一次；重复通知直接回 `success`。
- **金额/收款方校验**：通知与回跳都核对订单金额、`seller_id`，防止串单。
- **查单兜底**：未配置公网 `notify_url` 时，靠回跳与前端轮询主动查单确认结果。

---

## 二、目录结构

| 文件 | 职责 |
| --- | --- |
| `pay_server.py` | Flask 支付服务 + 同源单页入口：建单、收银台表单、异步通知、回跳结果、状态查询、首页 `/` |
| `web_ui.py` | 纯 HTTP 单页前端（HTML/CSS/JS，无 WebSocket）：Agent 监控、决策、支付卡片、状态轮询 |
| `app.py` | 备选 Streamlit 前端：Agent 监控、LLM 决策、支付面板、状态确认 |
| `alipay_config.py` | 配置加载：环境变量 / 沙箱 JSON / 本地密钥文件，私钥格式规范化 |
| `alipay_service.py` | 支付宝收单接口封装：page.pay / query / refund / close / 验签 |
| `order_store.py` | SQLite 订单与通知事件持久化（幂等、重启不丢单） |
| `flyhunter_pay.py` | 可复用的 Streamlit 支付面板组件（HTTP 调用支付服务） |
| `h5_pay.py` | 备选：手机网站支付（wap.pay）直连脚本，纯标准库 + pycryptodome |
| `agent-test.py` | 独立的 LLM 决策自测脚本（不接支付） |
| `alipay_local_keys.py` | 本地兜底密钥（不提交公开 Git）；模板见 `*.example` |
| `.streamlit/secrets.toml` | Streamlit 版密钥（LLM API Key） |

---

## 三、环境准备

建议 Python 3.13 / 3.14。

```powershell
cd D:\ai\赛\PAYATHON支付赛
python -m pip install -r requirements.txt
```

依赖：`streamlit`、`openai`、`flask`、`requests`、`alipay-sdk-python`、`cryptography`、`pycryptodome`、`qrcode`。

---

## 四、密钥配置（三选一，优先级从高到低）

### 方式 1：环境变量（生产 / 部署推荐）

```powershell
$env:ALIPAY_APP_ID="你的应用ID"
$env:ALIPAY_APP_PRIVATE_KEY="应用私钥（PEM 或纯 base64，PKCS#1/PKCS#8 均可）"
$env:ALIPAY_PUBLIC_KEY="支付宝公钥"
$env:ALIPAY_SELLER_ID="收款方PID（可选）"
# 沙箱网关；生产改为 https://openapi.alipay.com/gateway.do
$env:ALIPAY_GATEWAY="https://openapi-sandbox.dl.alipaydev.com/gateway.do"
```

### 方式 2：沙箱一键配置文件 `.alipay-sandbox.json`

支付宝 AI 付沙箱后台生成后放到项目根目录，结构：

```json
{
  "appIds": [
    {
      "appId": "90210001xxxxxxxx",
      "appPrivatePkcsKey": "应用私钥 PKCS#1 正文",
      "alipayPublicKey": "支付宝公钥正文",
      "pid": "收款方 PID（可选）"
    }
  ]
}
```

### 方式 3：本地密钥文件 `alipay_local_keys.py`

参照 `alipay_local_keys.py.example` 复制后填写。私钥支持 PKCS#1 / PKCS#8，脚本会自动转换为 SDK 需要的 PKCS#1 PEM。

> 安全：应用私钥只放服务端，切勿提交到公开仓库；`alipay_local_keys.py`、`.alipay-sandbox.json`、`secrets.toml` 都应加入 `.gitignore`。

---

## 五、运行步骤

### 1. 启动支付服务（兼单页首页，默认端口 5001）

```powershell
python pay_server.py
# 可选环境变量：
#   FLYHUNTER_PAY_HOST=0.0.0.0  FLYHUNTER_PAY_PORT=5099
#   FLYHUNTER_PAY_BASE_URL=http://127.0.0.1:5099
#   ALIPAY_NOTIFY_URL=https://你的公网域名/alipay/notify（本地调试可留空，查单兜底）
```

健康检查：<http://127.0.0.1:5099/healthz>；单页首页：<http://127.0.0.1:5099/>

打开首页设定预算后点「🚀 启动 Agent 自动监控」；触发购买后点「→ 前往支付宝支付」跳转收银台，付款完成后回跳结果页或回首页点「🔄 刷新支付状态」确认。

### 2. 备选：Streamlit 前端（端口 8501）

```powershell
python -m streamlit run app.py --server.port 8501
```

> 纯 HTTP 单页与支付服务同源，无需单独起前端；Streamlit 版仅作备选，依赖 `streamlit`/`openai`。

---

## 六、支付服务接口清单

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/` | 纯 HTTP 单页前端（同源，浏览器 JS 调下列接口） |
| GET | `/healthz` | 配置与服务健康检查 |
| POST | `/api/orders` | 创建待支付订单，入参 `{subject, amount}` |
| GET | `/api/orders` | 最近订单列表（调试/演示） |
| GET | `/pay/<out_trade_no>` | 生成支付宝收银台自动提交表单（顶层 HTML） |
| POST | `/alipay/notify` | 支付宝异步通知（验签 → 校验 → 幂等入库） |
| GET | `/alipay/return` | 支付完成同步回跳结果页（服务端查单确认） |
| GET | `/orders/<out_trade_no>/status` | 订单 JSON 状态查询（前端轮询） |
| POST | `/api/orders/<out_trade_no>/close` | 关闭未支付订单（已支付不可关） |
| POST | `/api/orders/<out_trade_no>/refund` | 已支付订单申请退款（金额不超实付，请求号幂等） |
| GET | `/api/orders/<out_trade_no>/refund/query` | 查询退款状态（基于退款请求号） |

---

## 七、常见报错对照

| 网关 sub_code / code | 含义 | 处理 |
| --- | --- | --- |
| `isv.invalid-app-id` | APPID 无效，或生产/沙箱 APPID 混用 | 核对 APPID 与网关环境一致；沙箱必须用沙箱 APPID |
| `isv.invalid-signature` | 验签失败：私钥与后台上传的应用公钥不配对，或私钥丢字符 | 在支付宝后台重新上传与本地私钥匹配的应用公钥；核对私钥完整 |
| `40006` / `insufficient` | ISV 权限不足：未签约对应支付接口 | 企业/个体户签约网页支付；个人体验先走沙箱 |
| `40004` / `TRADE_NOT_EXIST` | 订单不存在 | 签名与权限正常，只是该商户订单号还没创建或已过期 |
| `invalid-timestamp` | 请求时间戳过期（约 5 分钟） | 重新下单生成新表单再打开 |
| 504 Gateway Time-out | 沙箱网关偶发超时，非我方错误 | 稍候重新发起支付；重复出现时检查网络/网关环境 |

### SDK 兼容补丁（Python 3）

`alipay-sdk-python` 的 `WebUtils.py` 在网关返回非 200 状态时，把 `response.read()`（bytes）直接拼进字符串异常消息，Python 3 下会抛 `TypeError: can only concatenate str (not "bytes") to str`，把本可降级的业务报文（如 `40004 TRADE_NOT_EXIST`）吞成后端 502。

已对 `site-packages/alipay/aop/api/util/WebUtils.py` 的 `do_post`、`do_multipart_post` 两处非 200 分支补解码：

```python
err_body = response.read()
err_body = err_body.decode(charset, 'replace') if isinstance(err_body, bytes) else err_body
raise ResponseException('[' + THREAD_LOCAL.uuid + ']invalid http status ' + str(response.status) + \
                        ',detail body:' + err_body)
```

> 注意：该补丁在 site-packages 内，**换环境或重装依赖后需重新打上**；未打补丁前，网关偶发非 200 会表现为后端关单/查单接口 502。

---

## 八、上线前检查清单

- [ ] 后台上传的**应用公钥**与服务端**应用私钥**为同一密钥对（沙箱先跑通再切生产）。
- [ ] 切换生产网关 `https://openapi.alipay.com/gateway.do`，并确认已签约对应收单接口。
- [ ] 配置公网可达的 `ALIPAY_NOTIFY_URL`（HTTPS），保证异步通知能送达。
- [ ] 金额、商品标题、订单号由服务端生成；前端只展示与跳转。
- [ ] 订单库替换为真实数据库（当前为 SQLite），并做好备份与对账。
- [ ] 私钥、API Key 不进前端代码与公开仓库。
