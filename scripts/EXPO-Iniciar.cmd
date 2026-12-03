@echo off
setlocal
chcp 65001 >nul
title FinanZen - Preparar ensayo Docker
cd /d "%~dp0.."
set "WEB_PORT=18080"
set "KAFKA_PORT=19092"
echo Iniciando el proyecto Docker separado finanzen-expo...
docker compose -p finanzen-expo up -d --build --wait --wait-timeout 240
if errorlevel 1 (
  echo Revisar el error de Docker antes de ejecutar pruebas de fallas.
  pause
  exit /b 1
)
echo Ensayo local listo en http://127.0.0.1:18080
python ..\report\scripts\abrir_exposicion.py
endlocal
