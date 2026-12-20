import csv
import tempfile
import os
from datetime import date
from app.ingestion.csv_parsers.hdfc import HdfcCsvParser
from app.ingestion.csv_parsers.generic import GenericCsvParser
from app.ingestion.registry import get_parser
from app.utils.dedup import file_hash, row_hash
from app.utils.transfers import is_internal_transfer


def make_hdfc_csv(tmp_path: str) -> str:
    path = os.path.join(tmp_path, "hdfc.csv")
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Date", "Narration", "Chq./Ref.No.", "Value Dt", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"])
        w.writerow(["01/05/25", "ZOMATO ORDER", "", "", "350.00", "", "10000"])
        w.writerow(["02/05/25", "SALARY CREDIT", "", "", "", "50000.00", "60000"])
        w.writerow(["03/05/25", "UBER RIDE", "", "", "120.00", "", "59880"])
    return path


def make_generic_csv(tmp_path: str) -> str:
    path = os.path.join(tmp_path, "generic.csv")
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Date", "Description", "Amount"])
        w.writerow(["01/05/2025", "Coffee Shop", "150.00"])
        w.writerow(["02/05/2025", "Netflix", "649.00"])
    return path


def test_hdfc_parser_identifies_file():
    parser = HdfcCsvParser()
    headers = ["Date", "Narration", "Chq./Ref.No.", "Value Dt", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]
    assert parser.can_parse("any.csv", headers) is True


def test_hdfc_parser_rejects_unknown_headers():
    parser = HdfcCsvParser()
    assert parser.can_parse("any.csv", ["Date", "Amount", "Description"]) is False


def test_hdfc_parser_parses_transactions():
    with tempfile.TemporaryDirectory() as tmp:
        path = make_hdfc_csv(tmp)
        parser = HdfcCsvParser()
        txns = parser.parse(path)
        assert len(txns) == 3
        debits = [t for t in txns if t.transaction_type == "debit"]
        credits = [t for t in txns if t.transaction_type == "credit"]
        assert len(debits) == 2
        assert len(credits) == 1
        assert debits[0].amount == 350.0
        assert debits[0].description == "ZOMATO ORDER"
        assert debits[0].date == date(2025, 5, 1)


def test_registry_selects_hdfc_parser():
    with tempfile.TemporaryDirectory() as tmp:
        path = make_hdfc_csv(tmp)
        parser = get_parser(path)
        assert parser.SOURCE_NAME == "hdfc_csv"


def test_registry_falls_back_to_generic():
    with tempfile.TemporaryDirectory() as tmp:
        path = make_generic_csv(tmp)
        parser = get_parser(path)
        assert parser.SOURCE_NAME == "generic_csv"


def test_generic_parser_parses_amount_column():
    with tempfile.TemporaryDirectory() as tmp:
        path = make_generic_csv(tmp)
        parser = GenericCsvParser()
        txns = parser.parse(path)
        assert len(txns) == 2
        assert txns[0].amount == 150.0


def test_file_hash_is_deterministic():
    with tempfile.TemporaryDirectory() as tmp:
        path = make_hdfc_csv(tmp)
        h1 = file_hash(path)
        h2 = file_hash(path)
        assert h1 == h2
        assert len(h1) == 64


def test_row_hash_is_deterministic():
    h1 = row_hash("2025-05-01", 350.0, "ZOMATO ORDER")
    h2 = row_hash("2025-05-01", 350.0, "ZOMATO ORDER")
    assert h1 == h2
    assert len(h1) == 64


def test_row_hash_differs_for_different_data():
    h1 = row_hash("2025-05-01", 350.0, "ZOMATO ORDER")
    h2 = row_hash("2025-05-01", 350.0, "SWIGGY ORDER")
    assert h1 != h2


def test_row_hash_differs_across_accounts():
    # Same date/amount/description in two different accounts must NOT collide,
    # otherwise one account's transaction silently eats the other's.
    h_acct1 = row_hash("2025-05-01", 200.0, "SWIGGY ORDER", account_id=1)
    h_acct2 = row_hash("2025-05-01", 200.0, "SWIGGY ORDER", account_id=2)
    assert h_acct1 != h_acct2


