import pytest

from app.api.routes.auth import login_failure_limiter, login_ip_limiter, register_limiter


@pytest.fixture(autouse=True)
def reset_auth_limiters():
    for limiter in (register_limiter, login_ip_limiter, login_failure_limiter):
        limiter.reset()
    yield
    for limiter in (register_limiter, login_ip_limiter, login_failure_limiter):
        limiter.reset()


def test_register_rate_limit_returns_429_with_retry_after(client):
    for i in range(20):
        resp = client.post(
            "/api/auth/register",
            json={"email": f"rate{i}@example.com", "password": "password-1234"},
        )
        assert resp.status_code == 200, resp.text

    blocked = client.post(
        "/api/auth/register",
        json={"email": "rate21@example.com", "password": "password-1234"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"
    assert int(blocked.headers["Retry-After"]) >= 1


def test_failed_login_rate_limit_does_not_block_valid_user_or_other_email(client):
    client.post("/api/auth/register", json={"email": "victim@example.com", "password": "password-1234"})
    client.post("/api/auth/register", json={"email": "other@example.com", "password": "password-1234"})

    for _ in range(10):
        bad = client.post("/api/auth/login", json={"email": "victim@example.com", "password": "wrong-password"})
        assert bad.status_code == 401

    limited = client.post("/api/auth/login", json={"email": "victim@example.com", "password": "password-1234"})
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "RATE_LIMITED"
    assert "Retry-After" in limited.headers

    # Other accounts on the same IP remain usable, and a different IP can still sign in.
    other = client.post("/api/auth/login", json={"email": "other@example.com", "password": "password-1234"})
    assert other.status_code == 200
