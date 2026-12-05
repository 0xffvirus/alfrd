"""Chase: what is still missing from a client, the evidence behind each question,
the message that asks for it, and what each reply clears.

Rules this file keeps:
- An item is cleared only by a document whose total equals the statement line
  to the penny. That comparison is done here, in code.
- Words from a client never clear an item. They are attached to it and handed
  to the reviewer.
- Nothing is sent from here. `draft()` only writes the text.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from decimal import Decimal
from email import message_from_bytes, policy
from pathlib import Path

from . import docs, readers

try:  # speech-to-text is optional: without it the pack's own transcript is used
    from . import voice
except ImportError:
    voice = None

MONEY = re.compile(r"(?:£|GBP\s?)\s?([\d,]+(?:\.\d{2})?)")
WHATSAPP = re.compile(r"^‎?\[(\d{2}/\d{2}/\d{4}), (\d{2}:\d{2}:\d{2})\] ([^:]+): (.*)$")
ATTACHED = re.compile(r"<attached: ([^>]+)>")
NOT_AN_ANSWER = re.compile(
    r"no idea|not sure|don'?t know|can'?t (find|remember)|(will|i'?ll) (dig|look|check|find|send)|"
    r"get back to you|in hand|should arrive", re.I)
# An assurance is not an answer and proves nothing: the item stays open and is chased again.
ASSURANCE = re.compile(r"in hand|all sorted|taken care of|under control", re.I)
AUDIO = (".opus", ".ogg", ".mp3", ".m4a", ".wav")
OWN_MONEY = re.compile(r"\b(my|his|her) own\b|own (savings|money)|not a client", re.I)
# Merchant category codes that look personal, and ones that look like business kit.
PERSONAL_MCC = {"5411": "groceries", "5462": "bakery", "5812": "eating out", "5813": "bar", "5814": "takeaway",
                "5912": "pharmacy", "5921": "off licence", "7211": "laundry", "7216": "dry cleaning",
                "7230": "barber", "7832": "cinema", "7997": "gym", "4899": "streaming"}
BUSINESS_MCC = {"5045", "5734", "7372"}
REPEATED, MATERIAL = 3, Decimal("100")  # R3: at least 3 payments and £100 in the period
# Services a letter of engagement can exclude, and the words a request for one uses.
SERVICES = [(r"limited company|incorporat", "limited company set-up"), (r"\bcontracts?\b", "contract review"),
            (r"VAT regist|register(ed|ing)? for VAT", "VAT registration"), (r"payroll", "payroll")]
ASKING = re.compile(r"would (also )?like|please|can you|could you|set up|review|need|want", re.I)
UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}


def gbp(x: Decimal | None) -> str:
    return f"£{x:,.2f}" if x is not None else "amount not stated"


def cash(x: Decimal | None, currency: str | None = "GBP") -> str:
    return f"${x:,.2f}" if x is not None and currency == "USD" else gbp(x)


# ---------- the firm's query list ----------

def read_xlsx(path: Path) -> list[list[str]]:
    """First sheet of a workbook as rows of text. Standard library only."""
    return readers.xlsx_rows(path)


def query_list(root: Path) -> list[dict]:
    out = []
    for path in sorted((root / "firm" / "query-lists").glob("*.xlsx")):
        rows = read_xlsx(path)
        header = next(((n, c) for n, c in rows if "Question" in c.values()), None)
        if not header:
            continue
        cols = {v: k for k, v in header[1].items()}
        for n, c in rows:
            if n <= header[0] or not c.get(cols["Question"]):
                continue
            get = lambda name: c.get(cols.get(name, ""), "")
            sent = get("Date Sent")
            try:
                sent_on = datetime.strptime(sent, "%d/%m/%Y").date()
            except ValueError:
                try:  # a spreadsheet date serial
                    sent_on = date.fromordinal(date(1899, 12, 30).toordinal() + int(float(sent)))
                except ValueError:
                    sent_on = None
            out.append({"client": get("Client"), "sent_on": sent_on, "sent_by": get("Sent By"),
                        "channel": get("Channel"), "number": get("Item #"), "question": get("Question"),
                        "list_status": next((v for k, v in c.items() if header[1].get(k, "").startswith("Status")), ""),
                        "source": {"file": docs.rel(path, root), "row": n}})
    return out


def folder_for(root: Path, client: str) -> str | None:
    want = docs.words(client) | {w.lower() for w in re.findall(r"[A-Za-z]+", client)}
    best = None
    for d in sorted((root / "clients").iterdir()):
        score = len(set(d.name.split("-")) & want)
        if d.is_dir() and score and (best is None or score > best[0]):
            best = (score, d.name)
    return best[1] if best else None


# ---------- statement lines and the documents that support them ----------

def spend_lines(root: Path, folder: str) -> list[dict]:
    base = root / "clients" / folder
    lines = []
    for p in sorted((base / "card").glob("*.pdf")) if (base / "card").exists() else []:
        lines += docs.read_card_statement(p, root)
    for p in sorted((base / "bank").glob("*.csv")) if (base / "bank").exists() else []:
        if readers.sniff(p) != "bank":
            continue
        for b in readers.read_bank(p, root, folder[:3]):
            if b["type"] in ("DEB", "CPT"):
                lines.append({"id": b["id"], "date": b["date"], "description": b["description"],
                              "amount": -b["amount"], "account": "Bank current account", "source": b["source"]})
    for b in bank_records(root, folder):  # an Open Banking feed: booked money out
        if b["amount"] < 0 and b["booked"]:
            lines.append({**b, "amount": -b["amount"]})
    for u in usd_records(root, folder):  # card payments on the USD account
        if u["amount"] < 0 and u["description"].startswith("CARD"):
            lines.append({**u, "amount": -u["amount"]})
    return lines


def bank_records(root: Path, folder: str) -> list[dict]:
    """Every line of the client's Open Banking feed, money in and out. Empty if there is none."""
    out = []
    for p in sorted((root / "clients" / folder / "bank").glob("transactions*.json")):
        try:
            out += [{**b, "account": "Bank current account"}
                    for b in readers.read_open_banking(p, root, readers.PREFIX.get(folder, folder[:3]))]
        except (ValueError, KeyError, TypeError):
            continue
    return out