def test_row_hash_same_account_still_dedups():
    h1 = row_hash("2025-05-01", 200.0, "SWIGGY ORDER", account_id=1)
    h2 = row_hash("2025-05-01", 200.0, "SWIGGY ORDER", account_id=1)
    assert h1 == h2


NAMES = ["YOURNAME"]


def test_detects_self_imps_transfer():
    desc = "IMPS-000000000000-YOURNAME-UTIB-XXXXXXXXXXX0000-IM"
    assert is_internal_transfer(desc, NAMES) is True


def test_does_not_flag_investment_return_to_self():
    # name appears only as a truncated beneficiary, sender is EXAMPLE CORP — real income
    desc = "NEFT CR-XXXX0000000-EXAMPLE CORP NOV 2025-YOURNAM"
    assert is_internal_transfer(desc, NAMES) is False


def test_does_not_flag_salary_or_merchants():
    assert is_internal_transfer("SALARY CREDIT", NAMES) is False
    assert is_internal_transfer("UPI-SWIGGY-SWIGGYSTORES@ICICI", NAMES) is False


def test_no_names_configured_flags_nothing():
    assert is_internal_transfer("IMPS-123-YOURNAME-UTIB", []) is False


def test_detects_self_neft_to_own_other_bank():
    # holder is the counterparty right after the IFSC — money moving to their own account
    desc = "NEFT DR-XXXX0000000-YOURNAME-NETBANK, MUM-XXXXX00000000000000-XXXXXX"
    assert is_internal_transfer(desc, NAMES) is True


def test_detects_self_transfer_labelled_by_the_bank():
    # Yes Bank writes outbound transfers back-to-front vs HDFC: its own ref, then a
    # beneficiary *nickname*, then the destination IFSC — so the counterparty slot
    # holds "SHUBHAMHDFC", not the holder's name. The literal "self" field carries it.
    desc = "NET-NEFT-YESOB62010073043-YOURNICKNAME-HDFC0000011-self-HDFC BANK"
    assert is_internal_transfer(desc, NAMES) is True


def test_self_needs_a_transfer_context():
    # a merchant that merely has "self" in its name is not a transfer
    assert is_internal_transfer("UPI-SELF CARE SALON-SELFCARE@YBL", NAMES) is False


def test_does_not_flag_income_naming_holder_as_beneficiary():
    # holder's FULL name is present, but as beneficiary — the counterparty is the payer.
    # A name-anywhere match would wrongly swallow salary and fund redemptions as transfers.
    salary = "NEFT CR-XXXX0INBBIR-EXAMPLE GLOBAL SERVICE CENTRE-YOURNAME-001ONCF26175B0CS"
    redemption = "RTGS CR-XXXX0036001-EXAMPLE MUTUAL FUND-YOURNAME-SCBLR12026071500801449"
    assert is_internal_transfer(salary, NAMES) is False
    assert is_internal_transfer(redemption, NAMES) is False


from app.utils.investments import is_investment


def test_forex_remittance_is_investment():
    # outward USD remittance funding an overseas broking account
    assert is_investment("RFX 160726BTT00815 USD410.97@97.0725", []) is True


def test_forex_lookalikes_are_not_investment():
    assert is_investment("RFX REVERSAL CHARGES", []) is False
    assert is_investment("UPI-SWIGGY-SWIGGYSTORES@ICICI", []) is False


from app.utils.merchant import normalize_merchant


def test_merchant_strips_reference_numbers():
    # same payee, different per-txn reference -> same merchant key
    a = normalize_merchant("ACH D- INDIAN CLEARING CORP-P7173384X179")
    b = normalize_merchant("ACH D- INDIAN CLEARING CORP-P7173384X185")
    assert a == b == "INDIAN CLEARING CORP"


def test_merchant_extracts_upi_payee():
    d = "UPI-CRED CLUB-CRED.CLUB@AXISB-UTIB0000114-645902607640-PAYMENT ON CRED"
    assert normalize_merchant(d) == "CRED CLUB"


def test_merchant_skips_ifsc_and_takes_name():
    d = "NEFT DR-PUNB0296800-SUBHASH KUMAR SINGH-NETBANK, MUM-HDFCH00911191177-APR26"
    assert normalize_merchant(d) == "SUBHASH KUMAR SINGH"


