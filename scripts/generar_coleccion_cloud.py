"""Generate reproducible Postman requests for the Sprint 2/3 cloud evidence."""

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
items = []


def request(name, method, path, tests, body=None, *, before=None, idempotency=False):
    headers = [{"key": "X-User-Id", "value": "{{userId}}"}]
    if body is not None:
        headers.append({"key": "Content-Type", "value": "application/json"})
    if idempotency:
        headers.append({"key": "Idempotency-Key", "value": "expense-{{runId}}"})
    entry = {"name": name, "request": {"method": method, "header": headers, "url": "{{baseUrl}}" + path}, "event": []}
    if body is not None:
        entry["request"]["body"] = {"mode": "raw", "raw": json.dumps(body, ensure_ascii=False, indent=2),
                                     "options": {"raw": {"language": "json"}}}
    for listen, script in (("prerequest", before), ("test", tests)):
        if script:
            entry["event"].append({"listen": listen, "script": {"type": "text/javascript", "exec": script.strip().splitlines()}})
    items.append(entry)


initialize = """
const base = String(pm.variables.get('baseUrl') || '').replace(/\/+$/, '');
if (!base.startsWith('https://') && pm.variables.get('allowLocalValidation') !== 'true') {
  throw new Error('Configure baseUrl con la URL HTTPS del despliegue cloud.');
}
const run = pm.variables.replaceIn('{{$guid}}');
const now = new Date();
pm.collectionVariables.set('runId', run);
pm.collectionVariables.set('userId', 'evidence-' + run);
pm.collectionVariables.set('readingId', 'reading-' + run);
pm.collectionVariables.set('month', now.toISOString().slice(0, 7));
pm.collectionVariables.set('occurredAt', now.toISOString());
pm.collectionVariables.set('budgetPolls', '0');
pm.collectionVariables.set('notificationPolls', '0');
"""
health_test = """
pm.test('HTTP 200 y trabajadores Kafka activos', () => {
  pm.response.to.have.status(200);
  const body = pm.response.json();
  pm.expect(body.status).to.eql('ok');
  pm.expect(body.transport).to.eql('kafka');
  pm.expect(Object.keys(body.workers).length).to.be.above(0);
  pm.expect(Object.values(body.workers).every(Boolean)).to.eql(true);
});
"""
for index, service in enumerate(("financial", "budgets", "notifications", "devices"), 1):
    request(f"{index:02d} Salud {service}", "GET", f"/services/{service}/health", health_test,
            before=initialize if index == 1 else None)

request("05 Crear presupuesto al 90 por ciento", "POST", "/api/v1/budgets", """
pm.response.to.have.status(201);
const body = pm.response.json();
pm.collectionVariables.set('budgetId', body.id);
pm.test('Presupuesto de 100 PEN con umbral 90', () => {
  pm.expect(Number(body.limit_amount)).to.eql(100);
  pm.expect(body.alert_threshold).to.eql(90);
});
""", {"category": "food", "month": "{{month}}", "currency": "PEN", "limit_amount": "100.00", "alert_threshold": 90})

expense = {"account_id": "cash-account", "type": "expense", "amount": "90.00", "currency": "PEN",
           "category": "food", "occurred_at": "{{occurredAt}}", "description": "Prueba de presupuesto al 90 %"}
request("06 Registrar gasto de 90 PEN", "POST", "/api/v1/transactions", """
pm.test('Movimiento creado', () => pm.response.to.have.status(201));
pm.collectionVariables.set('transactionId', pm.response.json().id);
""", expense, idempotency=True)

request("07 Presupuesto actualizado al 90 por ciento", "GET", "/api/v1/budgets?month={{month}}&currency=PEN", """
pm.response.to.have.status(200);
const budget = pm.response.json().find(item => item.id === pm.collectionVariables.get('budgetId'));
const ready = budget && Number(budget.spent) === 90;
const count = Number(pm.collectionVariables.get('budgetPolls') || 0) + 1;
pm.collectionVariables.set('budgetPolls', String(count));
if (!ready && count < 60) { pm.execution.setNextRequest(pm.info.requestName); }
else {
  pm.test('spent 90, percentage 90 y near_limit', () => {
    pm.expect(ready).to.eql(true);
    pm.expect(Number(budget.percentage)).to.eql(90);
    pm.expect(budget.status).to.eql('near_limit');
  });
}
""")

request("08 Notificacion de presupuesto delivered", "GET", "/api/v1/notifications", """
pm.response.to.have.status(200);
const notification = pm.response.json().find(item => item.kind === 'budget' && item.metadata.budget_id === pm.collectionVariables.get('budgetId'));
const ready = notification && notification.status === 'delivered';
const count = Number(pm.collectionVariables.get('notificationPolls') || 0) + 1;
pm.collectionVariables.set('notificationPolls', String(count));
if (!ready && count < 60) { pm.execution.setNextRequest(pm.info.requestName); }
else {
  pm.test('Notificacion entregada para el umbral 90', () => {
    pm.expect(ready).to.eql(true);
    pm.expect(notification.metadata.threshold).to.eql(90);
    pm.expect(notification.delivered_at).to.be.a('string');
  });
  if (ready) pm.collectionVariables.set('notificationId', notification.id);
}
""")

