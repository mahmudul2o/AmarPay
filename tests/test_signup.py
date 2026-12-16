import re

from sqlalchemy import select

from app.models import AdminSession, AdminUser, AuditLog

VALID = {
    "email": "owner@example.com",
    "display_name": "Owner",
    "password": "strong-password-1",
    "confirm_password": "strong-password-1",
}


def _form_token(client, path: str = "/admin/signup") -> str:
    response = client.get(path)
    assert response.status_code == 200, response.text
    match = re.search(r'name="form_token" value="([^"]+)"', response.text)
    assert match is not None
    return match.group(1)


def _signup(client, **overrides):
    data = {**VALID, **overrides, "form_token": _form_token(client)}
    return client.post("/admin/signup", data=data, follow_redirects=False)


def test_signup_creates_the_first_admin_and_signs_in(client, db):
    response = _signup(client)

    assert response.status_code == 303
    assert response.headers["location"] == "/admin"

    db.expire_all()
    user = db.scalar(select(AdminUser))
    assert user.email == "owner@example.com"
    assert user.display_name == "Owner"
    assert user.password_hash != VALID["password"]
    assert db.scalar(select(AdminSession)) is not None
    actions = [row.action for row in db.scalars(select(AuditLog)).all()]
    assert "admin.signup" in actions
    assert "amarpay_admin" in client.cookies


def test_signup_derives_a_name_when_none_is_given(client, db):
    response = _signup(client, email="mahmudul.hasan@example.com", display_name="")

    assert response.status_code == 303
    db.expire_all()
    assert db.scalar(select(AdminUser)).display_name == "Mahmudul Hasan"


def test_signup_rejects_a_short_password(client, db):
    response = _signup(client, password="short1", confirm_password="short1")

    assert response.status_code == 400
    assert "at least 10 characters" in response.text
    db.expire_all()
    assert db.scalar(select(AdminUser)) is None


def test_signup_rejects_mismatched_passwords(client, db):
    response = _signup(client, confirm_password="different-password-1")

    assert response.status_code == 400
    assert "do not match" in response.text
    db.expire_all()
    assert db.scalar(select(AdminUser)) is None


def test_signup_rejects_an_invalid_email(client, db):
    response = _signup(client, email="not-an-email")

    assert response.status_code == 400
    assert "valid email" in response.text
    db.expire_all()
    assert db.scalar(select(AdminUser)) is None


def test_signup_rejects_a_password_without_a_number(client, db):
    response = _signup(client, password="onlyletterpass", confirm_password="onlyletterpass")

    assert response.status_code == 400
    assert "letter and one number" in response.text


def test_signup_is_closed_after_the_first_admin(client, db):
    _signup(client)
    client.cookies.clear()

    page = client.get("/admin/signup", follow_redirects=False)
    assert page.status_code == 303
    assert page.headers["location"] == "/admin/login"

    token = _form_token(client, path="/admin/login")
    second = client.post(
        "/admin/signup",
        data={
            "email": "second@example.com",
            "password": "another-password-1",
            "confirm_password": "another-password-1",
            "form_token": token,
        },
        follow_redirects=False,
    )
    assert second.headers["location"] == "/admin/login"

    db.expire_all()
    assert len(db.scalars(select(AdminUser)).all()) == 1


def test_login_page_links_to_signup_on_a_fresh_install(client):
    response = client.get("/admin/login")

    assert response.status_code == 200
    assert "/admin/signup" in response.text
