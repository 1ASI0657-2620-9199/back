# FinanZen en Azure

La VM ejecuta cuatro procesos FastAPI independientes, Kafka, Nginx y Caddy mediante
`compose.yaml` y `compose.azure.yaml`. Caddy obtiene un certificado HTTPS público.
Las cuatro bases SQLite, el log de Kafka y los certificados tienen volúmenes
separados en el disco persistente de la VM. No hay puertos públicos para Kafka,
las APIs o SSH; el NSG permite únicamente HTTP y HTTPS desde Internet.

## Crear la infraestructura

Requisitos: Azure CLI autenticada, suscripción de créditos activa con límite de
gasto habilitado, cuota para `Standard_B2s`, clave SSH pública y commits ya
publicados en los repositorios de la organización. El script crea recursos
exclusivamente en el grupo indicado. No modifica grupos de otros proyectos.

```powershell
./deploy/azure/deploy.ps1 -SubscriptionId '<subscription>' `
  -BackendRef '<SHA completo de back>' -FrontendRef '<SHA completo de front>' `
  -SshPublicKey '<ruta a clave .pub>' -DnsLabel '<nombre-unico>'
```

La configuración reproducible queda en Git; los resultados y el bootstrap con
los commits elegidos se guardan en `reports/cloud/` (ignorado). La creación de la
VM no implica que cloud-init haya terminado. Consultar el resultado real:

```powershell
az vm run-command invoke -g rg-finanzen-cloud -n finanzen-vm --command-id RunShellScript --scripts 'cloud-init status; systemctl is-active finanzen; cd /opt/finanzen/back; docker compose --env-file .env.azure -f compose.yaml -f compose.azure.yaml ps -a'
```

Para ver errores de instalación, ejecutar `tail -n 60 /var/log/cloud-init-output.log`
mediante Run Command. Para ver logs de las APIs, usar `docker compose logs --tail 20`.
`kafka-init` y `kafka-permissions` deben terminar con código 0; los demás servicios
deben seguir activos. Los health checks de las cuatro APIs deben indicar Kafka y
todos sus workers activos.

## Demostración pública

Abrir `https://<nombre>.<region>.cloudapp.azure.com/` desde otro equipo.
Los Swagger están en `/services/financial/docs`, `/services/budgets/docs`,
`/services/notifications/docs` y `/services/devices/docs`.

Importar `postman/FinanZen-Cloud-Evidence.postman_collection.json` en Postman,
configurar `baseUrl` con esa URL HTTPS y ejecutar en Collection Runner en orden,
con 600 ms entre solicitudes. Cada ejecución usa un usuario sintético distinto.
La colección verifica presupuesto al 90 %, notificación `delivered`, dispositivo
activo, conversión de 1500 Wh a 1.5 kWh, reenvío ignorado y ausencia de una
transacción financiera creada por telemetría. `delivered` corresponde al canal
de notificaciones dentro de la aplicación; no demuestra envío de correo o SMS.

La misma colección puede verificarse con Newman:

```text
npx newman run postman/FinanZen-Cloud-Evidence.postman_collection.json --env-var baseUrl=https://<nombre>.<region>.cloudapp.azure.com --delay-request 600 --reporters cli,json --reporter-json-export reports/cloud/newman.json --export-collection reports/cloud/postman-state.json
```

Usar solo datos sintéticos: esta versión académica identifica usuarios mediante
`X-User-Id` y no incorpora autenticación para producción. Para mostrar los datos
del Runner en el frontend, configurar el mismo `userId` generado en la colección.

## Disponibilidad y crédito

La aplicación permanece disponible con la laptop apagada mientras la VM esté
encendida y la suscripción tenga crédito. VM, disco e IP consumen crédito; no es
hosting gratuito indefinido. Conservar el límite de gasto estudiantil activado.
La VM es un único nodo de demostración, sin alta disponibilidad ni backups externos.
Detener/desasignar la VM interrumpe la URL; disco e IP pueden seguir consumiendo
crédito. No eliminar el grupo mientras se necesiten los datos o las evidencias.