def usd_records(root: Path, folder: str) -> list[dict]:
    out = []
    for p in sorted((root / "clients" / folder / "usd").glob("*.pdf")):
        out += docs.read_usd_statement(p, root)
    return out


def payee(description: str) -> str:
    """Who a statement line is with: the description without its payment-type prefix and reference."""
    name = re.sub(r"^(CARD USD -|CARD \d+|PENDING|DD|SO|FPO|FPI|CHG)\s+", "", description.strip())
    return re.sub(r"\s*\([^)]*\)?\s*$", "", name).strip()


def supports(doc: dict, line: dict) -> bool:
    """A document supports a line when the totals are equal and the date or the merchant agrees."""
    if doc["total"] is None or doc["total"] != line["amount"]:
        return False
    if (doc.get("currency") or "GBP") != (line.get("currency") or "GBP"):
        return False
    if doc["date"] is not None:
        return doc["date"] == line["date"]
    return bool(docs.words(doc["merchant"]) & docs.words(line["description"]))


def match_documents(lines: list[dict], receipts: list[dict]) -> None:
    used = set()
    for line in lines:
        hit = next((r for r in receipts if r["file"] not in used and supports(r, line)), None)
        line["document"] = hit
        if hit:
            used.add(hit["file"])


# ---------- items ----------

def line_evidence(line: dict, signed: bool = False) -> dict:
    """A statement line as evidence. `signed` is for a raw bank record, where money in is positive."""
    s = line["source"]
    where = f"row {s['row']}" if "row" in s else f"page {s['page']}, line {s['line']}"
    amount = cash(abs(line["amount"]), line.get("currency"))
    way = "" if not signed else (" in" if line["amount"] > 0 else " out")
    return {"label": f"{line['account']}: {line['date']:%d/%m/%Y} {line['description']} {amount}{way}",
            "where": where, "row": s.get("row", s.get("line")), **s}


def invoice_evidence(r: dict) -> dict:
    """One row of the client's invoice register, as evidence."""
    s = r["source"]
    dated = f"{r['date']:%d/%m/%Y}" if r.get("date") else "date not readable"
    paid = f"paid {r['paid']:%d/%m/%Y}" if r.get("paid") else "no payment date recorded"
    return {"label": f"Invoice register: {r['number']} {r['client']} {r['currency']} {r['amount']:,.2f}, "
                     f"dated {dated}, {paid}",
            "where": f"sheet {s['sheet']}, row {s['row']}", **s}


def client_data(root: Path, folder: str, client_name: str = "") -> dict:
    """Everything read once for a client: statement lines, documents on file, invoices, bank feed, scope."""
    base = root / "clients" / folder
    lines = spend_lines(root, folder)
    rdir, idir = base / "receipts", base / "invoices"
    receipts = [docs.read_receipt(p, root) for p in sorted(rdir.iterdir())] if rdir.exists() else []
    inv_data, inv_unread = readers.load(sorted(idir.iterdir()), root, folder) if idir.exists() else ({}, [])
    match_documents(lines, receipts)
    return {"root": root, "folder": folder, "lines": lines, "receipts": receipts, "inv_unread": inv_unread,
            "register": inv_data.get("invoice_register", []),
            "bank": bank_records(root, folder), "usd": usd_records(root, folder),
            "holder": readers.account_holder(base / "bank" / "accounts.json"),
            "scope": engagement_scope(root, folder, client_name)}


# ---------- gap rules: what is missing, worked out from the raw files alone ----------

def _summary(rule: str, name: str, ls: list[dict], what: str) -> str:
    total = cash(sum(l["amount"] for l in ls), ls[0].get("currency"))
    return f"{rule} {name.title()}: {len(ls)} payment{'s' if len(ls) != 1 else ''}, {total}, {what}"


