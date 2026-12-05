"""Unify the whole Keane & Keith pack into ONE append-friendly file: data/unified.jsonl (one record per line).
Every record: uid, kind, client, period, date, amount_pence, currency, text, attrs, source{file,row|page|line}, file_sha256.
Deterministic (sorted, no timestamps in records): running it twice gives byte-identical output, which is the idempotency proof.
Also builds data/unified.db (SQLite) for queries, and data/run-log.json. Usage: python3 unify.py [--check]"""
import csv, glob, hashlib, io, json, os, re, sqlite3, sys, collections
from decimal import Decimal
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
import datetime as dt
import pymupdf

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACK = os.environ.get("KK_PACK", os.path.join(ROOT, "pack"))
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"); os.makedirs(OUT, exist_ok=True)
MONEY = re.compile(r"(?<![\d.])£?\s?(\d+(?:,\d{3})*\.\d{2})(?!\d)")
IPHONE = re.compile(r"^\[(\d{2}/\d{2}/\d{4}), (\d{2}:\d{2}:\d{2})\] ([^:]+?): (.*)$")
ANDROID = re.compile(r"^(\d{2}/\d{2}/\d{4}), (\d{2}:\d{2}) - ([^:]+?): (.*)$")
MEDIA = re.compile(r"([\w\-. ]+\.(?:jpg|jpeg|png|opus|pdf))", re.I)
_sha = {}
voice_chat = {}

def pence(x):
    s = str(x).strip().replace(",", "").replace("£", "").replace("$", "").replace("€", "")
    if s in ("", "--", "-", "None"): return None
    try: return int((Decimal(s) * 100).to_integral_value())
    except Exception: return None

def sha(path):
    if path not in _sha: _sha[path] = hashlib.sha256(open(path, "rb").read()).hexdigest()
    return _sha[path]

def where(rel):
    p = rel.split("/")
    if p[0] == "clients": return p[1], "open"
    if p[0] == "this-week": return p[1], "this-week"
    if p[0] == "worked-examples": return p[1], "worked-example"
    return None, "firm"

def iso_dmy(s): d, m, y = s.split("/"); return f"{y}-{m}-{d}"
def clean(s): return re.sub(r"\s+", " ", s or "").strip()

class Store:
    def __init__(self): self.r = {}; self.dups = collections.Counter(); self.unread = collections.Counter()
    def add(self, rec, abs_path=None):
        if abs_path: rec["file_sha256"] = sha(abs_path)
        u = rec["uid"]
        if u in self.r:
            self.dups[rec["kind"]] += 1
            a = self.r[u].setdefault("also_in", []);
            if rec["source"]["file"] not in a and rec["source"]["file"] != self.r[u]["source"]["file"]: a.append(rec["source"]["file"])
            return
        self.r[u] = rec

def rec(kind, uid, rel, **kw):
    c, per = where(rel)
    base = dict(uid=uid, kind=kind, client=c, period=per, date=None, amount_pence=None, currency=None, text="", attrs={}, source=dict(file=rel))
    base.update(kw); return base

# ---------------- readers ----------------
def read_bank_starter(S):
    p = os.path.join(PACK, "starter/data/bank_lines.jsonl")
    for l in open(p):
        x = json.loads(l); rel = x["source"]["file"]; _, per = where(rel)
        r = rec("transaction", f"{x['client']}:txn:{x['id']}", rel, client=x["client"], period=per, date=x["date"], amount_pence=pence(x["amount"]),
                currency=x.get("currency"), text=x["description"], source=x["source"],
                attrs=dict(id=x["id"], counterparty=x.get("counterparty"), type=x.get("type"), amount_gbp_pence=pence(x.get("amount_gbp")), account="bank"))
        r["client"] = x["client"]; S.add(r, os.path.join(PACK, rel) if os.path.exists(os.path.join(PACK, rel)) else None)

def read_text(path):
    b = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1252"):
        try: return b.decode(enc)
        except UnicodeDecodeError: pass
    return b.decode("latin-1")