def test_merchant_drops_trailing_note_noise():
    # payee field present; trailing "PAID VIA CRED" must not win
    d = "UPI-HARI SINGH-PAYTM.S1TRCRY@PTY-YESB0MCHUPI-648015132598-PAID VIA CRED"
    assert normalize_merchant(d) == "HARI SINGH"


def test_card_parsers_read_statement_generation_date():
    """Each issuer prints the statement date its own way; bank parsers have none."""
    from app.ingestion.pdf_parsers.hdfc_card import HdfcCardParser
    from app.ingestion.pdf_parsers.sbi_card import SbiCardParser
    from app.ingestion.pdf_parsers.axis_card import AxisCardParser
    from app.ingestion.pdf_parsers.amex_card import AmexCardParser
    from app.ingestion.pdf_parsers.statement import PdfStatementParser
    assert HdfcCardParser().statement_date_from_text(
        "KE BALAJI Statement Date 16 Aug, 2026\nBilling Period 17 Jul, 2026 - 16 Aug, 2026") == date(2026, 8, 16)
    # SBI: the period's end, not the last transaction (29 Jul on this statement)
    assert SbiCardParser().statement_date_from_text(
        "for Statement Period: 04 Jul 26 to 03 Aug 26\n29 Jul 26 SWIGGY 300.00 D") == date(2026, 8, 3)
    # Axis: the generation date is the last value on the line under the header, after the due date
    assert AxisCardParser().statement_date_from_text(
        "Total Payment Due Minimum Payment Due Statement Period Payment Due Date Statement Generation Date\n"
        "529.82 Dr 100.00 Dr 14/07/2026 - 12/08/2026 01/09/2026 12/08/2026") == date(2026, 8, 12)
    assert AmexCardParser().statement_date_from_text(
        "Statement Period From May 3 to June 2, 2026") == date(2026, 6, 2)
    assert HdfcCardParser().statement_date_from_text("no date here") is None
    assert PdfStatementParser().statement_date_from_text("Statement Date 16 Aug, 2026") is None


def test_hdfc_card_direction_comes_from_the_plus_marker():
    """Only a bare '+' before 'C' marks a credit — a cashback *reversal* has none and is
    a charge; a wrapped fee line takes its narration from the line above."""
    from app.ingestion.pdf_parsers.hdfc_card import HdfcCardParser
    rows = HdfcCardParser().parse_text("\n".join([
        "17/04/2026| 00:00 10% Swiggy Cashback + C 1,251.50 l",
        "17/04/2026| 00:00 1% Swiggy Cashback_Reversal C 500.00 l",
        "22/04/2026| 00:00 ADJ_10% Swiggy CashBack C 1,251.50 l",
        "24/05/2026| 16:53 EMI MAKE MY TRIP INDIA PVTLTGURGAON + 500 C 18,878.00 l",
        "29/03/2026| 12:00 + C 6,539.00 l",
        "IGST-VPS2724916794898-RATE 18.0 -08 (Ref#",
        "05/09/2026 | 00:00 C 8.03 l",
    ]))
    got = [(r.description, r.transaction_type, r.amount) for r in rows]
    assert got == [
        ("10% Swiggy Cashback", "credit", 1251.50),
        ("1% Swiggy Cashback_Reversal", "debit", 500.00),
        ("ADJ_10% Swiggy CashBack", "debit", 1251.50),
        ("MAKE MY TRIP INDIA PVTLTGURGAON", "debit", 18878.00),   # '+ 500' is reward points
        ("PAYMENT RECEIVED (blank in statement)", "credit", 6539.00),
        ("IGST-VPS2724916794898-RATE 18.0 -08", "debit", 8.03),
    ]


