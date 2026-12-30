import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

os.environ.update({
    "DATABASE_URL": "sqlite:///:memory:",
    "AUTH_MODE": "local",
    "LOCAL_JWT_SECRET": "unit-test-secret-not-for-production",
    "AI_PROVIDER": "local_heuristic",
    "WORKER_ENABLED": "false",
    "STORAGE_BACKEND": "local",
    "LOCAL_STORAGE_PATH": str(ROOT / "backend" / "data" / "test-files"),
    "APP_ENV": "testing",
})

from app.core.config import get_settings  # noqa: E402
from app.db.base import Base, engine, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.services.worker import run_pending_jobs  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    # Auth rate limiters are process-global; each test starts from a clean window.
    from app.api.routes.auth import login_failure_limiter, login_ip_limiter, register_limiter

    for limiter in (register_limiter, login_ip_limiter, login_failure_limiter):
        limiter.reset()
    Base.metadata.drop_all(bind=engine)
    init_db(engine)
    yield
    Base.metadata.drop_all(bind=engine)
    for limiter in (register_limiter, login_ip_limiter, login_failure_limiter):
        limiter.reset()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def auth_headers(client):
    resp = client.post("/api/auth/register", json={"email": "alice@example.com", "password": "strong-password-123"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture
def other_headers(client):
    resp = client.post("/api/auth/register", json={"email": "bob@example.com", "password": "strong-password-456"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def create_pdf_bytes(lines: list[str]) -> bytes:
    import fitz

    doc = fitz.open()
    page = doc.new_page()
    text = "\n".join(lines)
    page.insert_text((72, 90), text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def upload_pdf(client, headers, name="invoice.pdf", lines=None):
    if lines is None:
        lines = [
            "INVOICE",
            "Invoice Number: INV-2026-0042",
            "Invoice Date: 2026-01-15",
            "Vendor: Acme Supplies Ltd",
            "Bill To: Northwind Corp",
            "Description: Office chairs Qty 2 @ 150.00 300.00",
            "Subtotal: 300.00",
            "Tax Amount: 30.00",
            "Total Amount: 330.00",
            "Currency: USD",
            "Due Date: 2026-02-15",
        ]
    return client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": (name, create_pdf_bytes(lines), "application/pdf")},
    )


def process_all():
    return run_pending_jobs(max_jobs=10)
