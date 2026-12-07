@echo off
REM ============================================================
REM 绿茵汇后端生产启动（Windows）
REM 用法：先设置环境变量再运行（密钥缺失或仍是示例值时拒绝启动）
REM   set DJANGO_SECRET_KEY=你的随机长字符串
REM   set DJANGO_CORS_ORIGINS=https://你的前端地址
REM   set DJANGO_ALLOWED_HOSTS=你的域名或IP
REM ============================================================
chcp 65001 >nul
cd /d %~dp0

REM ---- 必填校验（BUG-24）：示例/占位密钥不允许进入生产 ----
if "%DJANGO_SECRET_KEY%"=="" goto :badkey
if "%DJANGO_SECRET_KEY%"=="please-change-me" goto :badkey
if "%DJANGO_SECRET_KEY%"=="demo-secret-key-change-me-in-production" goto :badkey
goto :keyok

:badkey
echo 错误：必须通过环境变量 DJANGO_SECRET_KEY 提供独立随机密钥（不能为空或示例值）
pause
exit /b 1

:keyok
if "%DJANGO_CORS_ORIGINS%"=="" set "DJANGO_CORS_ORIGINS=https://example.github.io"
if "%DJANGO_ALLOWED_HOSTS%"=="" set "DJANGO_ALLOWED_HOSTS=*"
if "%DJANGO_CORS_ORIGINS%"=="https://example.github.io" echo 警告：DJANGO_CORS_ORIGINS 仍是示例值，前端直连将被 CORS 拦截
if "%DJANGO_ALLOWED_HOSTS%"=="*" echo 警告：DJANGO_ALLOWED_HOSTS 为 *，生产建议显式配置允许主机

REM 关闭调试模式（生产必须）
set "DJANGO_DEBUG=False"

REM 端口可按需改（对外要配套防火墙/安全组放行）
set "PORT=8000"

echo [1/3] 数据库迁移检查...
python manage.py migrate --noinput
if errorlevel 1 (
  echo 迁移失败，服务不启动：请检查 pip install -r requirements.txt 与数据库配置
  pause
  exit /b 1
)

echo [2/3] 以生产模式启动 waitress（监听 0.0.0.0:%PORT%，Ctrl+C 停止）...
echo     DEBUG=%DJANGO_DEBUG%  CORS=%DJANGO_CORS_ORIGINS%
python -m waitress --listen=0.0.0.0:%PORT% config.wsgi:application
