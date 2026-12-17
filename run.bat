@echo off
rem ============================================================
rem 企业知识库平台 - 启动 / 重启（幂等）
rem 用法：run.bat [--build]
rem ============================================================
setlocal enabledelayedexpansion
cd /d "%~dp0"

if not exist .env (
  echo [运行] 未找到 .env，请先执行 install.bat
  pause
  exit /b 1
)

for /f "tokens=1,* delims==" %%a in ('findstr /b "LOCAL_HTTPS=" .env') do set MODE=%%b
if "%MODE%"=="acme" (
  for /f "tokens=1,* delims==" %%a in ('findstr /b "SITE_DOMAIN=" .env') do set DOMAIN=%%b
  if "!DOMAIN!"=="" (
    echo [运行][错误] LOCAL_HTTPS=acme 但 SITE_DOMAIN 为空
    pause
    exit /b 1
  )
)

if "%1"=="--build" (
  docker compose up -d --build
) else (
  docker compose up -d
)
if errorlevel 1 (
  echo [运行][错误] 容器启动失败
  pause
  exit /b 1
)

set APP_STATE=unknown
for /l %%i in (1,1,36) do (
  for /f "usebackq" %%s in (`docker inspect --format "{{.State.Health.Status}}" ragkb-app-1 2^>nul`) do set APP_STATE=%%s
  if "!APP_STATE!"=="healthy" goto healthy
  timeout /t 5 /nobreak >nul
)
echo [运行][警告] 未在时限内健康：docker compose logs app
pause
exit /b 1

:healthy
if "%MODE%"=="acme" (
  for /f "tokens=1,* delims==" %%a in ('findstr /b "SITE_DOMAIN=" .env') do set DOMAIN=%%b
  echo [运行] 就绪：https://!DOMAIN!
) else (
  echo [运行] 就绪：https://localhost
)
pause
