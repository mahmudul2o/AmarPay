import os

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("AUTO_APPROVE", "true")
os.environ.setdefault("SMS_MAX_AGE_MINUTES", "1440")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.main import app
from app.services.invoices import add_payment_account, create_device, create_invoice
from app.web.routes import _payment_attempts


@pytest.fixture(autouse=True)
def reset_database():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    _payment_attempts.clear()
    yield


@pytest.fixture
def db() -> Session:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def invoice_bundle(db: Session):
    invoice = create_invoice(
        db,
        client_name="Test Client",
        description="Website design",
        amount_poisha=150000,
    )
    account = add_payment_account(
        db,
        provider="bkash",
        label="bKash personal",
        account_number="01700000000",
        account_holder="Test Owner",
        sort_order=1,
    )
    db.commit()
    return invoice, account


@pytest.fixture
def device_token(db: Session) -> str:
    _device, token = create_device(db, name="Test phone")
    db.commit()
    return token
