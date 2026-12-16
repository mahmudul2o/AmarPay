from __future__ import annotations

import argparse
from datetime import date
from getpass import getpass
from urllib.parse import quote

from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.models import AdminUser, Invoice, PaymentSubmission
from app.models.enums import SubmissionStatus
from app.services.invoices import (
    add_payment_account,
    create_device,
    create_invoice,
    create_pairing_code,
    get_active_accounts,
    mark_overdue_invoices,
    parse_amount,
)
from app.services.qr import qr_terminal

settings = get_settings()


def _amount_to_poisha(value: str) -> int:
    try:
        return parse_amount(value)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc


def cmd_init_db(_: argparse.Namespace) -> None:
    Base.metadata.create_all(bind=engine)
    print("Database tables created.")


def cmd_seed_demo(_: argparse.Namespace) -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        accounts = get_active_accounts(db)
        if not accounts:
            add_payment_account(
                db,
                provider="bkash",
                label="bKash personal",
                account_number="01700000000",
                account_holder="Demo Account",
                account_type="personal",
                instructions="Send the exact invoice amount using the Send Money option.",
                sort_order=1,
            )
            add_payment_account(
                db,
                provider="nagad",
                label="Nagad personal",
                account_number="01800000000",
                account_holder="Demo Account",
                account_type="personal",
                instructions="Send the exact invoice amount using the Send Money option.",
                sort_order=2,
            )
            add_payment_account(
                db,
                provider="rocket",
                label="Rocket personal",
                account_number="01900000000",
                account_holder="Demo Account",
                account_type="personal",
                sort_order=3,
            )
            add_payment_account(
                db,
                provider="upay",
                label="Upay personal",
                account_number="01600000000",
                account_holder="Demo Account",
                account_type="personal",
                sort_order=4,
            )

        invoice = create_invoice(
            db,
            client_name="Demo Client",
            description="Demo invoice for the payment flow",
            amount_poisha=150000,
            notes="This is a local demo invoice. Replace the wallet numbers with your own.",
        )
        db.commit()
        print(f"Demo invoice: {settings.base_url}/i/{invoice.public_token}")
        print(f"Invoice number: {invoice.invoice_number}")


def cmd_create_device(args: argparse.Namespace) -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        device, token = create_device(db, name=args.name, platform=args.platform)
        code = create_pairing_code(db, device)
        db.commit()
        print(f"Device created: {device.name} (id={device.id})")
        print("Manual setup token (shown once; prefer the single-use QR code below):")
        print(token)
        pairing_uri = (
            f"amarpay://pair?server={quote(settings.base_url.rstrip('/'), safe='')}"
            f"&code={quote(code, safe='')}"
        )
        print("Pairing link (single-use, expires in 10 minutes):")
        print(pairing_uri)
        print()
        print(qr_terminal(pairing_uri))


def cmd_add_account(args: argparse.Namespace) -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        account = add_payment_account(
            db,
            provider=args.provider,
            label=args.label,
            account_number=args.number,
            account_holder=args.holder,
            account_type=args.account_type,
            instructions=args.instructions,
            sort_order=args.sort_order,
        )
        db.commit()
        print(f"Payment account added: {account.provider} · {account.label} · {account.account_number}")


def cmd_create_invoice(args: argparse.Namespace) -> None:
    Base.metadata.create_all(bind=engine)
    due_date = None
    if args.due_date:
        try:
            due_date = date.fromisoformat(args.due_date)
        except ValueError as exc:
            raise SystemExit("Due date must use YYYY-MM-DD.") from exc

    with SessionLocal() as db:
        invoice = create_invoice(
            db,
            client_name=args.client,
            description=args.description,
            amount_poisha=_amount_to_poisha(args.amount),
            client_email=args.email,
            client_phone=args.phone,
            due_date=due_date,
            notes=args.notes,
        )
        db.commit()
        print(f"Invoice created: {invoice.invoice_number}")
        print(f"Link: {settings.base_url}/i/{invoice.public_token}")


def cmd_list_invoices(_: argparse.Namespace) -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        invoices = list(db.scalars(select(Invoice).order_by(Invoice.id.desc())))
        if not invoices:
            print("No invoices yet.")
            return
        for invoice in invoices:
            print(
                f"{invoice.invoice_number} | {invoice.client_name} | "
                f"{invoice.amount_poisha / 100:.2f} BDT | {invoice.status} | "
                f"{settings.base_url}/i/{invoice.public_token}"
            )


def cmd_mark_overdue(_: argparse.Namespace) -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        marked = mark_overdue_invoices(db)
        db.commit()
        print(f"Marked {marked} invoice(s) overdue.")


