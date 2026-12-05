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

MONEY = re.compile(r"(?:£|GBP\s?)\s?([\d,]+(?:\.\d{2})?)")
WHATSAPP = re.compile(r"^‎?\[(\d{2}/\d{2}/\d{4}), (\d{2}:\d{2}:\d{2})\] ([^:]+): (.*)$")
ATTACHED = re.compile(r"<attached: ([^>]+)>")
NOT_AN_ANSWER = re.compile(
    r"no idea|not sure|don'?t know|can'?t (find|remember)|(will|i'?ll) (dig|look|check|find|send)|"
    r"get back to you|in hand|should arrive", re.I)
UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}


def gbp(x: Decimal | None) -> str:
    return f"£{x:,.2f}" if x is not None else "amount not stated"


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
    return lines


def supports(doc: dict, line: dict) -> bool:
    """A document supports a line when the totals are equal and the date or the merchant agrees."""
    if doc["total"] is None or doc["total"] != line["amount"]:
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

def line_evidence(line: dict) -> dict:
    s = line["source"]
    where = f"row {s['row']}" if "row" in s else f"page {s['page']}, line {s['line']}"
    return {"label": f"{line['account']}: {line['date']:%d/%m/%Y} {line['description']} {gbp(line['amount'])}",
            "where": where, **s}


def invoice_evidence(r: dict) -> dict:
    """One row of the client's invoice register, as evidence."""
    s = r["source"]
    dated = f"{r['date']:%d/%m/%Y}" if r.get("date") else "date not readable"
    paid = f"paid {r['paid']:%d/%m/%Y}" if r.get("paid") else "no payment date recorded"
    return {"label": f"Invoice register: {r['number']} {r['client']} {r['currency']} {r['amount']:,.2f}, "
                     f"dated {dated}, {paid}",
            "where": f"sheet {s['sheet']}, row {s['row']}", **s}


def items_for(root: Path, folder: str, client_name: str, queries: list[dict]) -> list[dict]:
    lines = spend_lines(root, folder)
    rdir = root / "clients" / folder / "receipts"
    receipts = [docs.read_receipt(p, root) for p in sorted(rdir.iterdir())] if rdir.exists() else []
    idir = root / "clients" / folder / "invoices"
    inv_data, inv_unread = readers.load(sorted(idir.iterdir()), root, folder) if idir.exists() else ({}, [])
    register = inv_data.get("invoice_register", [])
    match_documents(lines, receipts)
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
    groups: dict[str, list[dict]] = {}
    for l in open_lines:
        if l["id"] not in taken:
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
             "unread_documents": [r["file"] for r in receipts if r["total"] is None] + [u["file"] for u in inv_unread]}
    return items, cover


# ---------- replies ----------

def spoken_amounts(text: str) -> set[Decimal]:
    """Amounts written as figures or said as words: '£84', 'three hundred quid', 'three grand'."""
    found = {Decimal(a.replace(",", "")) for a in MONEY.findall(text)}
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
                if f.stem in transcripts:
                    t = transcripts[f.stem]
                    out.append({"when": when, "who": who, "channel": "voice note", "kind": "text",
                                "text": t.read_text(encoding="utf-8").strip(),
                                "source": {"file": docs.rel(t, root), "row": 1}})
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


def apply_replies(items: list[dict], lines_by_id: dict[str, dict], replies: list[dict], contact: str) -> list[dict]:
    """Attach each reply to the items it is about. Returns the replies that matched nothing."""
    loose = []
    first = contact.split()[0].lower() if contact else ""
    for r in replies:
        who = r["who"].lower()
        verified = bool(first) and first in who and "assistant" not in who
        note = {"when": r["when"], "who": r["who"], "channel": r["channel"], "text": r["text"],
                "source": r["source"], "verified_sender": verified}
        live = [i for i in items if i["status"] != "cleared"]
        if r["kind"] == "document":
            d = r["document"]
            note["document"] = {k: d[k] for k in ("file", "attachment", "merchant", "date", "total") if k in d}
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
                if i["status"] == "open":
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
        if not linked:
            loose.append(note)
    return loose


# ---------- the message ----------

def draft(first_name: str, items: list[dict], sender: str, limit: int = 6) -> str:
    """One short message. Items already asked come first, then the largest new ones."""
    need = [i for i in items if i["status"] in ("open", "acknowledged")]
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
        items, cover = items_for(root, folder, c["name"], c["queries"])
        lines_by_id = {l["id"]: l for l in spend_lines(root, folder)}
        since = min((q["sent_on"] for q in c["queries"] if q["sent_on"]), default=None)
        replies = read_replies(root, folder, since, {"Fiona", "Tom"}) if with_replies else []
        contact = contact_of(root, folder)
        hello, sender = (contact or c["name"]).split()[0], c["queries"][0]["sent_by"].split()[0]
        before = draft(hello, items, sender)
        loose = apply_replies(items, lines_by_id, replies, contact)
        count = lambda *s: sum(1 for i in items if i["status"] in s)
        out["clients"].append({
            "folder": folder, "name": c["name"], "contact": contact, "items": items, "cover": cover,
            "replies_read": len(replies), "replies_unlinked": loose,
            "counts": {"cleared": count("cleared"), "for_reviewer": count("answered", "conflict", "unverified"),
                       "still_open": count("open", "acknowledged"), "total": len(items)},
            "first_message": before,
            "next_message": draft(hello, items, sender),
        })
    return out


def dump(state: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1, default=str, ensure_ascii=False), encoding="utf-8")