def test_sbi_card_books_undated_fee_lines_on_the_statement_date():
    from app.ingestion.pdf_parsers.sbi_card import SbiCardParser
    rows = SbiCardParser().parse_text("\n".join([
        "for Statement Period: 04 Sep 26 to 03 Oct 26",
        "18 Sep 26 PAYMENT RECEIVED 000DP216261ZW7K0XISEOJ7 11,114.00 C",
        "FORGN CURR MARKUP DB (EXCL TAX 6.41) 35.61 D",
        "IGST DB @ 18.00% 6.41 D",
        "IGST CR @ 18.00% 179.82 C",
        "16 Sep 26 DeepSeek HONG KONG HK 10.60 USD 1,017.39 D",
    ]))
    got = [(r.date, r.description, r.transaction_type, r.amount) for r in rows]
    assert got == [
        (date(2026, 9, 18), "PAYMENT RECEIVED 000DP216261ZW7K0XISEOJ7", "credit", 11114.00),
        (date(2026, 10, 3), "FORGN CURR MARKUP DB (EXCL TAX 6.41)", "debit", 35.61),
        (date(2026, 10, 3), "IGST DB @ 18.00%", "debit", 6.41),
        (date(2026, 10, 3), "IGST CR @ 18.00%", "credit", 179.82),
        (date(2026, 9, 16), "DeepSeek HONG KONG HK 10.60 USD", "debit", 1017.39),
    ]


def test_pdf_statement_negative_withdrawal_is_a_reversal():
    """'-2.00' under withdrawals hands money back (a voided card pre-auth)."""
    from app.ingestion.pdf_parsers.statement import PdfStatementParser
    resolve = PdfStatementParser()._resolve_amount
    assert resolve(["", "2.00", ""], 1, 2, None) == (2.0, "debit")
    assert resolve(["", "-2.00", ""], 1, 2, None) == (2.0, "credit")
    assert resolve(["", "", "1,500.00"], 1, 2, None) == (1500.0, "credit")


def test_amex_upi_bill_payment_is_a_card_payment():
    from app.utils.card_payments import is_card_payment
    assert is_card_payment("UPI/660723750890/From:8447397369@yescred/ To:aebc379861163002007@sc/Paid via CRED")
    assert is_card_payment("UPI-AMERICAN EXPRESS-AEBC379861163002007@SC-SCBL0036051-650016573552-PAID VIA CRED")
    # a hex VPA id that happens to contain "aebc" is an ordinary payment
    assert not is_card_payment("UPI/110740446752/ From:f42aebc08b7304792bff34bcadc0d6ba6@ybl/ To:shop@okaxis")


def test_refund_classification():
    """Card credits split three ways: bill payments and cashback settle the card; any
    other card credit is a refund. On a bank only an explicitly-labelled refund counts."""
    from app.utils.refunds import is_refund
    card = lambda d: is_refund(d, "credit", is_card_source=True)
    bank = lambda d: is_refund(d, "credit", is_card_source=False)
    # bill payments, as each issuer prints them
    for d in ["PAYMENT RECEIVED 000DP2161688STIITP1BWM4", "PAYMENT RECEIVED. THANK YOU",
              "BBPS PAYMENT RECEIVED - DP216231SU5T2962YSYZ", "PAYMENT RECEIVED (blank in statement)",
              "BPPY CC PAYMENT DP216065J4RTX2IGDI1 (Ref# ST260660083000010251360)"]:
        assert not card(d), d
    assert not card("10% Swiggy CashBack") and not card("CARD CASHBACK CREDIT")
    # merchant refunds and fee reversals
    for d in ["TUI MALAYSIAKUALA LUMPUR", "RAZ*Jockey Bengaluru KA IN", "SBR ANNUAL FEE REVERSA(EXCL TAX 179.82)",
              "IGST CR @ 18.00%", "1% on all DCC Transaction REV (Ref# ST260870084000011026720)"]:
        assert card(d), d
    assert bank("REV:UPI/662328744075/ From:XXXXXX7369@yescred/To:planirudh@ybl")
    assert bank("UPI-IRCTC CF-IRCTC.CF@HDFCBANK-HDFC0000001-101925172681-UPI REFUND")
    assert bank("UPI CR ADJ :665023610376:U2:11-10-2026")             # Yes Bank reversal
    assert not bank("ACH C- OIL AND NATURAL GAS-2049597")            # a dividend is income
    assert not bank("NEFT CR-ITD INCOME TAX REFUND-SHUBHAM AGARWAL")  # a tax refund isn't spend coming back
    assert not is_refund("TUI MALAYSIAKUALA LUMPUR", "debit", is_card_source=True)