def find_gaps(data: dict) -> list[dict] | None:
    """Rules R1 to R4 over the bank feed, USD statements, invoice register and receipts.

    R1 money in with no matching invoice. R2 invoice past due and not paid.
    R3 repeated personal-looking card spend. R4 business spend with no receipt.
    None when the client has no bank feed or no invoice register to run them on: without a
    register every receipt would look unexplained. Fiona's query list is not read here.
    """
    bank, usd, register, root = data["bank"], data["usd"], data["register"], data["root"]
    if not bank or not register:
        return None
    gaps = []
    as_of = max(x["date"] for x in bank + usd)
    usd_text = " ".join(u["description"] for u in usd)

    for b in bank:  # R1
        if b["amount"] <= 0 or not b["booked"]:
            continue
        invoiced = any(r["number"] in b["description"] and r["currency"] == b["currency"] and r["amount"] == b["amount"]
                       for r in register)
        own_transfer = any(ref in usd_text for ref in re.findall(r"[A-Z]{2,}(?:-[A-Z0-9]+)+", b["description"]))
        if not invoiced and not own_transfer:
            gaps.append({"rule": "R1", "key": b["id"], "amount": b["amount"], "lines": [b["id"]],
                         "label": f"R1 {gbp(b['amount'])} in from {payee(b['description'])} on {b['date']:%d/%m/%Y}, no matching invoice",
                         "evidence": [line_evidence(b, signed=True)]})

    for r in register:  # R2
        if r["paid"] or not r["date"]:
            continue
        pdf = root / "clients" / data["folder"] / "invoices" / f"{r['number']}.pdf"
        m = re.search(r"Due Date\s+(\d{2}/\d{2}/\d{4})", docs.text_of(pdf)) if pdf.exists() else None
        due = datetime.strptime(m.group(1), "%d/%m/%Y").date() if m else None
        feed = usd if r["currency"] == "USD" else bank
        if due is None or due >= as_of or any(r["number"] in x["description"] and x["amount"] > 0 for x in feed):
            continue
        ev = [invoice_evidence(r), {"label": f"Invoice {r['number']}: {cash(r['amount'], r['currency'])}, due {due:%d/%m/%Y}",
                                    "where": "page 1", "file": docs.rel(pdf, root), "row": 1}]
        for f in sorted({x["source"]["file"] for x in feed if x["date"] >= r["date"]}):
            ev.append({"label": f"{Path(f).stem}: no money in with reference {r['number']}",
                       "where": "whole statement", "file": f, "row": 1})
        gaps.append({"rule": "R2", "key": r["number"], "amount": r["amount"], "lines": [], "evidence": ev,
                     "label": f"R2 {r['number']} {r['client']} {cash(r['amount'], r['currency'])}, "
                              f"due {due:%d/%m/%Y}, not paid by {as_of:%d/%m/%Y}"})

    groups: dict[str, list[dict]] = {}
    for l in data["lines"]:
        groups.setdefault(payee(l["description"]), []).append(l)
    for name, ls in groups.items():
        filed = any(l["document"] for l in ls)
        mcc = next((l.get("mcc") for l in ls if l.get("mcc")), None)
        if mcc in PERSONAL_MCC and not filed:  # R3
            if len(ls) >= REPEATED and sum(l["amount"] for l in ls) >= MATERIAL:
                what = f"{PERSONAL_MCC[mcc]}, looks personal"
                gaps.append({"rule": "R3", "key": name, "amount": sum(l["amount"] for l in ls),
                             "lines": [l["id"] for l in ls], "label": _summary("R3", name, ls, what),
                             "evidence": [{**line_evidence(ls[0]), "label": _summary("R3", name, ls, what)}]
                                         + [line_evidence(l) for l in ls[:3]]})
            continue
        # R4: a payee the client files receipts for, business kit, or the USD business account
        if filed or mcc in BUSINESS_MCC or ls[0].get("currency") == "USD" and ls[0]["description"].startswith("CARD"):
            missing = [l for l in ls if not l["document"]]
            if missing:
                gaps.append({"rule": "R4", "key": name, "amount": sum(l["amount"] for l in missing),
                             "lines": [l["id"] for l in missing], "label": _summary("R4", name, missing, "no receipt"),
                             "evidence": [line_evidence(l) for l in missing]})
    return gaps


def compare_gaps(items: list[dict], gaps: list[dict], asked: int) -> dict:
    """Set each gap against the firm's own questions. Marks the items; returns the tally."""
    matched, extra = [], []
    for i in items:
        i.setdefault("rule", None); i.setdefault("found_by_wafy", False)
    for g in gaps:
        def about(i: dict) -> bool:
            q = i["question"]
            if g["rule"] == "R1":
                return g["amount"] in [Decimal(a.replace(",", "")) for a in MONEY.findall(q)]
            if g["rule"] == "R2":
                return g["key"] in q
            if g["rule"] == "R3":
                return len(docs.words(g["key"]) & docs.words(q)) >= 2
            return bool(re.search(r"\breceipts\b", q, re.I)) and not MONEY.search(q)
        hit = next((i for i in items if i["origin"] == "query list" and i.get("rule") in (None, g["rule"]) and about(i)), None)
        if not hit:
            extra.append(g["label"])
            continue
        hit["rule"], hit["found_by_wafy"] = g["rule"], True
        hit.setdefault("gap_lines", []).extend(g["lines"])
        have = {(x["file"], x.get("row"), x.get("sheet")) for x in hit["evidence"]}
        for x in g["evidence"]:
            if (x["file"], x.get("row"), x.get("sheet")) not in have:
                hit["evidence"].append(x); have.add((x["file"], x.get("row"), x.get("sheet")))
        if hit["id"] not in matched:
            matched.append(hit["id"])
    summary = (f"Wafy found Fiona's {asked} questions" if len(matched) == asked
               else f"Wafy found {len(matched)} of Fiona's {asked} questions")
    if extra:
        summary += f", plus {len(extra)} more she did not ask about"
    return {"found": len(matched) + len(extra), "matched": matched, "extra": extra, "summary": summary}


