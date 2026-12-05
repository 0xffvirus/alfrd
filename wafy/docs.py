"""Read documents that are not tables: PDF statements, PDF receipts and receipt photos.

PDF text comes from `pdftotext`; photos are read with `tesseract`. Both are
plain local tools: no model reads a figure. OCR results are cached by file hash.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from datetime import date, datetime
from decimal import Decimal
from email import message_from_bytes, policy
from pathlib import Path

CACHE = Path("out/.cache")
_missing: set[str] = set()
ATTACH = Path("out/attachments")
AMOUNT = re.compile(r"-?([£$])\s?([\d,]+\.\d{2})")
DATE = re.compile(r"\b(\d{2}/\d{2}/\d{4})\b")
ATTACH_TYPES = ((b"%PDF", ".pdf"), (b"\xff\xd8\xff", ".jpg"), (b"\x89PNG\r\n\x1a\n", ".png"))


def text_of(path: Path) -> str:
    key = hashlib.sha1(path.read_bytes()).hexdigest()
    hit = CACHE / f"{key}.txt"
    if hit.exists():
        return hit.read_text(encoding="utf-8")
    if path.suffix.lower() == ".pdf":
        cmd = ["pdftotext", "-layout", str(path), "-"]
    else:
        cmd = ["tesseract", str(path), "-", "--psm", "6"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout
    except subprocess.TimeoutExpired:
        out = ""
    except OSError:  # the tool is not installed: say so once, and do not cache a blank as if the file were read
        if cmd[0] not in _missing:
            _missing.add(cmd[0])
            print(f"wafy: `{cmd[0]}` is not installed, so {path.suffix} files are NOT being read. "
                  "Install poppler (pdftotext) and tesseract, then run again.", file=sys.stderr)
        return ""
    CACHE.mkdir(parents=True, exist_ok=True)
    hit.write_text(out, encoding="utf-8")
    return out


def _date(s: str) -> date | None:
    try:
        return datetime.strptime(s, "%d/%m/%Y").date()
    except ValueError:
        return None


def rel(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path)


def _fields(text: str) -> dict:
    """Merchant, date, total and currency of a document's text. Fields it cannot read stay None."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    merchant = re.split(r"\s{3,}", lines[0])[0] if lines else None  # drop a right-hand title such as "RECEIPT"
    d = next((_date(m.group(1)) for l in lines for m in [DATE.search(l)] if m and _date(m.group(1))), None)
    total, currency = None, "GBP"
    for l in lines:
        if re.match(r"(?i)^(total|paid)\b", l):
            m = AMOUNT.search(l)
            if m:
                total = Decimal(m.group(2).replace(",", ""))
                currency = "USD" if m.group(1) == "$" else "GBP"
    return {"merchant": merchant, "date": d, "total": total, "currency": currency}


def read_receipt(path: Path, root: Path) -> dict:
    """Merchant, date and total of one receipt. Fields it cannot read stay None."""
    text = text_of(path)
    return {"file": rel(path, root), **_fields(text), "sha1": hashlib.sha1(path.read_bytes()).hexdigest(),
            "kind": "photo" if path.suffix.lower() in (".jpg", ".jpeg", ".png") else "pdf", "text": text}


