"""Run observable presentation scenarios against real HTTP APIs and Docker/Kafka."""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import time
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
CLOUD = 'https://finanzen-2620-9199.eastus2.cloudapp.azure.com'
LOCAL = 'http://127.0.0.1:18080'


def main(case, base_url=None, count=100):
    local_case = case in ('disponibilidad', 'outbox')
    base = (base_url or (LOCAL if local_case else CLOUD)).rstrip('/')
    if local_case and base != LOCAL:
        raise ValueError('Fault demonstrations use only the isolated finanzen-expo stack on port 18080.')
    run_id = uuid4().hex[:10]
    user = f'expo-{case}-{run_id}'
    now = datetime.now(timezone.utc).isoformat()
    month = now[:7]
    evidence = {'case': case, 'base_url': base, 'user_id': user, 'started_at': now, 'checks': []}
    client = httpx.Client(base_url=base, headers={'X-User-Id': user}, timeout=25)
    output = ROOT / 'reports/exposicion'
    output.mkdir(parents=True, exist_ok=True)
    restore_notifications = False
    restore_broker = False

    def check(message, details=None):
        evidence['checks'].append({'message': message, 'details': details, 'passed': True})
        print('OK | ' + message, flush=True)
        if details is not None:
            print(json.dumps(details, ensure_ascii=False), flush=True)

    def request(method, path, payload=None, status=200, headers=None):
        response = client.request(method, path, json=payload, headers=headers)
        assert response.status_code == status, (path, response.status_code, response.text)
        return response

    def get(path):
        return request('GET', path).json()

    def wait_until(callback, timeout=90):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = callback()
            if result:
                return result
            time.sleep(0.4)
        raise AssertionError('Timed out waiting for the actual service response.')

    def compose(*arguments, failing_provider=False):
        env = {**os.environ, 'WEB_PORT': '18080', 'KAFKA_PORT': '19092',
               'FINANZEN_NOTIFICATION_SIMULATE_FAILURE': '1' if failing_provider else '0'}
        result = subprocess.run(['docker', 'compose', '-p', 'finanzen-expo', *arguments],
                                cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf-8', timeout=240)
        if result.returncode:
            raise RuntimeError(result.stderr)
        return result.stdout

    def device(source, suffix=''):
        return request('POST', '/api/v1/devices', {'name': 'Medidor ' + source + suffix, 'source': source,
                       'monthly_limit_kwh': '1000', 'tariff_per_kwh': '0.75'}, status=201).json()

    def create_budget():
        request('POST', '/api/v1/budgets', {'category': 'food', 'month': month, 'currency': 'PEN',
                'limit_amount': '100', 'alert_threshold': 90}, status=201)

    def expense():
        return request('POST', '/api/v1/transactions', {'account_id': 'cash-account', 'type': 'expense',
                       'amount': '90.00', 'currency': 'PEN', 'category': 'food', 'occurred_at': now,
                       'description': 'Demostracion de ' + case}, status=201,
                       headers={'Idempotency-Key': 'expo-' + run_id}).json()

    def budgets():
        return get('/api/v1/budgets?month=' + month)

    def notifications():
        return get('/api/v1/notifications')

    print('FINANZEN | DEMOSTRACION: ' + case.upper(), flush=True)
    print('URL: ' + base + '\nX-User-Id: ' + user, flush=True)
    print('Escenario: ' + ('Docker local aislado (finanzen-expo)' if local_case else 'Azure HTTPS publico'), flush=True)
    try:
        for service in ('financial', 'budgets', 'notifications', 'devices'):
            health = get('/services/' + service + '/health')
            assert health['transport'] == 'kafka' and all(health['workers'].values())
        check('Cuatro APIs disponibles con transporte Kafka')
        if case == 'integridad':
            d = device('simulator')
            path = '/api/v1/devices/' + d['id'] + '/simulate'
            readings = []
            for i in range(count):
                payload = {'reading_id': run_id + '-' + str(i), 'value': '1500', 'unit': 'Wh', 'occurred_at': now}
                response = request('POST', path, payload, status=201).json()
                assert Decimal(response['value']) == Decimal('1.5')
                readings.append((payload, response['id']))
            before = get('/api/v1/devices/' + d['id'] + '/consumption?month=' + month)
            print(f'Lecturas originales: {before["reading_count"]} | kWh: {before["kwh"]}', flush=True)
            for payload, identity in readings:
                response = request('POST', path, payload)
                assert response.headers['Idempotent-Replayed'] == 'true' and response.json()['id'] == identity
            after = get('/api/v1/devices/' + d['id'] + '/consumption?month=' + month)
            assert after['reading_count'] == count and Decimal(after['kwh']) == Decimal('1.5') * count
            assert before == after
            check(f'QA-04: {count} lecturas originales + {count} reenvios = {count} registros unicos', after)
            assert get('/api/v1/transactions') == []
            check('La telemetria no genero movimientos financieros')
            evidence['device_id'] = d['id']
        elif case == 'adaptadores':
            responses = []
            for source, payload in [('simulator', {'reading_id': run_id, 'value': '1500', 'unit': 'Wh', 'occurred_at': now}),
                                    ('meter_v1', {'sampleId': run_id, 'energyWh': '1500', 'timestamp': now})]:
                d = device(source)
                normalized = request('POST', '/api/v1/devices/' + d['id'] + '/readings', payload, status=201).json()
                assert Decimal(normalized['value']) == Decimal('1.5') and normalized['unit'] == 'kWh'
                print('FORMATO ' + source + ': ' + json.dumps(payload), flush=True)
                check(source + ' -> contrato canonico 1.5 kWh', normalized)
                responses.append(normalized)
            assert get('/api/v1/transactions') == [] and budgets() == []
            check('QA-05: dos formatos externos, misma representacion interna; sin cambiar Financial/Budget')
            evidence['normalized_readings'] = responses
        elif case == 'disponibilidad':
            print('Activando falla controlada del proveedor in-app SOLO en finanzen-expo...', flush=True)
            restore_notifications = True
            compose('up', '-d', '--no-deps', '--wait', 'notification-service', failing_provider=True)
            create_budget()
            transaction = expense()
            check('Movimiento confirmado HTTP 201 mientras falla el proveedor', {'transaction_id': transaction['id']})
            wait_until(lambda: budgets() and Decimal(budgets()[0]['spent']) == 90)
            failed = wait_until(lambda: next((n for n in notifications() if n['status'] == 'failed'), None), timeout=90)
            assert failed['attempts'] == 5
            check('Presupuesto 90; notificacion failed tras cinco intentos', failed)
            # Inspect the actual durable outbox carrying the delivery dead-letter event.
            query = "import sqlite3,json; c=sqlite3.connect('/data/notifications.db'); print(c.execute(\"SELECT COUNT(*) FROM outbox WHERE event_type='NotificationFailed'\").fetchone()[0])"
            failure_events = int(compose('exec', '-T', 'notification-service', 'python', '-c', query).strip())
            assert failure_events >= 1
            check('NotificationFailed persistido en Outbox para la DLQ Kafka', {'failure_events': failure_events})
            # Use the same Linux Kafka client already installed in the service image.
            reader = """
import json,sys,time
from confluent_kafka import Consumer
c=Consumer({'bootstrap.servers':'kafka:19092','group.id':'expo-dlq-'+sys.argv[1],
            'auto.offset.reset':'earliest','enable.auto.commit':False})
try:
 c.subscribe(['finanzen.notification-delivery.dlq'])
 deadline=time.monotonic()+45
 observed=None
 while time.monotonic()<deadline:
  m=c.poll(0.5)
  if m is not None and not m.error():
   event=json.loads(m.value())
   if event.get('payload',{}).get('notification_id')==sys.argv[2]:
    observed={'topic':m.topic(),'partition':m.partition(),'offset':m.offset(),'event':event}
    break
 assert observed,'No matching event in actual Kafka DLQ'
 print(json.dumps(observed))
finally:
 c.close()
"""
            observed = json.loads(compose('exec', '-T', 'notification-service', 'python', '-c', reader,
                                          run_id, failed['id']))
            check('Evento NotificationFailed observado en la DLQ real de Kafka', observed)
            recovery_started = time.monotonic()
            compose('up', '-d', '--no-deps', '--wait', 'notification-service')
            restore_notifications = False
            request('POST', '/api/v1/notifications/' + failed['id'] + '/retry')
            delivered = wait_until(lambda: next((n for n in notifications() if n['id'] == failed['id'] and n['status'] == 'delivered'), None))
            seconds = round(time.monotonic() - recovery_started, 2)
            rows = get('/api/v1/transactions')
            assert len(rows) == 1 and rows[0]['id'] == transaction['id']
            check('QA-03: misma alerta delivered tras recuperacion y retry explicito; movimiento conservado',
                  {'notification_id': delivered['id'], 'recovery_seconds': seconds, 'transactions': len(rows)})
            evidence['recovery_seconds'] = seconds
        elif case == 'outbox':
            create_budget()
            print('Deteniendo SOLO Kafka de finanzen-expo...', flush=True)
            restore_broker = True
            compose('stop', '-t', '15', 'kafka')
            transaction = expense()
            health = get('/services/financial/health')
            assert health['outbox']['pending'] >= 1
            assert Decimal(budgets()[0]['spent']) == 0
            check('HTTP 201 con Kafka detenido; evento pendiente en Outbox y presupuesto aun en 0', health)
            compose('start', 'kafka')
            restore_broker = False
            wait_until(lambda: Decimal(budgets()[0]['spent']) == 90, timeout=120)
            wait_until(lambda: notifications() and notifications()[0]['status'] == 'delivered')
            check('Kafka recuperado: presupuesto 90 y alerta delivered sin recrear el movimiento',
                  {'transaction_id': transaction['id'], 'budget': budgets()[0], 'notification': notifications()[0]})
        evidence['result'] = 'passed'
        print('RESULTADO: APROBADO', flush=True)
    except Exception as error:
        evidence.update(result='failed', error=str(error))
        raise
    finally:
        try:
            if restore_notifications:
                compose('up', '-d', '--no-deps', '--wait', 'notification-service')
            if restore_broker:
                compose('start', 'kafka')
        finally:
            client.close()
            evidence['completed_at'] = datetime.now(timezone.utc).isoformat()
            path = output / (case + '.json')
            path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding='utf-8')
            print('Registro: ' + str(path), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--caso', choices=['integridad', 'adaptadores', 'disponibilidad', 'outbox'], required=True)
    parser.add_argument('--base-url')
    parser.add_argument('--lecturas', type=int, choices=range(1, 101), default=100, metavar='1..100')
    args = parser.parse_args()
    main(args.caso, args.base_url, args.lecturas)