def engagement_scope(root: Path, folder: str, client_name: str) -> dict:
    """What the client's letter of engagement leaves out, with the letter as evidence."""
    out = {"excluded": [], "covers": "", "evidence": []}
    want = docs.words(client_name) | set(folder.split("-"))
    letters = root / "firm" / "engagement-letters"
    for p in sorted(letters.glob("*.pdf")) if letters.exists() else []:
        if len(docs.words(p.stem) & want) < 2:
            continue
        text = re.sub(r"[ \t]+", " ", docs.text_of(p))
        m = re.search(r"Excluded[^:]*:(.+?)(?:\n\s*\n|\Z)", text, re.S)
        if m:
            out["excluded"] = [label for pat, label in SERVICES if re.search(pat, m.group(1), re.I)]
            out["evidence"].append({"label": "Letter of engagement, excluded: " + " ".join(m.group(1).split()),
                                    "where": "clause 03", "file": docs.rel(p, root), "row": 1})
        break
    profile = root / "clients" / folder / "PROFILE.md"
    if profile.exists():
        for n, line in enumerate(profile.read_text(encoding="utf-8").splitlines(), start=1):
            m = re.search(r"covers (.+? only)\b", line)
            if m:
                out["covers"] = m.group(1)
                out["evidence"].append({"label": f"Client profile: the engagement covers {m.group(1)}",
                                        "where": f"row {n}", "file": docs.rel(profile, root), "row": n})
                if not out["excluded"]:  # the letter could not be read: "only" means everything else is out
                    out["excluded"] = [label for _, label in SERVICES]
    return out


def items_for(root: Path, folder: str, client_name: str, queries: list[dict], data: dict | None = None) -> list[dict]:
    data = data or client_data(root, folder, client_name)
    lines, receipts, register, inv_unread = data["lines"], data["receipts"], data["register"], data["inv_unread"]
    gaps = find_gaps(data)
    open_lines = [l for l in lines if not l["document"]]
    items, taken = [], set()

    def add(**kw):
        kw.setdefault("replies", []); kw.setdefault("proof", None); kw.setdefault("status", "open")
        kw["client"], kw["folder"] = client_name, folder
        items.append(kw)

    for q in queries:
        asked = {"by": q["sent_by"], "on": q["sent_on"], "channel": q["channel"]}
        qsrc = {"label": f"Query list item {q['number']}, sent {q['sent_on']:%d/%m/%Y} by {q['sent_by']}",
                "where": f"row {q['source']['row']}", **q["source"]}
        inv_ev = [invoice_evidence(r) for r in register if r["number"] and r["number"] in q["question"]]
        amounts = [Decimal(a.replace(",", "")) for a in MONEY.findall(q["question"])]
        linked = []
        for a in amounts:
            pool = [l for l in open_lines if l["amount"] == a and l["id"] not in taken]
            pool.sort(key=lambda l: -len(docs.words(l["description"]) & docs.words(q["question"])))
            if pool:
                taken.add(pool[0]["id"]); linked.append(pool[0])
        if len(linked) > 1:  # one question about several payments: one item per payment
            for i, l in enumerate(linked):
                add(id=f"{folder}-q{q['number']}{chr(97 + i)}", origin="query list", asked=asked, kind="receipt",
                    title=f"{l['description'].title()}, {l['date']:%d %b}", amount=l["amount"],
                    question=f"Please send the receipt for {l['description'].title()}, {gbp(l['amount'])} on {l['date']:%d/%m/%Y}.",
                    line=l["id"], evidence=[line_evidence(l), qsrc] + inv_ev)
        else:
            l = linked[0] if linked else None
            add(id=f"{folder}-q{q['number']}", origin="query list", asked=asked, kind="question",
                title=(f"{l['description'].title()}, {l['date']:%d %b}" if l else (q["question"] if len(q["question"]) <= 60 else q["question"][:60].rsplit(" ", 1)[0] + "…")),
                amount=l["amount"] if l else (amounts[0] if amounts else None), question=q["question"],
                line=l["id"] if l else None, evidence=([line_evidence(l)] if l else []) + [qsrc] + inv_ev)

    # payments with no document that nobody has asked about yet
    # (with a bank feed the gap rules above do this job, and the result is set against the query list)
    groups: dict[str, list[dict]] = {}
    for l in open_lines if gaps is None else []:
        if l["id"] not in taken and "bank_id" not in l and l.get("currency", "GBP") == "GBP":  # feed lines wait for the rules
            groups.setdefault(re.sub(r"^CARD \d+ ", "", l["description"]), []).append(l)
    for n, (name, ls) in enumerate(sorted(groups.items(), key=lambda g: -sum(l["amount"] for l in g[1])), start=1):
        total = sum(l["amount"] for l in ls)
        if len(ls) > 1:
            q = (f"There are {len(ls)} payments to {name.title()} this quarter, {gbp(total)} in total, "
                 f"with no receipt or invoice. What are they for, and can you send the paperwork?")
        else:
            q = (f"{gbp(total)} to {name.title()} on {ls[0]['date']:%d/%m/%Y} has no receipt. "
                 f"Can you send it, or tell us what it was for?")
        add(id=f"{folder}-w-{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')}", origin="found by Wafy", payee=name, asked=None, kind="receipt",
            title=f"{name.title()}" + (f" × {len(ls)}" if len(ls) > 1 else f", {ls[0]['date']:%d %b}"),
            amount=total, question=q, line=ls[0]["id"], lines=[l["id"] for l in ls],
            evidence=[line_evidence(l) for l in ls])
    cover = {"lines": len(lines), "with_document": len(lines) - len(open_lines), "documents": len(receipts),
             "unread_documents": [r["file"] for r in receipts if r["total"] is None] + [u["file"] for u in inv_unread],
             "gap_check": compare_gaps(items, gaps, len(queries)) if gaps is not None else None}
    return items, cover


# ---------- replies ----------