def read_eml_documents(path: Path, root: Path, out_dir: Path = ATTACH) -> tuple[list[dict], list[dict]]:
    """Documents attached to an .eml email, picked by the attachment's content, not its name.

    Each record is shaped like read_receipt's, with `file` pointing at the email and
    `attachment` holding the attachment's own name. Mail from an assistant is tagged
    client_assistant, so nothing it sends counts as verified. Attachments that are not
    a PDF or a photo are skipped with a warning, never a crash.
    """
    try:
        msg = message_from_bytes(path.read_bytes(), policy=policy.default)
    except Exception:
        return [], [{"file": rel(path, root), "attachment": None, "reason": "not a readable email"}]
    sender = "client_assistant" if "assistant" in str(msg["from"] or "").lower() else "client"
    out, skipped = [], []
    for part in msg.iter_attachments():
        name = part.get_filename() or "attachment"
        try:
            payload = part.get_payload(decode=True) or b""
        except Exception:
            payload = b""
        kind = next((ext for magic, ext in ATTACH_TYPES if payload.startswith(magic)), None)
        if kind is None:
            skipped.append({"file": rel(path, root), "attachment": name, "reason": "not a PDF or photo"})
            continue
        safe = re.sub(r"[^\w.-]+", "_", name)
        dest = out_dir / f"{hashlib.sha1(payload).hexdigest()[:16]}_{safe}"
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(payload)
            text = text_of(dest)
        except OSError:
            skipped.append({"file": rel(path, root), "attachment": name, "reason": "could not be read"})
            continue
        if not text.strip():
            skipped.append({"file": rel(path, root), "attachment": name, "reason": "no readable text"})
        out.append({"file": rel(path, root), "attachment": name, **_fields(text), "sha1": hashlib.sha1(payload).hexdigest(),
                    "kind": "photo" if kind in (".jpg", ".png") else "pdf", "text": text, "sender": sender})
    return out, skipped


def read_card_statement(path: Path, root: Path) -> list[dict]:
    """Purchases on a card statement PDF, each with its page and line."""
    out = []
    for page_no, page in enumerate(text_of(path).split("\f"), start=1):
        for line_no, line in enumerate(page.splitlines(), start=1):
            m = re.match(r"^\s*(\d{2}/\d{2}/\d{4})\s+(.+?)\s+(-?)£([\d,]+\.\d{2})\s*$", line)
            if not m or m.group(3) == "-" or not _date(m.group(1)):
                continue
            out.append({
                "id": f"card-{path.stem[-10:].replace('-', '')}-p{page_no}l{line_no}",
                "date": _date(m.group(1)), "description": m.group(2).strip(),
                "amount": Decimal(m.group(4).replace(",", "")), "account": "Business credit card ending 5678",
                "source": {"file": rel(path, root), "page": page_no, "line": line_no},
            })
    return out


def read_usd_statement(path: Path, root: Path) -> list[dict]:
    """Lines of a USD account statement PDF, each with its page and line.

    Money out or in is decided by the running balance, not by column position.
    `amount` is signed like a bank record: money in is positive.
    """
    out, balance = [], None
    for page_no, page in enumerate(text_of(path).split("\f"), start=1):
        for line_no, line in enumerate(page.splitlines(), start=1):
            m = re.match(r"^\s*(\d{2}/\d{2}/\d{4})\s+(.+?)\s+((?:\$[\d,]+\.\d{2}\s+)?)\$([\d,]+\.\d{2})\s*$", line)
            if not m or not _date(m.group(1)):
                continue
            new = Decimal(m.group(4).replace(",", ""))
            if not m.group(3).strip() or balance is None:  # opening balance: no movement
                balance = new
                continue
            moved = Decimal(m.group(3).strip().lstrip("$").replace(",", ""))
            signed = moved if new - balance == moved else -moved
            balance = new
            ref = re.search(r"\(([A-Z0-9-]+)", m.group(2))
            out.append({
                "id": f"usd-{_date(m.group(1)):%Y%m}-p{page_no}l{line_no}",
                "date": _date(m.group(1)), "description": m.group(2).strip(), "ref": ref.group(1) if ref else None,
                "amount": signed, "balance": new, "currency": "USD", "account": "USD account",
                "source": {"file": rel(path, root), "page": page_no, "line": line_no},
            })
    return out


def words(s: str) -> set[str]:
    stop = {"ltd", "co", "the", "card", "uk", "online", "london", "and"}
    return {w for w in re.findall(r"[a-z]+", (s or "").lower()) if len(w) > 2 and w not in stop}
