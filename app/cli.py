from __future__ import annotations

import argparse
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import select

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.models import Invoice
from app.services.invoices import (
    add_payment_account,
    create_device,
    create_invoice,
    get_active_accounts,
)

settings = get_settings()


def _amount_to_poisha(value: str) -> int:
    try:
        amount = Decimal(value.replace(",", ""))
    except InvalidOperation as exc:
        raise SystemExit("Amount must be a number, for example 1500 or 1500.50.") from exc
    if amount <= 0:
        raise SystemExit("Amount must be greater than zero.")
    if amount.as_tuple().exponent < -2:
        raise SystemExit("Amount can have at most two decimal places.")
    return int((amount * 100).quantize(Decimal(1)))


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
        db.commit()
        print(f"Device created: {device.name} (id={device.id})")
        print("Store this token in the Android app. It will not be shown again:")
        print(token)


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

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