def spoken_amounts(text: str) -> set[Decimal]:
    """Amounts written as figures or said as words: '£84', 'three hundred quid', 'three grand'."""
    found = {Decimal(a.replace(",", "")) for a in MONEY.findall(text)}
    for n, unit in re.findall(r"\b(\d[\d,]*(?:\.\d+)?)\s?(grand|thousand|k|pounds|quid)\b", text.lower()):
        found.add(Decimal(n.replace(",", "")) * (1 if unit in ("pounds", "quid") else 1000))  # a transcript may write "3 grand"
    total = current = 0
    seen = False
    for w in re.findall(r"[a-z]+", text.lower()) + ["."]:
        if w in UNITS:
            current += UNITS[w]; seen = True
        elif w in TENS:
            current += TENS[w]; seen = True
        elif w == "hundred" and seen:
            current *= 100
        elif w in ("thousand", "grand") and seen:
            total += current * 1000; current = 0
        elif w == "and" and seen:
            continue
        else:
            if seen and total + current >= 20:
                found.add(Decimal(total + current))
            total = current = 0; seen = False
    return found


def mentions(said: set[Decimal], amount: Decimal) -> bool:
    """A person saying 'two hundred and twelve' means the £212.40 line."""
    return amount in said or (amount != int(amount) and Decimal(int(amount)) in said)


def part_about(text: str, item: dict) -> str | None:
    """The part of a reply that is about this item: its numbered line, or the sentence naming its amount."""
    number = re.sub(r"\D", "", item["id"].rsplit("-q", 1)[-1]) if "-q" in item["id"] else None
    if number and re.search(r"(?im)^re:", text):
        m = re.search(rf"(?m)^{number}\.\s+(.+)$", text)
        if m:
            return m.group(1).strip()
    if item["amount"] is None:
        return None
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    for n, sentence in enumerate(parts):
        if mentions(spoken_amounts(sentence), item["amount"]):
            out = [sentence]
            for nxt in parts[n + 1:n + 3]:
                if spoken_amounts(nxt) or re.match(r"(?i)(the rest|and the|right,|okay|\d+\.)", nxt):
                    break
                out.append(nxt)
            return " ".join(out).strip()
    return None


def read_replies(root: Path, folder: str, since: date | None, staff: set[str]) -> list[dict]:
    """New messages in this-week/<client>: chat lines, voice note transcripts, photos and emails."""
    base = root / "this-week" / folder
    out = []
    if not base.exists():
        return out
    transcripts = {p.stem: p for p in base.glob("transcripts/*.txt")}
    for chat in sorted(base.glob("whatsapp/*/_chat.txt")):
        for n, raw in enumerate(chat.read_text(encoding="utf-8").splitlines(), start=1):
            m = WHATSAPP.match(raw)
            if not m:
                continue
            when = datetime.strptime(f"{m.group(1)} {m.group(2)}", "%d/%m/%Y %H:%M:%S")
            who, text = m.group(3).strip(), m.group(4).strip()
            if (since and when.date() < since) or who.split()[0] in staff:
                continue
            src = {"file": docs.rel(chat, root), "row": n}
            att = ATTACHED.search(text)
            if att:
                f = chat.parent / att.group(1)
                if f.suffix.lower() in AUDIO or f.stem in transcripts:
                    # the audio itself is transcribed; the pack's transcript is only the fallback
                    said = voice.transcript_for(f) if voice and f.suffix.lower() in AUDIO and f.exists() else None
                    if said:
                        out.append({"when": when, "who": who, "channel": "voice note", "kind": "text", "text": said.strip(),
                                    "source": {"file": docs.rel(f, root), "row": 1},
                                    "transcribed_by": "ElevenLabs speech-to-text"})
                    elif f.stem in transcripts:
                        t = transcripts[f.stem]
                        out.append({"when": when, "who": who, "channel": "voice note", "kind": "text",
                                    "text": t.read_text(encoding="utf-8").strip(),
                                    "source": {"file": docs.rel(t, root), "row": 1},
                                    "transcribed_by": "pack transcript (fallback)"})
                elif f.suffix.lower() in (".jpg", ".jpeg", ".png", ".pdf") and f.exists():
                    out.append({"when": when, "who": who, "channel": "WhatsApp photo", "kind": "document",
                                "text": "", "document": docs.read_receipt(f, root), "source": src})
                continue
            if out and out[-1]["kind"] == "document" and out[-1]["when"] == when:
                out[-1]["text"] = text  # the caption sent with the photo
                continue
            out.append({"when": when, "who": who, "channel": "WhatsApp", "kind": "text", "text": text, "source": src})
    for p in sorted(base.glob("email/*.eml")):
        msg = message_from_bytes(p.read_bytes(), policy=policy.default)
        body = msg.get_body(preferencelist=("plain",))
        try:
            when = msg["date"].datetime.replace(tzinfo=None)
        except (AttributeError, TypeError, ValueError):
            when = datetime.combine(since or date.today(), datetime.min.time())
        who = str(msg["from"] or "")
        src = {"file": docs.rel(p, root), "row": 1}
        out.append({"when": when, "who": who, "channel": "email", "kind": "text",
                    "text": f"{msg['subject']}\n{body.get_content() if body else ''}".strip(),
                    "source": src})
        attached, skipped = docs.read_eml_documents(p, root)
        for d in attached:
            out.append({"when": when, "who": who, "channel": "email", "kind": "document",
                        "text": "", "document": d, "source": src})
        for w in skipped:
            out.append({"when": when, "who": who, "channel": "email", "kind": "text",
                        "text": f"[skipped attachment {w['attachment']}: {w['reason']}]", "source": src})
    return sorted(out, key=lambda r: r["when"])


