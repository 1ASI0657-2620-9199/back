"""Read-only validation of the public frontend and four service APIs.

python scripts/verificar_despliegue_publico.py https://finanzen.example.com
Uses normal TLS verification. It never changes budgets or financial records.
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def main(base_url):
    parsed = urlsplit(base_url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise SystemExit("Indica una URL HTTPS sin credenciales ni parametros.")
    base_url = base_url.rstrip("/")
    checks = []

    def fetch(path):
        request = Request(base_url + path, headers={"User-Agent": "FinanZen-deployment-check"})
        with urlopen(request, timeout=90) as response:
            body = response.read()
            assert response.status == 200, (path, response.status)
            assert urlsplit(response.url).scheme == "https", "El servidor redirigio hacia HTTP."
            return body

    html = fetch("/").decode("utf-8")
    assert "FinanZen" in html and "profileButton" in html, "No se recibio el panel FinanZen."
    checks.append({"path": "/", "http": 200, "frontend": "FinanZen"})
    print("OK: panel HTTPS")
    for service in ("financial", "budgets", "notifications", "devices"):
        prefix = "/services/" + service
        health = json.loads(fetch(prefix + "/health"))
        assert health["status"] == "ok" and health["transport"] == "kafka", service
        assert health["workers"] and all(health["workers"].values()), service
        schema = json.loads(fetch(prefix + "/openapi.json"))
        assert schema.get("openapi") and schema.get("paths"), service
        assert b"swagger-ui" in fetch(prefix + "/docs"), service
        checks.append({"service": service, "http": 200, "health": health,
                       "openapi": schema["openapi"], "swagger": True})
        print("OK:", service, "HTTP 200 | Kafka | workers | OpenAPI | Swagger")
    output = Path(__file__).resolve().parents[1] / "reports/deployment"
    output.mkdir(parents=True, exist_ok=True)
    (output / "public-verification.json").write_text(json.dumps({
        "verified_at": datetime.now(timezone.utc).isoformat(), "base_url": base_url,
        "checks": checks, "tls_verification": True,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Despliegue HTTPS verificado. Registro: reports/deployment/public-verification.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verificar el despliegue publico de FinanZen")
    parser.add_argument("base_url", help="URL publica HTTPS del panel")
    args = parser.parse_args()
    main(args.base_url)
