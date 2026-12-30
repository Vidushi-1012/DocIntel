def test_health_reports_real_database(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database_mode"] == "sqlite_dev_fallback"
    assert body["auth_mode"] == "local"


def test_register_login_and_me(client):
    reg = client.post("/api/auth/register", json={"email": "User@Example.COM", "password": "password-1234"})
    assert reg.status_code == 200
    token = reg.json()["access_token"]
    assert reg.json()["user"]["email"] == "user@example.com"

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "user@example.com"

    dup = client.post("/api/auth/register", json={"email": "user@example.com", "password": "password-1234"})
    assert dup.status_code == 409

    bad = client.post("/api/auth/login", json={"email": "user@example.com", "password": "wrong-password"})
    assert bad.status_code == 401

    ok = client.post("/api/auth/login", json={"email": "user@example.com", "password": "password-1234"})
    assert ok.status_code == 200


def test_validation_errors_are_readable_and_do_not_echo_submitted_values(client):
    response = client.post(
        "/api/auth/register",
        json={"email": "valid@example.com", "password": "short"},
    )

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "password" in body["error"]["message"]
    assert "at least 8 characters" in body["error"]["message"]
    assert "short" not in response.text
    assert "input" not in response.text
    assert "ctx" not in response.text


def test_invalid_credentials_and_expired_token_messages(client):
    from datetime import datetime, timedelta, timezone
    import jwt
    from app.core.config import settings

    client.post("/api/auth/register", json={"email": "auth@example.com", "password": "password-1234"})
    bad = client.post("/api/auth/login", json={"email": "auth@example.com", "password": "wrong-password"})
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert bad.json()["error"]["message"] == "Incorrect email or password."

    ok = client.post("/api/auth/login", json={"email": "auth@example.com", "password": "password-1234"})
    assert ok.status_code == 200
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {ok.json()['access_token']}"}).status_code == 200

    now = datetime.now(timezone.utc)
    expired = jwt.encode(
        {"sub": "auth@example.com", "iss": "docintel-local",
         "iat": int((now - timedelta(hours=2)).timestamp()),
         "exp": int((now - timedelta(hours=1)).timestamp())},
        settings.local_jwt_secret, algorithm="HS256",
    )
    resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "TOKEN_EXPIRED"


def test_unauthenticated_endpoints_rejected(client):
    assert client.get("/api/documents").status_code == 401
    assert client.get("/api/dashboard/stats").status_code == 401
    assert client.post("/api/search", json={"query": "invoice"}).status_code == 401
    assert client.post("/api/ask", json={"question": "total"}).status_code == 401
    assert client.post("/api/documents/upload", files={"file": ("a.pdf", b"%PDF-1.4", "application/pdf")}).status_code == 401


def test_string_id_columns_avoid_postgres_uuid_cast_regression():
    """Live Supabase ID columns are varchar; Uuid() emits ::UUID and breaks db.refresh(user).

    Keep ORM ID/FK columns as String(36) so PostgreSQL binds plain text.
    """
    from pathlib import Path
    from sqlalchemy import String
    from sqlalchemy.dialects import postgresql
    from app.db.base import Base
    from app.db.models import User, new_id

    id_columns = [
        column
        for table in Base.metadata.sorted_tables
        for column in table.columns
        if column.primary_key or column.foreign_keys
    ]
    assert id_columns
    for column in id_columns:
        assert isinstance(column.type, String), (column.table.name, column.name, column.type)
        assert column.type.length == 36, (column.table.name, column.name, column.type.length)

    # PostgreSQL compilation must not append a ::UUID cast to bound ID parameters.
    stmt = User.__table__.select().where(User.id == "00000000-0000-0000-0000-000000000000")
    compiled = str(stmt.compile(dialect=postgresql.dialect()))
    assert "::UUID" not in compiled.upper()
    assert len(new_id()) == 36

    migration = (Path(__file__).resolve().parents[1] / "migrations" / "001_initial.sql").read_text(encoding="utf-8")
    assert "UUID PRIMARY KEY" not in migration.upper()
    assert "VARCHAR(36) PRIMARY KEY" in migration.upper()