RULE_NOTES = [
    (r"\bdeposit\b", "A tenant's deposit is not rental income. In England it must be protected in a "
                     "government-approved scheme within 30 days of receipt."),
    (r"\bfloat\b|change tin", "A cash float is not an expense. It stays on the balance sheet as cash in hand, with no VAT."),
    (r"\bgym\b|wellbeing|takeaway|grocer", "An expense is allowable only if it is wholly and exclusively for the "
                                          "business. Gym, groceries and takeaways are normally personal."),
    (r"own savings|moving my own", "Money the owner moves in is capital introduced, not income."),
]


def _reply_key(r: dict) -> tuple:
    return (r["source"]["file"], r["source"].get("row"), str(r["when"]), r["who"], r["text"],
            (r.get("document") or {}).get("attachment"), (r.get("document") or {}).get("sha1") or (r.get("document") or {}).get("file"))


def _same_document(a: dict, b: dict) -> bool:
    """The same bytes, or the same merchant, date and total. The file name is not looked at."""
    if a.get("sha1") and a.get("sha1") == b.get("sha1"):
        return True
    return (a["total"] is not None and a["total"] == b["total"] and a["date"] is not None and a["date"] == b["date"]
            and (a.get("currency") or "GBP") == (b.get("currency") or "GBP")
            and bool(docs.words(a["merchant"]) & docs.words(b["merchant"])))


def check_attachment(item: dict, d: dict, r: dict, lines_by_id: dict[str, dict], data: dict) -> None:
    """One attached document against the item's missing-receipt lines. A line is proved only on a penny match."""
    proved = item.setdefault("proved", {})
    entry = {"name": d.get("attachment") or Path(d["file"]).name, "source": r["source"], "total": d["total"],
             "currency": d.get("currency") or "GBP", "merchant": d["merchant"], "date": d["date"],
             "status": "unmatched", "line": None, "duplicate_of": None}
    held = next((x for x in data.get("receipts", []) if _same_document(d, x)), None)
    twin = next((x for x in item.get("_seen_docs", []) if _same_document(d, x)), None)
    line = next((lines_by_id[x] for x in item.get("gap_lines", []) if x in lines_by_id and x not in proved
                 and supports(d, lines_by_id[x])), None)
    if d["total"] is None:
        entry["status"] = "unreadable"
    elif held or twin:  # already on file, or sent twice: it proves nothing new
        entry["status"] = "duplicate"
        entry["duplicate_of"] = held["file"] if held else (twin.get("attachment") or twin["file"])
        covered = next((l for l in data.get("lines", []) if held and l.get("document") is held), None) or \
            next((lines_by_id[k] for k, v in proved.items() if twin and v == (twin.get("attachment") or twin["file"])), None)
        entry["line"] = line_evidence(covered) if covered else None
    elif line:
        entry["status"] = "matched"
        entry["line"] = line_evidence(line)
        proved[line["id"]] = entry["name"]
    item.setdefault("_seen_docs", []).append(d)
    item.setdefault("attachments", []).append(entry)


def bank_view(item: dict, data: dict) -> None:
    """For a conflict over money in: the bank lines that bear on it, and which answer they support."""
    credit = next((b for b in data.get("bank", []) if b["id"] in item.get("gap_lines", []) and b["amount"] > 0), None)
    if not credit:
        return
    payer, holder = payee(credit["description"]), data.get("holder", "")
    p, h = payer.lower().split(), holder.lower().split()
    same = bool(p and h) and p[-1] == h[-1] and all(b.startswith(a) for a, b in zip(p[:-1], h[:-1]))
    earlier = [b for b in data["bank"] if b["amount"] < 0 and b["date"] <= credit["date"] and payer and payer in b["description"]]
    item["bank_evidence"] = [line_evidence(credit, signed=True)] + [line_evidence(b, signed=True) for b in earlier]
    own = next((x for x in item["replies"] if x.get("is_answer") and OWN_MONEY.search(x.get("quote", ""))), None)
    if same and earlier:
        out_total = gbp(-sum(b["amount"] for b in earlier))
        why = (f'the payer name "{payer}" matches the account holder, {holder}, and {len(earlier)} earlier transfers out '
               f'went to "{payee(earlier[0]["description"])}" ({out_total} in total, first on {earlier[0]["date"]:%d/%m/%Y})')
        item["bank_supports"] = (f"The bank supports {own['who']}: {why}. That fits his own money coming back, not client income."
                                 if own else f"The bank points to the account holder's own money: {why}. No reply says so yet.")
    elif same:
        item["bank_supports"] = f'The payer name "{payer}" matches the account holder, {holder}, but there are no earlier transfers out to compare.'
    else:
        item["bank_supports"] = f'The bank does not settle this: the payer "{payer}" is not the account holder.'
    item["bank_supports"] += " Nothing is booked until Fiona decides."


