@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

REM ============================================================
REM 生产环境启动模板（审核通过后复制为 run_prod.bat 再填值）
REM 不要把真实私钥提交到 Git / 源码包。
REM 私钥、支付宝公钥可填单行 base64 裸串（不带 PEM 头尾），
REM 也可填完整 PEM；脚本里多行 PEM 用引号包住。
REM ============================================================

REM 开放平台正式应用 APPID
set ALIPAY_APP_ID=202100xxxxxxxxxxxx

REM 应用私钥（本地生成、已上传应用公钥到开放平台的那一对）
set ALIPAY_APP_PRIVATE_KEY=在这里粘贴应用私钥base64裸串或完整PEM

REM 支付宝公钥（开放平台后台下载，用于验签）
set ALIPAY_PUBLIC_KEY=在这里粘贴支付宝公钥base64裸串或完整PEM

REM 收款方 PID（seller_id，可留空）
set ALIPAY_SELLER_ID=

REM 生产网关（留空即默认正式网关）
set ALIPAY_GATEWAY=https://openapi.alipay.com/gateway.do

REM 公网可达回跳 / 异步通知地址（填隧道或正式域名 HTTPS）
set FLYHUNTER_PAY_BASE_URL=https://你的公网域名
set ALIPAY_RETURN_URL=https://你的公网域名/alipay/return
set ALIPAY_NOTIFY_URL=https://你的公网域名/alipay/notify

REM 本地支付服务端口
set FLYHUNTER_PAY_PORT=5099

echo 启动生产支付服务（端口 %FLYHUNTER_PAY_PORT%）...
python pay_server.py

pause