def read_this_week_bank(S):
    for f in glob.glob(PACK + "/this-week/*/bank/*"):
        rel = os.path.relpath(f, PACK); c = where(rel)[0]
        if f.endswith(".csv"):
            for n, row in enumerate(csv.DictReader(io.StringIO(read_text(f))), 2):
                d = pence(row.get("Credit Amount")) ; out = pence(row.get("Debit Amount"))
                amt = d if d else (-out if out else None)
                S.add(rec("transaction", f"{c}:txn:tw-{os.path.basename(f)}:{n}", rel, date=iso_dmy(row["Transaction Date"]), amount_pence=amt, currency="GBP",
                          text=row["Transaction Description"], source=dict(file=rel, row=n),
                          attrs=dict(type=row.get("Transaction Type"), account="bank", status="Booked", layout="format-A (new account)")), f)
        elif f.endswith(".json"):
            j = json.load(open(f))
            for n, t in enumerate(j["Data"]["Transaction"], 1):
                a = pence(t["Amount"]["Amount"]); a = a if t["CreditDebitIndicator"] == "Credit" else -a
                S.add(rec("transaction", f"{c}:txn:tw:{t['TransactionId']}", rel, date=t["BookingDateTime"][:10], amount_pence=a, currency=t["Amount"]["Currency"],
                          text=t.get("TransactionInformation", ""), source=dict(file=rel, row=n),
                          attrs=dict(account="bank", status=t.get("Status"), transaction_id=t["TransactionId"], layout="open-banking refreshed feed")), f)

def read_pdfs(S):
    for f in sorted(glob.glob(PACK + "/**/*.pdf", recursive=True)):
        rel = os.path.relpath(f, PACK)
        try: d = pymupdf.open(f); text = "\n".join(p.get_text() for p in d); pages = len(d)
        except Exception as e: S.unread["pdf-error"] += 1; text, pages = "", 0
        m = re.search(r"(?:Number|Invoice No\.?|Document:|Statement)\s*[:#]?\s*([A-Z0-9][A-Z0-9\-/]{3,})", text)
        dm = re.search(r"(\d{4}-\d{2}-\d{2})", os.path.basename(f))
        S.add(rec("document", f"{where(rel)[0] or 'firm'}:doc:{rel}", rel, date=dm.group(1) if dm else None, text=clean(text)[:6000], source=dict(file=rel, pages=pages),
                  attrs=dict(folder=rel.split("/")[2] if rel.startswith(("clients", "this-week", "worked-examples")) else rel.split("/")[1], number=m.group(1) if m else None,
                             amounts_pence=sorted({pence(x.group(1)) for x in MONEY.finditer(text)}), text_extracted=bool(text.strip()))), f)

def read_stubs(S):
    """Files we cannot read as text yet are still recorded, flagged unreadable, so nothing silently disappears."""
    for ext, why in (("jpg", "photo: needs OCR/vision"), ("jpeg", "photo: needs OCR/vision"), ("png", "image"), ("opus", "audio (transcript used if present)"),
                     ("xlsx", "spreadsheet not parsed yet"), ("docx", "word file not parsed yet")):
        for f in sorted(glob.glob(PACK + f"/**/*.{ext}", recursive=True)):
            rel = os.path.relpath(f, PACK)
            if rel.startswith(("starter", "schema", "reference")): continue
            dm = re.search(r"(20\d{2}[-_]?\d{2}[-_]?\d{2})", os.path.basename(f)); d = None
            if dm:
                x = re.sub(r"\D", "", dm.group(1)); d = f"{x[:4]}-{x[4:6]}-{x[6:8]}"
            S.unread[ext] += 1
            S.add(rec("document", f"{where(rel)[0] or 'firm'}:file:{rel}", rel, date=d, text=os.path.basename(f), source=dict(file=rel),
                      attrs=dict(unreadable=True, reason=why, folder=rel.split("/")[2] if len(rel.split("/")) > 3 else rel.split("/")[1])), f)

def read_xml(S):
    for f in sorted(glob.glob(PACK + "/clients/**/*.xml", recursive=True)):
        rel = os.path.relpath(f, PACK); t = clean(re.sub(r"<[^>]+>", " ", open(f, encoding="utf-8").read()))
        S.add(rec("document", f"{where(rel)[0]}:doc:{rel}", rel, text=t[:6000], source=dict(file=rel), attrs=dict(folder="e-invoices", amounts_pence=sorted({pence(x.group(1)) for x in MONEY.finditer(t)}))), f)