def scope_request(items: list[dict], r: dict, note: dict, contact: str, data: dict) -> None:
    """A request in a reply for work the engagement leaves out becomes its own item for the reviewer."""
    scope = data.get("scope") or {}
    wanted = [(pat, label) for pat, label in SERVICES if label in scope.get("excluded", [])]
    parts = [x.strip() for x in re.split(r"(?<=[.!?])\s+|\n+", r["text"]) if x.strip()]
    hits = [n for n, x in enumerate(parts) if ASKING.search(x) and any(re.search(pat, x, re.I) for pat, _ in wanted)]
    if not hits or any(i["origin"] == "reply" and i.get("request_source") == r["source"] for i in items):
        return
    labels = [label for pat, label in wanted if any(re.search(pat, parts[n], re.I) for n in hits)]
    quote = " ".join(parts[n] + (" " + parts[n + 1] if n + 1 < len(parts) and n + 1 not in hits
                                 and re.match(r"(?i)please\b", parts[n + 1]) else "") for n in hits)
    number = 1 + max([int(m.group(1)) for i in items for m in [re.search(r"-q(\d+)", i["id"])] if m], default=0)
    what = " and ".join(labels)
    reason = (f"Outside the engagement: {what} {'is' if len(labels) == 1 else 'are'} excluded by the letter of engagement"
              + (f", which covers {scope['covers']}" if scope.get("covers") else "") + ". Wafy has not accepted it or replied to it. "
              + ("" if note["verified_sender"] else f"It came from {r['who']}, and a change of scope must come from {contact or 'the client'} directly. ")
              + "Fiona decides.")
    first = items[0] if items else {}
    items.append({"id": f"{first.get('folder', data.get('folder', 'client'))}-q{number}", "origin": "reply", "kind": "request",
                  "status": "needs_fiona", "asked": None, "title": what[0].upper() + what[1:], "amount": None,
                  "question": quote, "quote": quote, "line": None, "proof": None, "rule": None, "found_by_wafy": False,
                  "request_source": r["source"], "requested": labels, "conflict": reason, "reason": reason,
                  "evidence": [{"label": f"{r['channel'].capitalize()} from {r['who']}, {r['when']:%d/%m/%Y}: {quote}",
                                "where": "message body", **r["source"]}] + list(scope.get("evidence", [])),
                  "replies": [{**note, "quote": quote, "is_answer": False}],
                  "client": first.get("client", ""), "folder": first.get("folder", data.get("folder", ""))})


def apply_replies(items: list[dict], lines_by_id: dict[str, dict], replies: list[dict], contact: str,
                  data: dict | None = None) -> list[dict]:
    """Attach each reply to the items it is about. Returns the replies that matched nothing.

    A reply that has been applied before is skipped, so importing the same file twice changes nothing.
    """
    data = data or {}
    loose = []
    first = contact.split()[0].lower() if contact else ""
    seen = {_reply_key(x) for i in items for x in i["replies"]} | {k for i in items for k in i.get("_loose", [])}
    for r in replies:
        who = r["who"].lower()
        verified = bool(first) and first in who and "assistant" not in who
        note = {"when": r["when"], "who": r["who"], "channel": r["channel"], "text": r["text"],
                "source": r["source"], "verified_sender": verified}
        if r.get("transcribed_by"):
            note["transcribed_by"] = r["transcribed_by"]
        if r["kind"] == "document":
            d = r["document"]
            note["document"] = {k: d[k] for k in ("file", "attachment", "merchant", "date", "total", "currency", "sha1") if k in d}
        if _reply_key(note) in seen:
            continue
        seen.add(_reply_key(note))
        live = [i for i in items if i["status"] != "cleared"]
        if r["kind"] == "document":
            hit = next((i for i in live if i.get("line") and not i.get("lines") and supports(d, lines_by_id[i["line"]])), None)
            if hit:
                line = lines_by_id[hit["line"]]
                hit["replies"].append(note)
                hit["status"] = "cleared"
                hit["proof"] = {"document": d["file"], "document_total": d["total"], "statement_amount": line["amount"],
                                "difference": d["total"] - line["amount"], "document_date": d["date"],
                                "merchant": d["merchant"],
                                "check": "document total equals the statement line, same date"}
                continue
            owner = next((i for i in live if i.get("rule") == "R4" and i.get("gap_lines")), None)
            if owner:  # a question about many missing receipts: each document is checked against each line
                owner["replies"].append(note)
                check_attachment(owner, d, r, lines_by_id, data)
                continue
            claimed = spoken_amounts(r["text"])
            near = [i for i in live if i["amount"] is not None and (mentions(claimed, i["amount"]) or
                    (d["merchant"] and len(docs.words(d["merchant"]) & docs.words(i["title"])) >= 2))]
            if near:
                near[0]["replies"].append(note)
                near[0]["status"] = "conflict"
                near[0]["conflict"] = (f"The photo reads {d['merchant']} {gbp(d['total'])}"
                                       f" but the statement line is {gbp(near[0]['amount'])}.")
                continue
            loose.append(note); continue
        linked = False
        for i in live:
            quote = part_about(r["text"], i)
            if not quote:
                continue
            linked = True
            answer = not NOT_AN_ANSWER.search(quote)
            i["replies"].append({**note, "quote": quote, "is_answer": answer})
            for pattern, rule in RULE_NOTES:
                if re.search(pattern, quote, re.I) and rule not in i.setdefault("rule_notes", []):
                    i["rule_notes"].append(rule)
            if not answer:
                if i["status"] in ("open", "acknowledged") and ASSURANCE.search(quote):
                    i["status"] = "still_open"
                    i["reason"] = (f'"{ASSURANCE.search(quote).group(0).capitalize()}" is not an answer and proves nothing. '
                                   "No document or bank line shows it is settled, so Wafy chases again.")
                elif i["status"] == "open":
                    i["status"] = "acknowledged"
                continue
            answers = [x for x in i["replies"] if x.get("is_answer")]
            senders = {x["who"] for x in answers}
            if len(senders) > 1:
                i["status"] = "conflict"
                i["conflict"] = "Two people gave different answers. Wafy does not choose between them."
            elif not verified:
                i["status"] = "unverified"
                i["conflict"] = f"This answer came from {r['who']}, not from {contact}. It needs the client to confirm."
            else:
                i["status"] = "answered"
        scope_request(items, r, note, contact, data)
        linked = linked or any(i.get("request_source") == r["source"] and i["origin"] == "reply" for i in items)
        if not linked:
            loose.append(note)
    for i in items:
        if i["status"] == "conflict" and data.get("bank"):
            bank_view(i, data)
        if i.get("attachments") and i["status"] != "cleared":  # documents prove lines; the item closes only when all are proved
            need, proved = i.get("gap_lines", []), i.get("proved", {})
            i["progress"] = {"matched": len(proved), "of": len(need)}
            count = lambda s: sum(1 for a in i["attachments"] if a["status"] == s)
            i["still_needed"] = [line_evidence(lines_by_id[x]) for x in need if x not in proved and x in lines_by_id]
            tally = (f"{len(proved)} of {len(need)} missing receipts matched to the penny by {len(i['attachments'])} attachments"
                     f" ({count('matched')} matched, {count('duplicate')} already on file or sent twice, "
                     f"{count('unmatched')} matching no line, {count('unreadable')} unreadable).")
            i.pop("conflict", None)  # who sent them does not matter: each document is checked against the statement
            if need and len(proved) == len(need):
                i["status"] = "cleared"
                i["proof"] = {"check": "every missing-receipt line has a document equal to it to the penny, same date",
                              "lines": dict(proved), "difference": Decimal("0.00")}
                i["reason"] = tally
            else:
                i["status"] = "still_open"
                i["reason"] = tally + f" {len(need) - len(proved)} still have no receipt."
        i.pop("_seen_docs", None)
    if items and loose:
        items[0].setdefault("_loose", [])
        items[0]["_loose"] += [k for k in map(_reply_key, loose) if k not in items[0]["_loose"]]
    return loose