def test_card_bill_paid_through_indmoney_is_not_an_investment():
    from app.utils.investments import is_investment
    from app.utils.card_payments import is_card_payment
    bill = "UPI/619670412661/From:shubhamag91@oksbi/ To:indmoneycc.bdpg@hdfcbank/Pay"
    assert is_card_payment(bill) and not is_investment(bill)
    assert is_investment("141252344/INDMONEYPRIVATELIMIT")   # INDmoney itself still is


def test_billing_month_follows_the_narration():
    from app.utils.periods import billing_month
    rent = "NEFT DR-PUNB0296800-SUBHASH KUMAR SINGH-NETBANK, MUM-HDFCH01224572820-"
    assert billing_month(rent + "SEP 26 RENT", date(2026, 8, 31)) == date(2026, 9, 1)   # paid early
    assert billing_month(rent + "FEB RENT", date(2026, 1, 31)) == date(2026, 2, 1)      # no year
    assert billing_month(rent + "MAR26 RENT", date(2026, 3, 12)) == date(2026, 3, 1)
    assert billing_month(rent + "JUNE26 RENT", date(2026, 6, 1)) == date(2026, 6, 1)
    assert billing_month(rent + "JAN RENT", date(2025, 12, 30)) == date(2026, 1, 1)     # across a year end
    # a month name far from the payment date, or inside a word, isn't a billing period
    assert billing_month("UPI-MAYANK KUMAR-OCT FEST", date(2026, 5, 10)) == date(2026, 5, 1)
    assert billing_month("NETFLIX.COM", date(2026, 5, 10)) == date(2026, 5, 1)


def _net_worth_workbook(path, tabs):
    """A sheet shaped like the user's: one tab per snapshot, grand total in the column-A
    "Total" row's column D, plus an investments-only "Total" off to the right."""
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, total in tabs:
        ws = wb.create_sheet(title)
        ws.append([None, None, "Initial Amount", "Current Amount", None, None, "Total", 1, 999])
        ws.append(["HDFC", "Account", 50, 50])
        ws.append(["Total", None, total - 5, total])
    wb.create_sheet("Credits to the account").append(["Jullie"])
    wb.save(path)
    return path


def test_net_worth_sheet_dates_tabs_and_reads_the_grand_total(tmp_path):
    from app.ingestion.net_worth_sheet import read_net_worth_workbook
    path = _net_worth_workbook(tmp_path / "Investment.xlsx", [
        ("4th Dec", 100.0), ("12th Jan", 110.0), ("11 Apr19", 120.0), ("7th May", 130.0),
        ("12Feb 2021", 140.0), ("5Oct22", 150.0), ("31July23", 160.0), ("6th Sept", 170.0),
    ])
    result = read_net_worth_workbook(str(path))
    # years missing from a tab name come from the tab order, before and after "11 Apr19"
    assert [(s.date, s.total, s.sheet_tab) for s in result.snapshots] == [
        (date(2018, 12, 4), 100.0, "4th Dec"), (date(2019, 1, 12), 110.0, "12th Jan"),
        (date(2019, 4, 11), 120.0, "11 Apr19"), (date(2019, 5, 7), 130.0, "7th May"),
        (date(2021, 2, 12), 140.0, "12Feb 2021"), (date(2022, 10, 5), 150.0, "5Oct22"),
        (date(2023, 7, 31), 160.0, "31July23"), (date(2023, 9, 6), 170.0, "6th Sept"),
    ]
    assert result.skipped == ["Credits to the account"]


def test_net_worth_sheet_with_no_years_ends_in_the_past_year(tmp_path):
    from app.ingestion.net_worth_sheet import read_net_worth_workbook
    path = _net_worth_workbook(tmp_path / "nw.xlsx", [("19th May", 1.0), ("4th Dec", 2.0), ("9 Oct", 3.0)])
    result = read_net_worth_workbook(str(path), today=date(2026, 10, 10))
    assert [s.date for s in result.snapshots] == [date(2025, 5, 19), date(2025, 12, 4), date(2026, 10, 9)]