def read_whatsapp(S):
    voice = {}
    for f in glob.glob(PACK + "/this-week/*/transcripts/*.txt"):
        voice[os.path.splitext(os.path.basename(f))[0]] = open(f, encoding="utf-8").read().strip()
    for f in sorted(glob.glob(PACK + "/**/whatsapp/**/*.txt", recursive=True)):
        rel = os.path.relpath(f, PACK); c = where(rel)[0]; cur = None; n = 0
        def flush():
            if not cur: return
            t = cur["text"]; att = MEDIA.search(t); stem = os.path.splitext(att.group(1).strip())[0] if att else None
            if stem and stem in voice: voice_chat[stem] = dict(chat=rel, line=cur["line"], sender=cur["who"], time=cur["time"]); return  # the transcript record below carries this voice note
            uid = "wa:" + hashlib.sha1(f"{c}|{cur['date']}|{cur['time']}|{cur['who']}|{cur['text']}".encode()).hexdigest()[:12]
            S.add(rec("message", f"{c}:{uid}", rel, date=cur["date"], text=clean(t), source=dict(file=rel, line=cur["line"]),
                      attrs=dict(channel="whatsapp", time=cur["time"], sender=cur["who"], attachment=att.group(1).strip() if att else None, voice_transcript=bool(stem and stem in voice))), f)
        for i, line in enumerate(open(f, encoding="utf-8", errors="replace").read().replace("‎", "").splitlines(), 1):
            m = IPHONE.match(line) or ANDROID.match(line)
            if m:
                flush(); cur = dict(date=iso_dmy(m.group(1)), time=m.group(2), who=m.group(3), text=m.group(4), line=i)
            elif cur and line.strip(): cur["text"] += " " + line.strip()
        flush()

def read_voice(S):
    for f in sorted(glob.glob(PACK + "/this-week/*/transcripts/*.txt")):
        rel = os.path.relpath(f, PACK); c = where(rel)[0]; stem = os.path.splitext(os.path.basename(f))[0]
        dm = re.search(r"(\d{4})-(\d{2})-(\d{2})", stem) or re.search(r"(\d{4})(\d{2})(\d{2})", stem)
        S.add(rec("message", f"{c}:voice:{stem}", rel, date="-".join(dm.groups()) if dm else None, text=clean(open(f, encoding="utf-8").read()), source=dict(file=rel),
                  attrs=dict(channel="voice-note", audio_stem=stem, sender=voice_chat.get(stem, {}).get("sender", "client"), sent_in_chat=voice_chat.get(stem))), f)

def read_emails(S):
    for f in sorted(glob.glob(PACK + "/**/*.eml", recursive=True)):
        rel = os.path.relpath(f, PACK); c = where(rel)[0]
        m = BytesParser(policy=policy.default).parse(open(f, "rb"))
        b = m.get_body(preferencelist=("plain", "html")); body = b.get_content() if b else ""
        try: d = parsedate_to_datetime(m["Date"]).isoformat()
        except Exception: d = None
        mid = hashlib.sha1((m["Message-ID"] or rel).encode()).hexdigest()[:12]
        S.add(rec("message", f"{c or 'firm'}:mail:{mid}", rel, date=d[:10] if d else None, text=clean(f"{m['Subject']} | {body}")[:5000], source=dict(file=rel),
                  attrs=dict(channel="email", sender=str(m["From"]), to=str(m["To"]), subject=str(m["Subject"]), sent_at=d, message_id=m["Message-ID"], in_reply_to=m["In-Reply-To"],
                             attachments=[a.get_filename() for a in m.iter_attachments()], in_firm_inbox=rel.startswith("firm/inbox"))), f)

def read_platform(S):
    amt_cols = ["Net", "net", "Net Sales", "Total", "Amount", "gross", "Gross Sales"]
    for f in sorted(glob.glob(PACK + "/**/*.csv", recursive=True)):
        rel = os.path.relpath(f, PACK)
        if rel.startswith(("starter", "schema", "reference")): continue
        if "/bank/" in rel and rel.startswith(("clients", "worked-examples")): continue  # already in the starter bank lines
        c = where(rel)[0]; folder = rel.split("/")[2] if len(rel.split("/")) > 3 else "firm"
        if "/bank/" in rel: continue
        for n, row in enumerate(csv.DictReader(io.StringIO(read_text(f))), 2):
            a = next((pence(row[k]) for k in amt_cols if k in row and pence(row[k]) is not None), None)
            dcol = next((k for k in row if "date" in k.lower() or k.lower() in ("created", "available_on")), None)
            S.add(rec("platform_row", f"{c}:row:{rel}:{n}", rel, date=(row.get(dcol) or "")[:10] or None, amount_pence=a, text=clean(" ".join(str(v) for v in row.values() if v))[:400],
                      source=dict(file=rel, row=n), attrs=dict(platform=folder, columns=row)), f)