# ---------- the message ----------

def draft(first_name: str, items: list[dict], sender: str, limit: int = 6) -> str:
    """One short message. Items already asked come first, then the largest new ones."""
    need = [i for i in items if i["status"] in ("open", "acknowledged", "still_open")]
    need.sort(key=lambda i: (i["origin"] != "query list", -(i["amount"] or 0)))
    got = [i for i in items if i["status"] == "cleared"]
    out = [f"Hi {first_name},"]
    if got:
        out.append("Thanks, got " + " and ".join(f"{i['title']} ({gbp(i['amount'])})" for i in got) + ".")
    if not need:
        out.append("That is everything we asked for. Nothing more needed for now.")
    else:
        out.append(f"{'Still' if got else 'To finish the quarter we'} need{'' if not got else 'ed'}:".replace("Still needed", "Still needed"))
        for n, i in enumerate(need[:limit], start=1):
            if i["kind"] == "receipt" and i["origin"] == "query list":
                out.append(f"{n}. Receipt photo: {i['title']}, {gbp(i['amount'])}")
            elif i.get("still_needed"):  # some receipts came, these did not
                out.append(f"{n}. Thanks for the receipts. Still missing: "
                           + "; ".join(x["label"].split(": ", 1)[-1] for x in i["still_needed"]))
            else:
                out.append(f"{n}. {i['question']}")
        if len(need) > limit:
            out.append(f"({len(need) - limit} smaller ones can wait for the next message.)")
        out.append("A photo or a one-line reply here is enough.")
    out.append(f"Thanks, {sender}")
    return "\n".join(out)


def contact_of(root: Path, folder: str) -> str:
    for d in sorted((root / "clients" / folder / "whatsapp").glob("*")) if (root / "clients" / folder / "whatsapp").exists() else []:
        m = re.search(r"WhatsApp Chat (?:- |with )(.+)$", d.name)
        if m:
            return m.group(1).strip()
    return ""


# ---------- run ----------

def run(root: Path, only: str | None = None, with_replies: bool = True) -> dict:
    queries = query_list(root)
    clients = {}
    for q in queries:
        folder = folder_for(root, q["client"])
        if folder and (only is None or folder == only):
            clients.setdefault(folder, {"name": q["client"], "queries": []})["queries"].append(q)
    out = {"generated_from": docs.rel(root, root.parent), "clients": []}
    for folder, c in clients.items():
        data = client_data(root, folder, c["name"])
        items, cover = items_for(root, folder, c["name"], c["queries"], data)
        lines_by_id = {l["id"]: l for l in data["lines"]}
        since = min((q["sent_on"] for q in c["queries"] if q["sent_on"]), default=None)
        replies = read_replies(root, folder, since, {"Fiona", "Tom"}) if with_replies else []
        contact = contact_of(root, folder)
        hello, sender = (contact or c["name"]).split()[0], c["queries"][0]["sent_by"].split()[0]
        before = draft(hello, items, sender)
        loose = apply_replies(items, lines_by_id, replies, contact, data)
        for i in items:
            i.pop("_loose", None)
        count = lambda *s: sum(1 for i in items if i["status"] in s)
        out["clients"].append({
            "folder": folder, "name": c["name"], "contact": contact, "items": items, "cover": cover,
            "replies_read": len(replies), "replies_unlinked": loose,
            "gap_check": cover.pop("gap_check", None),
            "counts": {"cleared": count("cleared"), "for_reviewer": count("answered", "conflict", "unverified", "needs_fiona"),
                       "still_open": count("open", "acknowledged", "still_open"), "total": len(items)},
            "first_message": before,
            "next_message": draft(hello, items, sender),
        })
    return out


def dump(state: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1, default=str, ensure_ascii=False), encoding="utf-8")
