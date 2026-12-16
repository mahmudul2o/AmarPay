from __future__ import annotations

import re

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.session import get_db
from app.models import AdminUser
from app.services.review import record_audit
from app.web.auth import (
    check_login_token,
    create_session,
    issue_login_token,
    set_session_cookie,
)
from app.web.templating import templates

router = APIRouter(prefix="/admin", tags=["admin-signup"])

EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def admin_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(AdminUser)) or 0


def _render(
    request: Request,
    *,
    error: str | None = None,
    form: dict | None = None,
    status_code: int = 200,
):
    return templates.TemplateResponse(
        request=request,
        name="admin/signup.html",
        context={
            "request": request,
            "error": error,
            "form": form or {"email": "", "display_name": ""},
            "form_token": issue_login_token(),
        },
        status_code=status_code,
    )


@router.get("/signup")
def signup_page(request: Request, db: Session = Depends(get_db)):
    # First-run only. Account changes after this go through the signed-in pages.
    if admin_count(db) > 0:
        return RedirectResponse(url="/admin/login", status_code=303)
    return _render(request)


@router.post("/signup")
def signup_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(""),
    display_name: str = Form(""),
    form_token: str = Form(""),
    db: Session = Depends(get_db),
):
    if admin_count(db) > 0:
        return RedirectResponse(url="/admin/login", status_code=303)

    cleaned_email = email.strip().lower()
    cleaned_name = display_name.strip()
    form = {"email": cleaned_email, "display_name": cleaned_name}

    if not check_login_token(form_token):
        return _render(
            request, error="This form expired. Please try again.", form=form, status_code=400
        )
    if not EMAIL_RE.fullmatch(cleaned_email):
        return _render(
            request, error="Enter a valid email address.", form=form, status_code=400
        )
    if len(password) < 10:
        return _render(
            request,
            error="Use at least 10 characters for the password.",
            form=form,
            status_code=400,
        )
    if password != confirm_password:
        return _render(
            request, error="The two passwords do not match.", form=form, status_code=400
        )
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return _render(
            request,
            error="Include at least one letter and one number.",
            form=form,
            status_code=400,
        )

    fallback = cleaned_email.split("@")[0].replace(".", " ").replace("_", " ").title()
    user = AdminUser(
        email=cleaned_email,
        display_name=cleaned_name or fallback or "Owner",
        password_hash=hash_password(password),
        active=True,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        # A second request created the owner at the same time.
        db.rollback()
        return RedirectResponse(url="/admin/login", status_code=303)

    _session, raw_token = create_session(db, user, request)
    record_audit(
        db,
        actor=user.email,
        action="admin.signup",
        target_type="admin_user",
        target_id=user.id,
        ip=request.client.host if request.client else None,
    )
    db.commit()

    response = RedirectResponse(url="/admin", status_code=303)
    set_session_cookie(response, request, raw_token)
    return response