def read_firm(S):
    import zipfile
    f = PACK + "/firm/query-lists/Query lists Nov 2026.xlsx"
    z = zipfile.ZipFile(f); ss = [re.sub(r"<[^>]+>", "", s) for s in re.findall(r"<si>(.*?)</si>", z.read("xl/sharedStrings.xml").decode(), re.S)]
    import html
    rows = []
    for row in re.findall(r"<row[^>]*>(.*?)</row>", z.read("xl/worksheets/sheet1.xml").decode(), re.S):
        out = []
        for m in re.finditer(r"<c ([^>]*)>(.*?)</c>", row, re.S):
            v = re.search(r"<v>(.*?)</v>", m.group(2))
            if v: out.append(html.unescape(ss[int(v.group(1))]) if 't="s"' in m.group(1) else v.group(1))
        rows.append(out)
    names = {"Larkhall Coffee Roasters Ltd": "larkhall", "Hughes Build & Renovate": "hughes", "Helen Carter": "carter", "Marram & Moth Ltd": "marram-moth", "Jordan Lee": "jordan-lee"}
    for n, r in enumerate(rows[1:], 2):
        d, client, by, channel, item, q, status = r[:7]; c = names.get(client, client)
        S.add(rec("query", f"{c}:query:{item}", "firm/query-lists/Query lists Nov 2026.xlsx", client=c, period="firm", date=iso_dmy(d), text=clean(q), source=dict(file="firm/query-lists/Query lists Nov 2026.xlsx", row=n),
                  attrs=dict(item_no=int(item), sent_by=by, channel=channel.lower(), status=status.lower(), as_of="2026-11-30")), f)
    for f in sorted(glob.glob(PACK + "/firm/hmrc-api/*.json")):
        rel = os.path.relpath(f, PACK); name = os.path.basename(f); c = next((x for x in ("larkhall", "hughes", "carter", "marram-moth", "jordan-lee") if x in name), None)
        S.add(rec("document", f"{c or 'firm'}:doc:{rel}", rel, client=c, text=clean(open(f).read())[:6000], source=dict(file=rel), attrs=dict(folder="hmrc-api", amounts_pence=sorted({pence(x.group(1)) for x in MONEY.finditer(open(f).read())}))), f)

def build():
    S = Store(); voice_chat.clear()
    for fn in (read_bank_starter, read_this_week_bank, read_pdfs, read_xml, read_stubs, read_whatsapp, read_voice, read_emails, read_platform, read_firm): fn(S)
    for r in S.r.values():
        if r["client"] is None and r["period"] != "firm": r["client"] = None
    recs = sorted(S.r.values(), key=lambda r: (r["client"] or "", r["kind"], r["date"] or "", r["uid"]))
    return recs, S

def write(recs, S):
    p = os.path.join(OUT, "unified.jsonl")
    with open(p, "w") as f:
        for r in recs: f.write(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n")
    h = hashlib.sha256(open(p, "rb").read()).hexdigest()
    db = os.path.join(OUT, "unified.db")
    if os.path.exists(db): os.remove(db)
    con = sqlite3.connect(db); con.execute("create table records(uid text primary key, kind, client, period, date, amount_pence, text, json)")
    con.executemany("insert into records values(?,?,?,?,?,?,?,?)", [(r["uid"], r["kind"], r["client"], r["period"], r["date"], r["amount_pence"], r["text"], json.dumps(r, ensure_ascii=False)) for r in recs])
    con.execute("create index i1 on records(client, kind, date)"); con.commit()
    by = collections.Counter((r["client"] or "firm", r["kind"]) for r in recs)
    log = dict(records=len(recs), sha256=h, duplicates_removed=dict(S.dups), unreadable_files=dict(S.unread), by_client_kind={f"{a}/{b}": n for (a, b), n in sorted(by.items())},
               by_kind=dict(collections.Counter(r["kind"] for r in recs)), by_period=dict(collections.Counter(r["period"] for r in recs)))
    json.dump(log, open(os.path.join(OUT, "run-log.json"), "w"), indent=1); return log

if __name__ == "__main__":
    recs, S = build(); log = write(recs, S)
    print(json.dumps({k: log[k] for k in ("records", "sha256", "by_kind", "by_period", "duplicates_removed", "unreadable_files")}, indent=1))
    if "--check" in sys.argv:
        _sha.clear(); recs2, S2 = build(); h2 = hashlib.sha256("".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in recs2).encode()).hexdigest()
        print("second run identical:", h2 == log["sha256"], "| records", len(recs2))