request("09 Repetir movimiento sin duplicarlo", "POST", "/api/v1/transactions", """
pm.test('HTTP 200, mismo id e Idempotent-Replayed true', () => {
  pm.response.to.have.status(200);
  pm.expect(pm.response.json().id).to.eql(pm.collectionVariables.get('transactionId'));
  pm.expect(pm.response.headers.get('Idempotent-Replayed')).to.eql('true');
});
""", expense, idempotency=True)

request("10 Crear dispositivo activo", "POST", "/api/v1/devices", """
pm.response.to.have.status(201);
const body = pm.response.json();
pm.collectionVariables.set('deviceId', body.id);
pm.test('Dispositivo activo', () => pm.expect(body.active).to.eql(true));
""", {"name": "Medidor para evidencia cloud", "source": "simulator", "monthly_limit_kwh": "10", "tariff_per_kwh": "0.75"})

reading = {"reading_id": "{{readingId}}", "value": "1500", "unit": "Wh", "occurred_at": "{{occurredAt}}"}
request("11 Enviar 1500 Wh y recibir 1.5 kWh", "POST", "/api/v1/devices/{{deviceId}}/simulate", """
pm.response.to.have.status(201);
const body = pm.response.json();
pm.collectionVariables.set('readingDatabaseId', body.id);
pm.test('1500 Wh normalizados a 1.5 kWh', () => {
  pm.expect(Number(body.raw_value)).to.eql(1500);
  pm.expect(body.raw_unit).to.eql('Wh');
  pm.expect(Number(body.value)).to.eql(1.5);
  pm.expect(body.unit).to.eql('kWh');
});
""", reading)

request("12 Reenviar lectura duplicada", "POST", "/api/v1/devices/{{deviceId}}/simulate", """
pm.test('Duplicado ignorado: HTTP 200 y mismo id', () => {
  pm.response.to.have.status(200);
  pm.expect(pm.response.headers.get('Idempotent-Replayed')).to.eql('true');
  pm.expect(pm.response.json().id).to.eql(pm.collectionVariables.get('readingDatabaseId'));
  pm.expect(Number(pm.response.json().value)).to.eql(1.5);
});
""", reading)

request("13 Consumo 1.5 kWh con una lectura unica", "GET", "/api/v1/devices/{{deviceId}}/consumption?month={{month}}", """
pm.test('El reenvio no suma consumo ni lecturas', () => {
  pm.response.to.have.status(200);
  pm.expect(pm.response.json().reading_count).to.eql(1);
  pm.expect(Number(pm.response.json().kwh)).to.eql(1.5);
});
""")
request("14 Dispositivo activo y una lectura", "GET", "/api/v1/devices/{{deviceId}}/sync-status", """
pm.test('active true y reading_count 1', () => {
  pm.response.to.have.status(200);
  pm.expect(pm.response.json().active).to.eql(true);
  pm.expect(pm.response.json().reading_count).to.eql(1);
});
""")
request("15 Historial normalizado sin duplicados", "GET", "/api/v1/devices/{{deviceId}}/readings?month={{month}}", """
pm.test('Una sola lectura con raw 1500 Wh y value 1.5 kWh', () => {
  pm.response.to.have.status(200);
  const rows = pm.response.json();
  pm.expect(rows.length).to.eql(1);
  pm.expect(Number(rows[0].raw_value)).to.eql(1500);
  pm.expect(Number(rows[0].value)).to.eql(1.5);
});
""")
request("16 Telemetria no crea una transaccion financiera", "GET", "/api/v1/summary?month={{month}}&currency=PEN", """
pm.test('Solo existe el gasto financiero explicito de 90 PEN', () => {
  pm.response.to.have.status(200);
  pm.expect(pm.response.json().transaction_count).to.eql(1);
  pm.expect(Number(pm.response.json().expenses)).to.eql(90);
});
""")
request("17 Una notificacion entregada sin duplicados", "GET", "/api/v1/notifications", """
pm.test('Una notificacion de presupuesto delivered', () => {
  pm.response.to.have.status(200);
  const rows = pm.response.json();
  pm.expect(rows.length).to.eql(1);
  pm.expect(rows[0].status).to.eql('delivered');
  pm.expect(rows[0].metadata.threshold).to.eql(90);
});
""")

collection = {"info": {"name": "FinanZen - Cloud Evidence Sprint 2 y 3",
    "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
    "description": "Ejecutar en orden con baseUrl HTTPS. Cada recorrido utiliza una identidad nueva. Las consultas 07 y 08 esperan la consistencia eventual en Collection Runner. Evidencia: presupuesto 90 %, delivered, dispositivo activo, 1500 Wh a 1.5 kWh y duplicado ignorado."},
    "variable": [{"key": "baseUrl", "value": ""}], "item": items}
path = ROOT / "postman/FinanZen-Cloud-Evidence.postman_collection.json"
path.write_text(json.dumps(collection, ensure_ascii=False, indent=2), encoding="utf-8")
print("Postman collection generated:", path.name, "|", len(items), "requests")
