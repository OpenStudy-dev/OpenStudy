"""TOTP endpoints act only on the signed-in user's own factor.

Regression for the report where a signed-in member could call
/api/auth/totp/setup + /enable and overwrite the operator's TOTP secret.
"""
from __future__ import annotations

import uuid

import pyotp
import pytest
import pytest_asyncio
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient

import app.db as db_module
from app.auth import SENTINEL_USER_ID
from app.config import get_settings
from app.services import totp as totp_svc


_PASSWORD = "test-password-1234"
_HASH = PasswordHasher().hash(_PASSWORD)
_OPERATOR_EMAIL = "operator@local"
_MEMBER_EMAIL = "member@local"


@pytest_asyncio.fixture
async def app_client(db_conn, monkeypatch):
    member_id = uuid.uuid4()
    async with db_conn.connection() as conn, conn.cursor() as cur:
        await cur.execute(
            "UPDATE users SET password_hash = %s WHERE email = %s", (_HASH, _OPERATOR_EMAIL)
        )
        await cur.execute(
            "INSERT INTO users (id, email, display_name, password_hash) VALUES (%s, %s, %s, %s)",
            (str(member_id), _MEMBER_EMAIL, "Member", _HASH),
        )
    get_settings.cache_clear()
    monkeypatch.setattr(db_module, "_pool", db_conn)

    from app.main import create_app

    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="https://test") as ac:
        yield ac, member_id
    get_settings.cache_clear()


async def _login(client: AsyncClient, email: str, totp_code: str | None = None) -> None:
    client.cookies.clear()
    body = {"email": email, "password": _PASSWORD}
    if totp_code:
        body["totp_code"] = totp_code
    r = await client.post("/api/auth/login", json=body)
    assert r.status_code == 200, r.text


async def _enroll(client: AsyncClient) -> str:
    setup = await client.post("/api/auth/totp/setup")
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    enable = await client.post("/api/auth/totp/enable", json={"code": pyotp.TOTP(secret).now()})
    assert enable.status_code == 200, enable.text
    return secret


@pytest.mark.asyncio
async def test_member_enrollment_does_not_touch_operator(app_client):
    client, member_id = app_client
    op_secret = pyotp.random_base32()
    await totp_svc.set_pending(SENTINEL_USER_ID, op_secret)
    await totp_svc.enable(SENTINEL_USER_ID)

    await _login(client, _MEMBER_EMAIL)
    member_secret = await _enroll(client)

    assert await totp_svc.get_state(SENTINEL_USER_ID) == (True, op_secret)
    assert await totp_svc.get_state(member_id) == (True, member_secret)

    # The operator still signs in with their own authenticator.
    await _login(client, _OPERATOR_EMAIL, pyotp.TOTP(op_secret).now())


@pytest.mark.asyncio
async def test_session_reports_the_callers_own_totp_state(app_client):
    client, _ = app_client
    await _login(client, _OPERATOR_EMAIL)
    await _enroll(client)

    await _login(client, _MEMBER_EMAIL)
    r = await client.get("/api/auth/session")
    assert r.json() == {"authed": True, "totp_enabled": False}


@pytest.mark.asyncio
async def test_setup_refused_while_enabled(app_client):
    client, member_id = app_client
    await _login(client, _MEMBER_EMAIL)
    secret = await _enroll(client)

    again = await client.post("/api/auth/totp/setup")
    assert again.status_code == 409, again.text
    assert await totp_svc.get_state(member_id) == (True, secret)


@pytest.mark.asyncio
async def test_disable_needs_the_callers_own_code(app_client):
    client, member_id = app_client
    op_secret = pyotp.random_base32()
    await totp_svc.set_pending(SENTINEL_USER_ID, op_secret)
    await totp_svc.enable(SENTINEL_USER_ID)

    await _login(client, _MEMBER_EMAIL)
    member_secret = await _enroll(client)

    # The operator's code can't disable the member's factor, and vice versa.
    wrong = await client.post("/api/auth/totp/disable", json={"code": pyotp.TOTP(op_secret).now()})
    assert wrong.status_code == 401, wrong.text
    ok = await client.post("/api/auth/totp/disable", json={"code": pyotp.TOTP(member_secret).now()})
    assert ok.status_code == 200, ok.text
    assert await totp_svc.get_state(member_id) == (False, None)
    assert await totp_svc.get_state(SENTINEL_USER_ID) == (True, op_secret)