def cmd_create_admin(args: argparse.Namespace) -> None:
    Base.metadata.create_all(bind=engine)
    email = args.email.strip().lower()
    if not email or "@" not in email:
        raise SystemExit("Enter a valid email address.")

    password = args.password
    if not password:
        password = getpass("Password (minimum 10 characters): ")
        confirm = getpass("Confirm password: ")
        if password != confirm:
            raise SystemExit("Passwords do not match.")
    if len(password) < 10:
        raise SystemExit("Use a password with at least 10 characters.")

    with SessionLocal() as db:
        existing = db.scalar(select(AdminUser).where(AdminUser.email == email))
        if existing is not None:
            raise SystemExit("An admin with that email already exists.")
        user = AdminUser(
            email=email,
            display_name=args.name.strip() or email.split("@")[0],
            password_hash=hash_password(password),
            active=True,
        )
        db.add(user)
        db.commit()
        print(f"Admin created: {user.display_name} <{user.email}>")


def cmd_set_admin_password(args: argparse.Namespace) -> None:
    Base.metadata.create_all(bind=engine)
    email = args.email.strip().lower()
    with SessionLocal() as db:
        user = db.scalar(select(AdminUser).where(AdminUser.email == email))
        if user is None:
            raise SystemExit("No admin exists with that email.")

        password = args.password
        if not password:
            password = getpass("New password (minimum 10 characters): ")
            confirm = getpass("Confirm new password: ")
            if password != confirm:
                raise SystemExit("Passwords do not match.")
        if len(password) < 10:
            raise SystemExit("Use a password with at least 10 characters.")

        user.password_hash = hash_password(password)
        for session in user.sessions:
            session.revoked = True
        db.commit()
        print("Password updated. Existing admin sessions were signed out.")


def cmd_list_reviews(_: argparse.Namespace) -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        submissions = list(
            db.scalars(
                select(PaymentSubmission)
                .where(PaymentSubmission.status == SubmissionStatus.PENDING_REVIEW.value)
                .order_by(PaymentSubmission.id.asc())
            )
        )
        if not submissions:
            print("No payments are waiting for review.")
            return
        for submission in submissions:
            invoice = submission.invoice
            print(
                f"{invoice.invoice_number} | {invoice.client_name} | "
                f"{invoice.amount_poisha / 100:.2f} BDT | trx {submission.transaction_id} | "
                f"{submission.review_note or 'no note'}"
            )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="amarpay", description="AmarPay local commands")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init-db", help="Create database tables")
    p.set_defaults(func=cmd_init_db)

    p = sub.add_parser("seed-demo", help="Create demo wallets and an invoice")
    p.set_defaults(func=cmd_seed_demo)

    p = sub.add_parser("create-device", help="Create an Android device token")
    p.add_argument("--name", required=True)
    p.add_argument("--platform", default="android")
    p.set_defaults(func=cmd_create_device)

    p = sub.add_parser("create-admin", help="Create an owner admin login")
    p.add_argument("--email", required=True)
    p.add_argument("--name", default="")
    p.add_argument(
        "--password",
        default=None,
        help="Only for local testing; omit to be prompted securely.",
    )
    p.set_defaults(func=cmd_create_admin)

    p = sub.add_parser("list-reviews", help="List payments waiting for review")
    p.set_defaults(func=cmd_list_reviews)

    p = sub.add_parser("set-admin-password", help="Change an owner admin password")
    p.add_argument("--email", required=True)
    p.add_argument(
        "--password",
        default=None,
        help="Only for local testing; omit to be prompted securely.",
    )
    p.set_defaults(func=cmd_set_admin_password)

    p = sub.add_parser("add-account", help="Add a wallet payment account")
    p.add_argument("--provider", required=True, choices=["bkash", "nagad", "rocket", "upay", "other"])
    p.add_argument("--label", required=True)
    p.add_argument("--number", required=True)
    p.add_argument("--holder", required=True)
    p.add_argument("--account-type", default="personal")
    p.add_argument("--instructions", default=None)
    p.add_argument("--sort-order", type=int, default=0)
    p.set_defaults(func=cmd_add_account)

    p = sub.add_parser("create-invoice", help="Create a one-time invoice")
    p.add_argument("--client", required=True)
    p.add_argument("--description", required=True)
    p.add_argument("--amount", required=True, help="BDT amount, for example 1500 or 1500.50")
    p.add_argument("--email", default=None)
    p.add_argument("--phone", default=None)
    p.add_argument("--due-date", default=None, help="YYYY-MM-DD")
    p.add_argument("--notes", default=None)
    p.set_defaults(func=cmd_create_invoice)

    p = sub.add_parser("list-invoices", help="List invoices")
    p.set_defaults(func=cmd_list_invoices)

    p = sub.add_parser("mark-overdue-invoices", help="Mark past-due invoices overdue")
    p.set_defaults(func=cmd_mark_overdue)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
