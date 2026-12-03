@echo off
setlocal
chcp 65001 >nul
title FinanZen - Pruebas en vivo
cd /d "%~dp0.."
set "WEB_PORT=18080"
set "KAFKA_PORT=19092"
set "PYTHONIOENCODING=utf-8"
set "FINANZEN_NOTIFICATION_SIMULATE_FAILURE=0"
if not exist reports\exposicion mkdir reports\exposicion
:menu
echo.
echo FINANZEN - PRUEBAS PARA LA EXPOSICION
echo Azure: https://finanzen-2620-9199.eastus2.cloudapp.azure.com
echo Fallas controladas: proyecto Docker finanzen-expo, puerto local 18080
echo.
echo 1. Postman/Newman cloud - flujo Sprint 2 y Sprint 3
echo 2. Pytest - pruebas automatizadas
echo 3. QA-04 Integridad - 100 lecturas y 100 reenvios en Azure
echo 4. QA-03 Disponibilidad - proveedor falla, DLQ y recuperacion local
echo 5. QA-05 Modificabilidad - dos adaptadores en Azure
echo 6. Extra Outbox - Kafka detenido y recuperado localmente
echo 7. Docker - contenedores, imagenes y volumenes del ensayo
echo 8. Kafka - topics y DLQ del ensayo
echo 9. Gherkin/BDD - escenarios del registro financiero
echo 0. Salir
choice /c 1234567890 /n /m "Elige una opcion: "
if errorlevel 10 goto fin
if errorlevel 9 goto bdd
if errorlevel 8 goto kafka
if errorlevel 7 goto docker
if errorlevel 6 goto outbox
if errorlevel 5 goto adaptadores
if errorlevel 4 goto disponibilidad
if errorlevel 3 goto integridad
if errorlevel 2 goto pytest
if errorlevel 1 goto postman
:postman
call npx.cmd --yes newman run postman/FinanZen-Cloud-Evidence.postman_collection.json --env-var baseUrl=https://finanzen-2620-9199.eastus2.cloudapp.azure.com --delay-request 600 --reporters cli,json --reporter-json-export reports/exposicion/newman-cloud.json
goto resultado
:pytest
.venv\Scripts\python.exe -m pytest -q -rA --junitxml=reports/exposicion/pytest.xml
goto resultado
:integridad
.venv\Scripts\python.exe scripts/demostrar_drivers.py --caso integridad
goto resultado
:disponibilidad
call :preparar_local
if errorlevel 1 goto resultado
.venv\Scripts\python.exe scripts/demostrar_drivers.py --caso disponibilidad
goto resultado
:adaptadores
.venv\Scripts\python.exe scripts/demostrar_drivers.py --caso adaptadores
goto resultado
:outbox
call :preparar_local
if errorlevel 1 goto resultado
.venv\Scripts\python.exe scripts/demostrar_drivers.py --caso outbox
goto resultado
:docker
docker compose -p finanzen-expo ps -a
docker compose -p finanzen-expo config --images
docker volume ls --filter label=com.docker.compose.project=finanzen-expo
goto resultado
:kafka
docker compose -p finanzen-expo exec -T kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:19092 --list
goto resultado
:bdd
.venv\Scripts\python.exe -m behave features --junit --junit-directory reports/exposicion/bdd
goto resultado
:preparar_local
docker compose -p finanzen-expo up -d --wait --wait-timeout 240
exit /b %errorlevel%
:resultado
echo.
echo Codigo de salida: %errorlevel%
echo Los registros se guardan en back/reports/exposicion.
pause
goto menu
:fin
endlocal
