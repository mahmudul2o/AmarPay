from app.services.sms_parser import parse_sms


def test_parses_bkash_incoming_message():
    parsed = parse_sms(
        "bKash",
        "You have received Tk 1,500.00 from 01712345678. TrxID ABC123XYZ. "
        "Your new balance is Tk 2,000.00.",
    )
    assert parsed.provider == "bkash"
    assert parsed.transaction_id == "ABC123XYZ"
    assert parsed.amount_poisha == 150000
    assert parsed.sender_number == "01712345678"
    assert parsed.is_incoming_credit is True
    assert parsed.error is None


def test_parses_nagad_message_with_bdt_and_txnid():
    parsed = parse_sms(
        "Nagad",
        "You have received BDT 500 from 01812345678. TxnID NGD12345. Balance BDT 1,000.",
    )
    assert parsed.provider == "nagad"
    assert parsed.transaction_id == "NGD12345"
    assert parsed.amount_poisha == 50000
    assert parsed.sender_number == "01812345678"
    assert parsed.is_incoming_credit is True


def test_ignores_outgoing_transfer():
    parsed = parse_sms(
        "bKash",
        "You have sent Tk 500.00 to 01712345678. TrxID OUT12345. Your new balance is Tk 100.",
    )
    assert parsed.transaction_id == "OUT12345"
    assert parsed.amount_poisha == 50000
    assert parsed.is_incoming_credit is False


def test_does_not_accept_otp_messages():
    parsed = parse_sms("bKash", "Your bKash verification code is 123456. Do not share it.")
    assert parsed.is_incoming_credit is False
    assert parsed.error is not None


def test_missing_transaction_id_is_an_error():
    parsed = parse_sms("bKash", "You have received Tk 500.00 from 01712345678.")
    assert parsed.amount_poisha == 50000
    assert parsed.transaction_id is None
    assert parsed.error is not None


def test_parses_bkash_message_with_fee_balance_and_timestamp():
    parsed = parse_sms(
        "bKash",
        "You have received Tk 50.00 from 01300000000. Fee Tk 0.00. "
        "Balance Tk 99.19. TrxID DKT26FAKE1 at 29/11/2026 23:17. Money Received.",
    )
    assert parsed.provider == "bkash"
    assert parsed.transaction_id == "DKT26FAKE1"
    assert parsed.amount_poisha == 5000
    assert parsed.sender_number == "01300000000"
    assert parsed.is_incoming_credit is True
    assert parsed.error is None


def test_parses_nagad_labelled_credit_receipt_without_received_keyword():
    parsed = parse_sms(
        "NAGAD",
        "Amount: Tk 500.00\nSender: 01800000000\nRef: N/A\n"
        "TxnID: NGD7FAKE1\nBalance: Tk 501.08\n01/11/2026 23:29",
    )
    assert parsed.provider == "nagad"
    assert parsed.transaction_id == "NGD7FAKE1"
    assert parsed.amount_poisha == 50000
    assert parsed.sender_number == "01800000000"
    assert parsed.is_incoming_credit is True
    assert parsed.error is None


def test_labelled_send_money_receipt_is_not_treated_as_credit():
    parsed = parse_sms(
        "Wallet",
        "Amount: Tk 500.00\nReceiver: 01800000000\nTxnID: NGD7FAKE1\nBalance: Tk 501.08",
    )
    assert parsed.is_incoming_credit is False


def test_supports_dashed_bangladeshi_phone_numbers():
    parsed = parse_sms(
        "Nagad",
        "You have received Tk 100.00 from 01911-223344. TxnID NGD99887. Balance Tk 200.00",
    )
    assert parsed.sender_number == "01911223344"
    assert parsed.amount_poisha == 10000


def test_supports_commas_and_decimal_amounts():
    parsed = parse_sms(
        "Upay",
        "You have received Tk 12,345.67 from 01912345678. TrxID UPAY9988.",
    )
    assert parsed.amount_poisha == 1234567
    assert parsed.provider == "upay"


def test_reads_the_balance_from_bkash_fee_style_message():
    parsed = parse_sms(
        "bKash",
        "You have received Tk 50.00 from 01300000000. Fee Tk 0.00. "
        "Balance Tk 99.19. TrxID DKT26FAKE1 at 29/11/2026 23:17. Money Received.",
    )
    assert parsed.amount_poisha == 5000
    assert parsed.balance_poisha == 9919


def test_reads_the_balance_from_labelled_nagad_receipt():
    parsed = parse_sms(
        "NAGAD",
        "Amount: Tk 500.00\nSender: 01800000000\nRef: N/A\n"
        "TxnID: NGD7FAKE1\nBalance: Tk 501.08\n01/11/2026 23:29",
    )
    assert parsed.amount_poisha == 50000
    assert parsed.balance_poisha == 50108


def test_zero_balance_is_valid_on_a_debit():
    parsed = parse_sms(
        "bKash",
        "You have sent Tk 500.00 to 01712345678. TrxID OUT12345. "
        "Your new balance is Tk 0.00.",
    )
    assert parsed.balance_poisha == 0
    assert parsed.is_incoming_credit is False


def test_message_without_balance_leaves_it_empty():
    parsed = parse_sms(
        "Nagad",
        "You have received Tk 100.00 from 01911-223344. TxnID NGD99887.",
    )
    assert parsed.balance_poisha is None


def test_rocket_style_message_with_balance():
    parsed = parse_sms(
        "Rocket",
        "You have received Tk. 500.00 from 01712345678. Your new balance is "
        "Tk. 1,000.00. TxnID: 7A6B5C4D3E. Thank you for using Rocket.",
    )
    assert parsed.provider == "rocket"
    assert parsed.transaction_id == "7A6B5C4D3E"
    assert parsed.amount_poisha == 50000
    assert parsed.balance_poisha == 100000
    assert parsed.is_incoming_credit is True


def test_upay_style_message_with_balance():
    parsed = parse_sms(
        "Upay",
        "You have received Tk 500.00 from 01912345678. TrxID UPAY998877. "
        "Balance Tk 1,500.00.",
    )
    assert parsed.provider == "upay"
    assert parsed.transaction_id == "UPAY998877"
    assert parsed.balance_poisha == 150000
