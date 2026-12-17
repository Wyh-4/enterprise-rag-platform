@echo off
rem ============================================================
rem 企业知识库平台 - Windows 一键安装（幂等：可重复执行）
rem 前提：已安装 Docker Desktop（含 compose 插件）并已启动
rem 用法：install.bat [--build]
rem ============================================================
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo [安装] 检查 Docker 环境…
docker version >nul 2>&1
if errorlevel 1 (
  echo [安装][错误] 未找到 docker 或守护进程未运行，请先安装并启动 Docker Desktop
  pause
  exit /b 1
)
docker compose version >nul 2>&1
if errorlevel 1 (
  echo [安装][错误] 未找到 docker compose 插件
  pause
  exit /b 1
)

if not exist .env (
  copy .env.example .env >nul
  echo [安装] 已从 .env.example 生成 .env —— 请编辑：
  echo         内网自签模式：无需改动，直接下一步
  echo         公网域名模式：SITE_DOMAIN=你的域名、LOCAL_HTTPS=acme、ACME_EMAIL=你的邮箱、LLM_API_KEY=你的密钥
) else (
  echo [安装] .env 已存在，跳过生成
)

rem 模式校验（Caddyfile 由 compose 按 LOCAL_HTTPS 自动选择）
for /f "tokens=1,* delims==" %%a in ('findstr /b "LOCAL_HTTPS=" .env') do set MODE=%%b
if "%MODE%"=="acme" (
  for /f "tokens=1,* delims==" %%a in ('findstr /b "SITE_DOMAIN=" .env') do set DOMAIN=%%b
  if "!DOMAIN!"=="" (
    echo [安装][错误] LOCAL_HTTPS=acme 但 SITE_DOMAIN 为空，请先在 .env 填写已解析到本机的域名
    pause
    exit /b 1
  )
)
echo [安装] HTTPS 模式：!MODE!

if "%1"=="--build" (
  docker compose up -d --build
) else (
  docker compose up -d
)
if errorlevel 1 (
  echo [安装][错误] 容器启动失败，请查看上方错误输出
  pause
  exit /b 1
)

echo [安装] 等待健康检查（首次启动约 1 分钟）…
set APP_STATE=unknown
for /l %%i in (1,1,36) do (
  for /f "usebackq" %%s in (`docker inspect --format "{{.State.Health.Status}}" ragkb-app-1 2^>nul`) do set APP_STATE=%%s
  if "!APP_STATE!"=="healthy" goto healthy
  timeout /t 5 /nobreak >nul
)
echo [安装][警告] app 未在时限内健康，请查看日志：docker compose logs app
pause
exit /b 1

:healthy
if "%MODE%"=="acme" (
  for /f "tokens=1,* delims==" %%a in ('findstr /b "SITE_DOMAIN=" .env') do set DOMAIN=%%b
  echo [安装] 完成：请访问 https://!DOMAIN!
) else (
  echo [安装] 完成：请访问 https://localhost （自签证书提示属预期，信任步骤见 docs\deploy\DEPLOYMENT.md 第 3 章）
)
echo [安装] 首个注册账号自动成为管理员
pause
