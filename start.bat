@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo [1/2] 启动支付服务 pay_server.py (端口 5001) ...
start "FlyHunter-PayServer" cmd /k "python pay_server.py"

timeout /t 2 /nobreak >nul

echo [2/2] 启动 Streamlit 前端 app.py (端口 8501) ...
start "FlyHunter-Web" cmd /k "python -m streamlit run app.py --server.port 8501 --server.headless true"

echo.
echo 两个服务已在新窗口启动：
echo   支付服务  http://127.0.0.1:5001/healthz
echo   前端页面  http://localhost:8501
echo.
pause
