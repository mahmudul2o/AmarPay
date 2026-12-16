import re
from datetime import datetime, timezone

from sqlalchemy import select

from app.core.security import hash_password, hash_token
from app.models import AdminRecoveryCode, AdminSession, AdminUser, AuditLog
from app.services.totp import new_recovery_codes, new_secret, normalize_recovery_code, totp_code
from app.web.auth import _mfa_failures

PASSWORD = "test-password-123"


def _form_token(client, path="/admin/login", field="form_token") -> str:
    response = client.get(path)
    assert response.status_code == 200
    match = re.search(rf'name="{field}" value="([^"]+)"', response.text)
    assert match is not None
    return match.group(1)


def _make_admin(db, *, mfa: bool = False, recovery: int = 0) -> AdminUser:
    user = AdminUser(
        email="owner@example.com",
        display_name="Test Owner",
        password_hash=hash_password(PASSWORD),
        active=True,
    )
    if mfa:
        user.totp_secret = new_secret()
        user.totp_confirmed_at = datetime.now(timezone.utc)
    db.add(user)
    db.commit()

    if recovery:
        _seed_recovery_codes(db, user, recovery)
    return user


def _seed_recovery_codes(db, user: AdminUser, count: int) -> list[str]:
    codes = new_recovery_codes(count)
    for code in codes:
        db.add(
            AdminRecoveryCode(
                admin_user_id=user.id,
                code_hash=hash_token(normalize_recovery_code(code)),
            )
        )
    db.commit()
    return codes


def _login(client, password=PASSWORD):
    token = _form_token(client)
    return client.post(
        "/admin/login",
        data={"email": "owner@example.com", "password": password, "next": "/admin", "form_token": token},
        follow_redirects=False,
    )


def _mfa_post(client, code: str):
    token = _form_token(client, path="/admin/mfa", field="csrf_token")
    return client.post(
        "/admin/mfa",
        data={"code": code, "next": "/admin", "csrf_token": token},
        follow_redirects=False,
    )


def _reset_mfa_state():
    _mfa_failures.clear()


def test_login_with_mfa_asks_for_the_second_step(client, db):
    _reset_mfa_state()
    user = _make_admin(db, mfa=True)

    response = _login(client)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/admin/mfa")

    session = db.scalar(select(AdminSession))
    assert session.mfa_verified is False

    blocked = client.get("/admin", follow_redirects=False)
    assert blocked.status_code == 303
    assert blocked.headers["location"].startswith("/admin/mfa")

    assert user.mfa_enabled is True


def test_correct_code_finishes_the_login(client, db):
    _reset_mfa_state()
    user = _make_admin(db, mfa=True)
    _login(client)

    response = _mfa_post(client, totp_code(user.totp_secret))
    assert response.status_code == 303
    assert response.headers["location"] == "/admin"

    db.expire_all()
    assert db.scalar(select(AdminSession)).mfa_verified is True
    assert client.get("/admin", follow_redirects=False).status_code == 200

    actions = [row.action for row in db.scalars(select(AuditLog)).all()]
    assert "admin.mfa_ok" in actions


def test_wrong_code_keeps_the_session_pending(client, db):
    _reset_mfa_state()
    _make_admin(db, mfa=True)
    _login(client)

    response = _mfa_post(client, "000000")
    assert response.status_code == 400
    assert "not valid" in response.text

    db.expire_all()
    assert db.scalar(select(AdminSession)).mfa_verified is False
    assert client.get("/admin", follow_redirects=False).status_code == 303


def test_recovery_code_works_once(client, db):
    _reset_mfa_state()
    _make_admin(db, mfa=True, recovery=1)
    _login(client)

    codes = list(db.scalars(select(AdminRecoveryCode)).all())
    stored = db.get(AdminRecoveryCode, codes[0].id)
    # The plaintext is not stored, so regenerate a known code for this test.
    plain = new_recovery_codes(1)[0]
    stored.code_hash = hash_token(normalize_recovery_code(plain))
    db.commit()

    response = _mfa_post(client, plain)
    assert response.status_code == 303

    db.refresh(stored)
    assert stored.used_at is not None


def test_five_wrong_codes_end_the_session(client, db):
    _reset_mfa_state()
    _make_admin(db, mfa=True)
    _login(client)

    for _ in range(5):
        _mfa_post(client, "000000")

    response = _mfa_post(client, "000000")
    assert response.status_code == 303
    assert response.headers["location"].startswith("/admin/login")

    db.expire_all()
    assert db.scalar(select(AdminSession)).revoked is True


def test_security_page_shows_status(client, db):
    _reset_mfa_state()
    _make_admin(db)
    _login(client)

    response = client.get("/admin/security")
    assert response.status_code == 200
    assert "Two-factor authentication" in response.text
    assert "Set up MFA" in response.text


def test_enable_and_confirm_mfa_issues_recovery_codes(client, db):
    _reset_mfa_state()
    user = _make_admin(db)
    _login(client)

    csrf = _form_token(client, path="/admin/security", field="csrf_token")
    started = client.post(
        "/admin/security/enable",
        data={"password": PASSWORD, "csrf_token": csrf},
        follow_redirects=False,
    )
    assert started.status_code == 303

    db.expire_all()
    user = db.get(AdminUser, user.id)
    assert user.totp_secret
    assert user.mfa_enabled is False

    page = client.get("/admin/security")
    assert user.totp_secret in page.text

    csrf = _form_token(client, path="/admin/security", field="csrf_token")
    confirmed = client.post(
        "/admin/security/confirm",
        data={"code": totp_code(user.totp_secret), "csrf_token": csrf},
    )
    assert confirmed.status_code == 200
    assert "Save these recovery codes now" in confirmed.text

    db.expire_all()
    user = db.get(AdminUser, user.id)
    assert user.mfa_enabled is True
    assert len(list(db.scalars(select(AdminRecoveryCode)).all())) == 10


def test_disable_mfa_requires_password_and_code(client, db):
    _reset_mfa_state()
    user = _make_admin(db, mfa=True)
    _login(client)
    _mfa_post(client, totp_code(user.totp_secret))

    csrf = _form_token(client, path="/admin/security", field="csrf_token")
    wrong = client.post(
        "/admin/security/disable",
        data={"password": PASSWORD, "code": "000000", "csrf_token": csrf},
    )
    assert wrong.status_code == 400

    db.expire_all()
    assert db.get(AdminUser, user.id).mfa_enabled is True

    csrf = _form_token(client, path="/admin/security", field="csrf_token")
    ok = client.post(
        "/admin/security/disable",
        data={"password": PASSWORD, "code": totp_code(user.totp_secret), "csrf_token": csrf},
        follow_redirects=False,
    )
    assert ok.status_code == 303

    db.expire_all()
    assert db.get(AdminUser, user.id).mfa_enabled is False
