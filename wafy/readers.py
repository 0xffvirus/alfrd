"""Readers for the pack's raw files.

A reader is picked by the file's header row, never by its name or folder,
so a new file dropped into the inbox is read without a code change.
Every record keeps the file and row it came from.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as ET

PREFIX = {"larkhall": "lar", "hughes": "hug", "carter": "car",
          "marram-moth": "mam", "jordan-lee": "jor"}

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def money(text: str) -> Decimal:
    text = (text or "").replace("£", "").replace(",", "").strip()
    return Decimal(text) if text else Decimal("0")


def _text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _rows(path: Path):
    """Yield (row number, dict). The header is row 1, as in the pack's ID scheme."""
    reader = csv.DictReader(io.StringIO(_text(path), newline=""))
    for n, row in enumerate(reader, start=2):
        yield n, row


def _key(path: Path) -> str:
    m = re.search(r"(\d{4})-(\d{2})", path.name)
    return f"{m.group(1)}{m.group(2)}" if m else re.sub(r"\W+", "", path.stem)[-12:]


def _src(path: Path, root: Path, row: int) -> dict:
    try:
        rel = path.resolve().relative_to(root.resolve())
    except ValueError:
        rel = path
    return {"file": str(rel), "row": row}


def read_bank(path: Path, root: Path, prefix: str) -> list[dict]:
    out = []
    for n, r in _rows(path):
        debit, credit = money(r["Debit Amount"]), money(r["Credit Amount"])
        out.append({
            "id": f"{prefix}-bank-{_key(path)}-{n:04d}",
            "date": datetime.strptime(r["Transaction Date"], "%d/%m/%Y").date(),
            "type": r["Transaction Type"],
            "description": r["Transaction Description"].strip(),
            "amount": credit - debit,
            "balance": money(r["Balance"]),
            "source": _src(path, root, n),
        })
    return out


def read_open_banking(path: Path, root: Path, prefix: str) -> list[dict]:
    """One record per transaction in a UK Open Banking export (JSON). Row = position in the file."""
    out = []
    for n, t in enumerate(json.loads(_text(path))["Data"]["Transaction"], start=1):
        amount = money(t["Amount"]["Amount"])
        when = datetime.fromisoformat(t["BookingDateTime"]).date()
        out.append({
            "id": f"{prefix}-bank-{_key(path)}-{n:04d}",
            "bank_id": t.get("TransactionId", ""),
            "date": when,
            "type": (t.get("ProprietaryBankTransactionCode") or {}).get("Code", ""),
            "description": t.get("TransactionInformation", "").strip(),
            "amount": amount if t["CreditDebitIndicator"] == "Credit" else -amount,
            "balance": money(((t.get("Balance") or {}).get("Amount") or {}).get("Amount", "")),
            "currency": t["Amount"].get("Currency", "GBP"),
            "booked": t.get("Status") == "Booked",
            "mcc": (t.get("MerchantDetails") or {}).get("MerchantCategoryCode"),
            "source": _src(path, root, n),
        })
    return out


def account_holder(path: Path) -> str:
    """The name on the account, from an Open Banking accounts export. Empty if not readable."""
    try:
        return json.loads(_text(path))["Data"]["Account"][0]["Account"][0]["Name"]
    except (OSError, ValueError, KeyError, IndexError):
        return ""


def read_stripe_payouts(path: Path, root: Path, prefix: str) -> list[dict]:
    out = []
    for n, r in _rows(path):
        out.append({
            "id": r["balance_transaction_id"],
            "payout_id": r["automatic_payout_id"],
            "payout_date": date.fromisoformat(r["automatic_payout_effective_at"][:10]),
            "created_utc": datetime.fromisoformat(r["created"]),
            "description": r["description"],
            "category": r["reporting_category"],
            "gross": money(r["gross"]), "fee": money(r["fee"]), "net": money(r["net"]),
            "currency": r["currency"],
            "source": _src(path, root, n),
        })
    return out


def read_stripe_activity(path: Path, root: Path, prefix: str) -> list[dict]:
    out = []
    for n, r in _rows(path):
        out.append({
            "id": r["balance_transaction_id"],
            "created_utc": datetime.fromisoformat(r["created"]),
            "description": r["description"],
            "category": r["reporting_category"],
            "gross": money(r["gross"]), "fee": money(r["fee"]), "net": money(r["net"]),
            "currency": r["currency"],
            "source": _src(path, root, n),
        })
    return out


def read_till(path: Path, root: Path, prefix: str) -> list[dict]:
    out = []
    for n, r in _rows(path):
        out.append({
            "id": f"{r['Transaction ID']}/{r['SKU']}",
            "date": datetime.strptime(r["Date"], "%d/%m/%Y").date(),
            "time": r["Time"],
            "category": r["Category"],
            "item": r["Item"],
            "qty": r["Qty"],
            "event": r["Event Type"],
            "net_sales": money(r["Net Sales"]),
            "card": r.get("Card Brand", ""),
            "source": _src(path, root, n),
        })
    return out


# ---------- .xlsx workbooks, read with zipfile + XML only ----------

