#!/usr/bin/env bash
# ============================================================
# 绿茵汇后端生产启动（Linux 云服务器 / macOS）
# 用法：环境变量注入真实配置后运行（密钥等必填项缺失或仍是示例值时拒绝启动）
#   DJANGO_SECRET_KEY      必填：python -c "import secrets; print(secrets.token_urlsafe(48))" 生成
#   DJANGO_CORS_ORIGINS    必填：前端部署地址（CORS 白名单，多个用逗号分隔）
#   DJANGO_ALLOWED_HOSTS   建议必填：对外域名或 IP（逗号分隔）
# ============================================================
set -e
cd "$(dirname "$0")"

# ---- 必填校验（BUG-24）：示例/占位密钥不允许进入生产 ----
if [ -z "${DJANGO_SECRET_KEY}" ] || [ "${DJANGO_SECRET_KEY}" = "please-change-me" ] \
   || [ "${DJANGO_SECRET_KEY}" = "demo-secret-key-change-me-in-production" ]; then
  echo "错误：必须通过环境变量 DJANGO_SECRET_KEY 提供独立随机密钥（不能为空或示例值）" >&2
  exit 1
fi

if [ -z "${DJANGO_CORS_ORIGINS}" ] || [ "${DJANGO_CORS_ORIGINS}" = "https://example.github.io" ]; then
  echo "警告：DJANGO_CORS_ORIGINS 未设置或仍是示例值，前端直连将被 CORS 拦截；继续启动" >&2
fi

if [ -z "${DJANGO_ALLOWED_HOSTS}" ] || [ "${DJANGO_ALLOWED_HOSTS}" = "*" ]; then
  echo "警告：DJANGO_ALLOWED_HOSTS 未设置或为 *，生产建议显式配置允许主机" >&2
fi

# 生产必须关调试
export DJANGO_DEBUG=False

PORT="${PORT:-8000}"

echo "[1/3] 数据库迁移检查..."
python manage.py migrate --noinput

echo "[2/3] 以生产模式启动 waitress（监听 0.0.0.0:${PORT}，Ctrl+C 停止）..."
echo "    DEBUG=${DJANGO_DEBUG}  CORS=${DJANGO_CORS_ORIGINS}"
exec python -m waitress --listen="0.0.0.0:${PORT}" config.wsgi:application