def xlsx_rows(path: Path, member: str = "xl/worksheets/sheet1.xml") -> list:
    """Rows of one worksheet as (row number, {column letter: text})."""
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
        sheet = ET.fromstring(z.read(member))
    rows = []
    for row in sheet.iter(f"{{{NS['m']}}}row"):
        cells = {}
        for c in row.findall("m:c", NS):
            m = re.match(r"[A-Z]+", c.get("r") or "")
            if not m:
                continue
            v = c.find("m:v", NS)
            if c.get("t") == "s" and v is not None:
                text = shared[int(v.text)]
            elif c.get("t") == "inlineStr":
                text = "".join(t.text or "" for t in c.iter(f"{{{NS['m']}}}t"))
            else:
                text = v.text if v is not None else ""
            cells[m.group(0)] = text
        rows.append((int(row.get("r")), cells))
    return rows


def xlsx_sheets(path: Path) -> list[tuple[str, str]]:
    """(sheet name, zip member) for every worksheet, in workbook order."""
    with zipfile.ZipFile(path) as z:
        book = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    targets = {r.get("Id"): r.get("Target", "") for r in rels}
    out = []
    for s in book.iter(f"{{{NS['m']}}}sheet"):
        member = targets.get(s.get(f"{{{NS_REL}}}id"), "").lstrip("/")
        out.append((s.get("name") or member, member if member.startswith("xl/") else f"xl/{member}"))
    return out


def _sheet_date(text: str) -> date | None:
    """A date in a spreadsheet cell: ISO, UK dd/mm/yyyy, or a serial number."""
    text = (text or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    try:
        return date.fromordinal(date(1899, 12, 30).toordinal() + int(float(text)))
    except (ValueError, OverflowError):
        return None


def read_invoice_register(path: Path, root: Path, prefix: str) -> list[dict]:
    """One record per invoice row in a client's invoice register workbook.

    Any sheet whose header row carries the invoice columns is read; other
    sheets (totals, summaries) are skipped by content, not by name. Amounts
    are Decimal. Totals rows without an invoice number, client and date are
    not invoices and are skipped.
    """
    out = []
    for sheet, member in xlsx_sheets(path):
        try:
            rows = xlsx_rows(path, member)
        except (KeyError, ET.ParseError):
            continue
        cols = None
        for n, cells in rows:
            if cols is None:
                if {"Invoice Number", "Client", "Date", "Currency", "Amount"} <= set(cells.values()):
                    cols = {v: k for k, v in cells.items()}
                continue
            get = lambda name: cells.get(cols.get(name, ""), "").strip()
            number = get("Invoice Number")
            if not number or not get("Client") or not get("Date"):
                continue
            paid = _sheet_date(get("Date Paid"))
            out.append({
                "id": number, "number": number, "client": get("Client"),
                "date": _sheet_date(get("Date")), "currency": get("Currency"),
                "amount": money(get("Amount")), "due": paid, "paid": paid,
                "notes": get("Notes"),
                "source": {"file": _src(path, root, n)["file"], "sheet": sheet, "row": n},
            })
    return out


# Header columns that identify each layout. Order matters: the payout report
# has every column of the activity report plus the payout columns.
LAYOUTS = [
    ("bank", {"Transaction Date", "Transaction Type", "Debit Amount", "Credit Amount", "Balance"}, read_bank),
    ("stripe_payouts", {"automatic_payout_id", "balance_transaction_id", "gross", "fee", "net"}, read_stripe_payouts),
    ("stripe_activity", {"balance_transaction_id", "reporting_category", "gross", "fee", "net"}, read_stripe_activity),
    ("till", {"Transaction ID", "Net Sales", "Category", "Event Type"}, read_till),
    ("invoice_register", {"Invoice Number", "Client", "Date", "Currency", "Amount"}, read_invoice_register),
]


def sniff(path: Path) -> str | None:
    """Return the layout name for a file, or None if no reader knows it."""
    suffix = path.suffix.lower()
    try:
        if suffix == ".csv":
            cols = {c.strip() for c in next(csv.reader(io.StringIO(_text(path))), [])}
        elif suffix == ".xlsx":
            cols = set()
            for _, member in xlsx_sheets(path):
                first = next(iter(xlsx_rows(path, member)), None)
                if first:
                    cols |= set(first[1].values())
        else:
            return None
    except Exception:
        return None
    for name, need, _ in LAYOUTS:
        if need <= cols:
            return name
    return None


def load(paths: list[Path], root: Path, client: str) -> tuple[dict, list[dict]]:
    """Read every file once. Returns records by layout, and the files nobody could read."""
    prefix = PREFIX.get(client, client[:3])
    data = {name: [] for name, _, _ in LAYOUTS}
    seen: dict[str, set] = {name: set() for name in data}
    unread = []
    for path in sorted(paths):
        kind = sniff(path)
        if kind is None:
            suffix = path.suffix.lower()
            if suffix == ".csv":
                unread.append({"file": str(path), "reason": "Unknown layout: no reader matches its header row."})
            elif suffix not in (".pdf", ".jpg", ".jpeg", ".png"):
                unread.append({"file": str(path), "reason": "Unknown file type: no reader matches it."})
            continue
        reader = next(fn for name, _, fn in LAYOUTS if name == kind)
        try:
            recs = reader(path, root, prefix)
        except Exception as err:
            unread.append({"file": str(path), "reason": f"The {kind} reader could not read it: {err}"})
            continue
        for rec in recs:
            # The same record arriving twice (a file imported again, or a
            # refreshed export) is counted once.
            dedupe = rec["id"] if kind != "bank" else (rec["date"], rec["description"], rec["amount"], rec["balance"])
            if dedupe in seen[kind]:
                continue
            seen[kind].add(dedupe)
            data[kind].append(rec)
    return data, unread
