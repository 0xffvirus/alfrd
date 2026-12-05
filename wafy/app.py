"""The chase screen for Tom and Fiona.

    python3 -m wafy.app [--pack pack] [--port 8010]

Standard library only. Every figure on the page comes from `chase.run`;
this file only lays it out, stores the reviewer's decisions and serves the
untouched source file behind each line.
"""
from __future__ import annotations

import argparse
import html
import json
import mimetypes
import os
import sys
import threading
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from . import agents, chase, docs, team, ui

HERE = Path(__file__).resolve().parent
OUT = Path("out")
ROOT = Path("pack")
CLIENT = "jordan-lee"  # ICE.md: this submission covers Jordan Lee only
DECIDED = ("accept", "take on", "decline")  # reviewer actions that close an item
e = html.escape

STATUS = {
    "cleared": ("proved", "Cleared by a document"),
    "accepted": ("proved", "Accepted by reviewer"),
    "answered": ("proposed", "Answered, waiting for Fiona"),
    "proposed": ("proposed", "Firm's records explain it, for Fiona"),
    "unverified": ("ask", "Unverified sender, for Fiona"),
    "conflict": ("error", "Conflict, for Fiona"),
    "needs_fiona": ("ask", "Outside the engagement, for Fiona"),
    "still_open": ("open", "Replied, nothing proved yet"),
    "acknowledged": ("open", "Seen, no answer yet"),
    "open": ("open", "No reply"),
}
GROUPS = [
    ("For Fiona to decide", ("conflict", "needs_fiona", "unverified", "answered", "proposed")),
    ("Still needs an answer", ("still_open", "acknowledged", "open")),
    ("Done", ("cleared", "accepted")),
]


def load_env() -> None:
    """Read .env and demo/.env into the environment without overriding what is already set."""
    for f in (HERE.parent / ".env", HERE.parent / "demo" / ".env"):
        if not f.is_file():
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            k, sep, v = line.strip().partition("=")
            if sep and k and not k.startswith("#") and v.strip():
                os.environ.setdefault(k.strip(), v.strip().strip("'\""))


def brand_css() -> str:
    sys.path.insert(0, str(HERE.parent / "demo"))
    try:
        from recon.assets import styles  # the brand system made before the event
        return styles()
    except Exception:
        return (HERE.parent / "brand" / "tokens.css").read_text(encoding="utf-8")
    finally:
        sys.path.pop(0)


def nav() -> str:
    sys.path.insert(0, str(HERE.parent / "demo"))
    try:
        from recon.assets import nav_brand
        return nav_brand()
    except Exception:
        return "<strong>Wafy</strong>"
    finally:
        sys.path.pop(0)


CSS = """
body{margin:0;background:var(--color-canvas);color:var(--color-text);font-family:var(--font-sans);font-size:15px;line-height:1.45}
a{color:inherit}
.wrap{max-width:1180px;margin:0 auto;padding:20px 16px 80px}
header.top{display:flex;align-items:center;gap:16px;flex-wrap:wrap;margin-bottom:20px}
header.top .sp{flex:1}
.tabs{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 20px}
.tab{padding:8px 14px;border-radius:var(--radius-pill);border:1px solid var(--color-border);text-decoration:none;background:var(--color-surface);font-weight:500}
.tab[aria-current]{background:var(--color-text);color:var(--color-surface);border-color:var(--color-text)}
.tab small{opacity:.7;font-weight:400;margin-left:4px}
h1{font-size:28px;letter-spacing:-.02em;margin:0 0 4px}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.08em;color:var(--color-text-secondary);margin:28px 0 10px}
.lead{color:var(--color-text-secondary);margin:0 0 16px;max-width:70ch}
.grid{display:grid;grid-template-columns:minmax(0,1fr) 360px;gap:24px;align-items:start}
@media(max-width:900px){.grid{grid-template-columns:1fr}}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:0 0 8px}
@media(max-width:600px){.tiles{grid-template-columns:repeat(2,1fr)}}
.tile{background:var(--color-surface);border:1px solid var(--color-border);border-radius:var(--radius-card);padding:12px 14px}
.tile b{display:block;font-size:26px;font-variant-numeric:tabular-nums}
.tile span{color:var(--color-text-secondary);font-size:13px}
.card{background:var(--color-surface);border:1px solid var(--color-border);border-radius:var(--radius-card);padding:14px 16px;margin:0 0 10px}
.card .row{display:flex;gap:12px;align-items:baseline;flex-wrap:wrap}
.card .t{font-weight:600;flex:1;min-width:180px}
.card .amt{font-variant-numeric:tabular-nums;font-weight:600}
.pill{font-size:12px;padding:3px 10px;border-radius:var(--radius-pill);border:1px solid var(--color-border);white-space:nowrap}
.pill.proved{background:var(--color-proved-soft);color:var(--color-proved);border-color:transparent}
.pill.error{background:var(--color-error-soft);color:var(--color-error);border-color:transparent}
.pill.ask{background:var(--color-ask-soft);color:var(--color-ask-strong);border-color:transparent}
.pill.proposed{border-color:var(--color-text)}
.pill.open{background:var(--color-open-soft);color:var(--color-text-secondary);border-color:transparent}
.q{margin:8px 0;color:var(--color-text-secondary)}
.src{font-size:13px;margin:4px 0;display:flex;gap:8px;flex-wrap:wrap}
.src.rec{display:block}.src.rec .tag{display:block}
.src a{text-decoration:underline;text-underline-offset:2px}
.tag{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--color-text-muted);min-width:64px}
.reply{border-left:3px solid var(--color-border);padding:4px 0 4px 12px;margin:8px 0}
.reply.bad{border-color:var(--color-ask)}
.reply q{quotes:none;display:block}
.reply small{color:var(--color-text-secondary)}
.proof{background:var(--color-proved-soft);border-radius:var(--radius-small);padding:8px 12px;margin:8px 0;font-variant-numeric:tabular-nums}
.warn{background:var(--color-error-soft);color:var(--color-error);border-radius:var(--radius-small);padding:8px 12px;margin:8px 0}
.rule{background:var(--color-surface-subtle);border-radius:var(--radius-small);padding:8px 12px;margin:8px 0;font-size:14px}
.agent{border-left:3px solid var(--color-ask);padding:6px 12px;margin:8px 0;font-size:14px}
.agent b{font-size:11px;text-transform:uppercase;letter-spacing:.06em;display:block;color:var(--color-ask)}
.agent small{display:block;color:var(--color-text-secondary);margin-top:2px}
.rule b{font-size:11px;text-transform:uppercase;letter-spacing:.06em;display:block;color:var(--color-text-secondary)}
details summary{cursor:pointer;font-size:13px;color:var(--color-text-secondary);margin-top:6px}
form.inline{display:inline}
button{font:inherit;font-weight:600;padding:8px 16px;border-radius:var(--radius-pill);border:1px solid var(--color-text);background:var(--color-text);color:var(--color-surface);cursor:pointer}
button.ghost{background:transparent;color:var(--color-text)}
.actions{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}
.side{position:sticky;top:16px}
pre.msg{white-space:pre-wrap;font-family:var(--font-sans);background:var(--color-surface-subtle);border-radius:var(--radius-small);padding:12px;margin:8px 0;font-size:14px}
.note{font-size:13px;color:var(--color-text-secondary)}
.flash{background:var(--color-ask-soft);color:var(--color-ask-strong);border-radius:var(--radius-small);padding:10px 14px;margin:0 0 16px}
table.raw{border-collapse:collapse;font-family:var(--font-mono);font-size:12.5px;width:100%}
table.raw td{padding:2px 8px;border-bottom:1px solid var(--color-border);white-space:pre-wrap;vertical-align:top}
table.raw td.n{color:var(--color-text-muted);text-align:right;user-select:none;width:1%}
table.raw tr.hit td{background:var(--color-ask-soft);font-weight:600}
img.doc{max-width:420px;width:100%;border:1px solid var(--color-border);border-radius:var(--radius-small)}
"""


def page(title: str, body: str, extra_css: str = "", wrap: bool = True) -> bytes:
    if not wrap:
        return (f"<!doctype html><html lang='en'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
                f"<title>{e(title)}</title><link rel='icon' href='/brand/logo/favicon.svg'><style>{brand_css()}{extra_css}</style>{body}</html>").encode()
    return (f"<!doctype html><html lang='en'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{e(title)}</title><link rel='icon' href='/brand/logo/favicon.svg'><style>{brand_css()}{CSS}{extra_css}</style><div class='wrap'>{body}</div></html>").encode()


def raw_link(src: dict, text: str = "open source") -> str:
    q = f"file={quote(src['file'])}"
    if "row" in src:
        q += f"&row={src['row']}"
    if "line" in src:
        q += f"&page={src['page']}&line={src['line']}"
    return f"<a href='/raw?{q}' target='src'>{e(text)}</a>"


def decisions() -> dict:
    p = OUT / "decisions.json"
    return json.loads(p.read_text()) if p.exists() else {}


def state(week: bool) -> dict:
    s = chase.run(ROOT, only=CLIENT, with_replies=week)
    agents.run(ROOT, s)
    done = decisions()
    for c in s["clients"]:
        for i in c["items"]:
            d = done.get(i["id"])
            if d and week:
                i["decision"] = d
                if d["action"] in DECIDED:
                    i["status"] = "accepted"
                elif d["action"] != "edit":  # an edit saves the reviewer's note and leaves the item where it is
                    i["status"] = "open"
        count = lambda *st: sum(1 for i in c["items"] if i["status"] in st)
        c["counts"] = {"cleared": count("cleared", "accepted"),
                       "for_reviewer": count("answered", "conflict", "unverified", "proposed", "needs_fiona"),
                       "still_open": count("open", "acknowledged", "still_open"), "total": len(c["items"])}
        sender = next((i["asked"]["by"] for i in c["items"] if i.get("asked")), "Tom").split()[0]
        chase_again = [i for i in c["items"] if i["status"] == "still_open"]
        for i in chase_again:  # the writer asks again about what a reply did not prove
            i["status"] = "acknowledged"
        try:
            agents.write_message(c, sender)
        finally:
            for i in chase_again:
                i["status"] = "still_open"
        kept = [i for i in c["items"] if i.get("route", {}).get("to") == "reviewer" and i.get("decision", {}).get("action") != "ask again"]
        c["counts"]["kept_items"] = len(kept)
        c["counts"]["kept_payments"] = sum(len(i.get("evidence") or []) or 1 for i in kept)
    return s


def item_card(i: dict, week: bool) -> str:
    cls, label = STATUS.get(i["status"], ("open", i["status"].replace("_", " ").capitalize()))
    amt = chase.gbp(Decimal(str(i["amount"]))) if i.get("amount") is not None else ""
    h = [f"<div class='card' id='{e(i['id'])}'><div class='row'><span class='t'>{e(i['title'])}</span>"
         f"<span class='amt'>{amt}</span><span class='pill {cls}'>{label}</span></div>",
         f"<p class='q'>{e(i.get('question') or '')}</p>"]
    asked = (f"asked by {e(i['asked']['by'])} on {i['asked']['on']:%d %b}, {e(i['asked']['channel'].lower())}"
             if i.get("asked") else "a request in the client's reply, not something the firm asked" if i.get("kind") == "request"
             else "found by Wafy: a payment with no document. Not asked yet")
    h.append(f"<div class='src'><span class='tag'>Origin</span><span>{asked}</span></div>")
    if i.get("rule"):
        h.append(f"<div class='src'><span class='tag'>Gap rule</span><span>{e(i['rule'])}: {e(ui.RULES.get(i['rule'], ''))}"
                 + (". Found by Wafy from the raw files." if i.get("found_by_wafy") else "") + "</span></div>")
    ev = i.get("evidence") or []
    show = "".join(f"<div class='src'><span class='tag'>Evidence</span><span>{e(x['label'])}</span>"
                   f"{raw_link(x, x['file'].split('/')[-1] + ', ' + x['where'])}</div>" for x in ev[:3])
    if len(ev) > 3:
        show += "<details><summary>" + f"{len(ev) - 3} more lines</summary>" + "".join(
            f"<div class='src'><span class='tag'>Evidence</span><span>{e(x['label'])}</span>"
            f"{raw_link(x, x['file'].split('/')[-1] + ', ' + x['where'])}</div>" for x in ev[3:]) + "</details>"
    h.append(show)
    rt = i.get("route")
    if rt and rt.get("reason"):
        to = "Fiona, not the client" if rt["to"] == "reviewer" else "the client"
        h.append(f"<div class='agent'><b>Triage agent: ask {to}</b>{e(rt['reason'])}"
                 + (" The agent wanted to skip the client, but the code check found no record to back that, so the client is asked."
                    if rt.get("rejected") else "")
                 + f"<small>Suggested by {e(rt['by'])}. It routes the question only; it cannot clear an item.</small></div>")
        cited = set(rt.get("cites") or [])
        for x in i.get("research", []):
            if not cited or x["id"] in cited:
                h.append(f"<div class='src rec'><span class='tag'>{e(x['kind'].capitalize())}</span><span>{e(x['text'])}</span>"
                         f" {raw_link(x['source'], x['source']['file'].split('/')[-1])}</div>")
    for r in i.get("replies") or []:
        bad = "" if r.get("verified_sender") else " bad"
        who = e(r["who"]) + ("" if r.get("verified_sender") else " (AI assistant, unverified: formal answers must come from the client)"
                             if ui.is_assistant(r) else " (not the client)")
        if r.get("transcribed_by"):
            who += f" · transcribed by {e(r['transcribed_by'])}"
        text = r.get("quote") or r["text"]
        h.append(f"<div class='reply{bad}'><q>“{e(text)}”</q><small>{who}, {e(r['channel'])}, {r['when']:%d %b %H:%M} · "
                 f"{raw_link(r['source'], 'open the message')}"
                 + (f" · <a href='/file?path={quote(r['document']['file'])}' target='src'>open the photo</a>" if r.get("document") else "")
                 + "</small></div>")
    if i.get("proof"):
        p = i["proof"]
        h.append(f"<div class='proof'>Document {e(p['merchant'] or '')} {p['document_date']:%d/%m/%Y}: total {chase.gbp(p['document_total'])} "
                 f"− statement {chase.gbp(p['statement_amount'])} = difference {chase.gbp(p['difference'])}. Checked by code.</div>")
    if i.get("conflict") and i["status"] in ("conflict", "unverified", "needs_fiona"):
        h.append(f"<div class='warn'>{e(i['conflict'])}</div>")
    if i["status"] == "needs_fiona":
        h.append("<div class='warn'>Outside the engagement. Wafy has not accepted this request: Fiona decides.</div>")
    if i.get("bank_supports") or i.get("bank_evidence"):
        h.append(f"<div class='proof'><b>What the bank shows.</b> {e(i.get('bank_supports') or '')} Not booked: Fiona decides.</div>")
        h.append("".join(f"<div class='src'><span class='tag'>Bank</span><span>{e(x.get('label', ''))}</span>"
                         f"{raw_link(x, x['file'].split('/')[-1] + ', ' + x.get('where', ''))}</div>" for x in i.get("bank_evidence") or [] if x.get("file")))
    if i.get("progress"):
        h.append(f"<div class='proof'>{i['progress'].get('matched', 0)} of {i['progress'].get('of', 0)} receipts proved to the penny. Checked by code.</div>")
    for a in i.get("attachments") or []:
        acls, alabel = ui.ATT.get(a.get("status"), ("open", str(a.get("status"))))
        h.append(f"<div class='src'><span class='tag'>Attached</span><span>{e(str(a.get('name', '')))}</span><span class='pill {acls}'>{e(alabel)}</span>"
                 + (raw_link(a["line"], "bank line") if a.get("line") and a["line"].get("file") else "") + "</div>")
    for rule in i.get("rule_notes", []):
        h.append(f"<div class='rule'><b>UK rule to check</b>{e(rule)}</div>")
    if i.get("decision"):
        d = i["decision"]
        h.append(f"<div class='note'>Reviewer decision: {e(d['action'])} at {e(d['at'])} UTC.</div>")
    elif i["status"] == "proposed":
        h.append(f"<div class='actions'><form class='inline' method='post' action='/decide'>"
                 f"<input type='hidden' name='id' value='{e(i['id'])}'><input type='hidden' name='client' value='{e(i['folder'])}'>"
                 "<button name='action' value='accept'>Confirm, no need to ask</button> "
                 "<button class='ghost' name='action' value='ask again'>Ask the client anyway</button></form></div>")
    elif week and i["status"] in ("answered", "conflict", "unverified", "needs_fiona"):
        h.append(f"<div class='actions'><form class='inline' method='post' action='/decide'>"
                 f"<input type='hidden' name='id' value='{e(i['id'])}'><input type='hidden' name='client' value='{e(i['folder'])}'>"
                 + ("<button name='action' value='take on'>Take it on</button> "
                    "<button class='ghost' name='action' value='decline'>Decline</button>"
                    if i["status"] == "needs_fiona" else
                    "<button name='action' value='ask again'>Ask the client to confirm</button> "
                    "<button class='ghost' name='action' value='accept'>Accept anyway</button>"
                    if i["status"] in ("conflict", "unverified") else
                    "<button name='action' value='accept'>Accept the answer</button> "
                    "<button class='ghost' name='action' value='ask again'>Ask the client again</button>")
                 + "</form></div>")
    h.append("</div>")
    return "".join(h)


def full_state() -> dict:
    s = state(True)
    team.attach_calls(s)
    return s


def simple(q: dict, user: dict) -> bytes:
    """The everyday page (wafy/ui.py): your decisions, the one message, and the proof behind a click."""
    s = full_state()
    calls = team.calls_for(s, user)
    title, body = ui.render(s, q.get("client", [None])[0], q.get("msg", [""])[0], team.bar(user, nav(), "chase", len(calls)), raw_link,
                            bool(os.environ.get("WAFY_SEND_WEBHOOK")) and team.can(user, "send"),
                            team.can(user, "decide"), team.call_layer(user, calls))
    return page(title, body, ui.CSS + team.CSS)


def closed_quarter(folder: str) -> dict | None:
    """Quarter-close figures are outside this submission (Chase route only)."""
    return None


def books(q: dict, user: dict) -> bytes:
    s = full_state()
    cur = q.get("client", [s["clients"][0]["folder"]])[0]
    calls = team.calls_for(s, user)
    title, body = team.books_page(s, cur, closed_quarter(cur), raw_link)
    body = (team.bar(user, nav(), "books", len(calls)) + body
            + "<script src='/brand/agent/wafy-presence.js'></script>" + team.call_layer(user, calls))
    return page(title, body, ui.CSS + team.CSS)


def home(q: dict) -> bytes:
    week = q.get("week", ["1"])[0] == "1"
    s = state(week)
    cur = q.get("client", [s["clients"][0]["folder"]])[0]
    c = next((x for x in s["clients"] if x["folder"] == cur), s["clients"][0])
    wk = f"&week={'1' if week else '0'}"
    g = c.get("gap_check") or {}
    tabs = f"<span class='tab' aria-current='page'>Gap check<small>{e(g['summary'])}</small></span>" if g.get("summary") else ""
    n = c["counts"]
    flash = f"<div class='flash'>{e(q['msg'][0])}</div>" if q.get("msg") else ""
    toggle = (f"<a class='tab' href='/detail?client={c['folder']}&week=0'>Show the list before replies</a>" if week else
              f"<a class='tab' aria-current='page' href='/detail?client={c['folder']}&week=1'>Read this week's replies</a>")
    body = [f"<header class='top'>{nav()}<span class='sp'></span><a class='tab' href='/'>Back to the chase screen</a>{toggle}</header>", flash,
            f"<div class='tabs'>{tabs}</div>",
            f"<h1>{e(c['name'])}</h1><p class='lead'>Contact: {e(c['contact'] or 'not on file')}. "
            + (f"{c['replies_read']} new messages read from this-week/{e(c['folder'])}. " if week else "Replies not read yet. ")
            + (f"{c['cover']['with_document']} of {c['cover']['lines']} card and debit lines have a document that matches to the penny."
               if c["cover"]["lines"] else "No card or debit statement was read for this client, so only the query list is tracked.")
            + "</p>",
            f"<div class='tiles'><div class='tile'><b>{n['total']}</b><span>items</span></div>"
            f"<div class='tile'><b>{n['cleared']}</b><span>done</span></div>"
            f"<div class='tile'><b>{n['for_reviewer']}</b><span>for Fiona</span></div>"
            f"<div class='tile'><b>{n['still_open']}</b><span>still open</span></div>"
            f"<div class='tile'><b>{n['kept_payments']}</b><span>payments not sent to the client</span></div></div>",
            "<div class='grid'><div>"]
    for title, statuses in GROUPS:
        group = [i for i in c["items"] if i["status"] in statuses]
        if group:
            body.append(f"<h2>{title} · {len(group)}</h2>" + "".join(item_card(i, week) for i in group))
    if week and c["replies_unlinked"]:
        body.append(f"<h2>Messages Wafy could not link to an item · {len(c['replies_unlinked'])}</h2>")
        for r in c["replies_unlinked"]:
            body.append(f"<div class='card'><div class='reply'><q>“{e(r['text'][:280])}{'…' if len(r['text']) > 280 else ''}”</q>"
                        f"<small>{e(r['who'])}, {e(r['channel'])} · {raw_link(r['source'], 'open the message')}</small></div>"
                        f"<p class='note'>Left for a person to read. Wafy does not act on it.</p></div>")
    target = os.environ.get("WAFY_SEND_WEBHOOK")
    body.append("</div><aside class='side'><div class='card'><h2 style='margin-top:0'>Next message to "
                f"{e((c['contact'] or c['name']).split()[0])}</h2><pre class='msg'>{e(c['message'])}</pre>"
                f"<form method='post' action='/send'><input type='hidden' name='client' value='{e(c['folder'])}'>"
                f"<input type='hidden' name='week' value='{'1' if week else '0'}'>"
                "<button>Send as a test to our own phone</button></form>"
                f"<p class='note'>{len(c['ask_now'])} questions now"
                + (f", {len(c['ask_later'])} smaller ones held for later" if c["ask_later"] else "")
                + (f". Worded by the writer agent ({e(c['message_by'])}); code checked that every amount in it is on an item.</p>"
                   if c["message_by"] != "template" else ". Built from the template, no model used.</p>")
                + "<p class='note'>" + ("Goes to the team's own Telegram through n8n. Never to the client."
                                      if target else "No test channel is set (WAFY_SEND_WEBHOOK). Nothing will be sent.")
                + "</p></div><div class='card'><h2 style='margin-top:0'>How Wafy decides</h2><p class='note'>"
                "An item is done only when a document's total equals the statement line to the penny, checked by code. "
                "What a client says is never enough on its own: it goes to Fiona with the message attached. "
                "Answers from anyone who is not the client are marked unverified.</p></div>"
                "<div class='card'><h2 style='margin-top:0'>The agents</h2><p class='note'>"
                "<b>Finder</b> (code) lists payments with no document. <b>Researcher</b> (code) pulls what the firm already holds: "
                "last quarter's statements, Tom's working papers, the client profile, the chat. <b>Triage</b> (model) decides who to ask: "
                "Fiona once, or the client. <b>Writer</b> (model) words one short message, at most "
                f"{agents.ASK_LIMIT} questions. <b>Checker</b> (code) drops any route without a real record behind it and any message "
                "with a figure that is not on an item. <b>Reader</b> (code) matches replies to the penny.</p></div></aside></div>")
    return page(f"Wafy · {c['name']}", "".join(body))


def bank_json_rows(path: Path) -> list[str] | None:
    """An Open Banking transactions file as one line per transaction, in file order. None for any other JSON."""
    try:
        tx = json.loads(path.read_text(encoding="utf-8"))["Data"]["Transaction"]
        return [" | ".join([t.get("BookingDateTime", "")[:10], t.get("CreditDebitIndicator", ""),
                            f"{t['Amount']['Currency']} {t['Amount']['Amount']}", t.get("TransactionInformation", ""),
                            t.get("TransactionId", "")]) for t in tx]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def raw(q: dict) -> bytes:
    rel = q["file"][0]
    path = (ROOT / rel).resolve()
    if ROOT.resolve() not in path.parents:
        return page("Not found", "<p>Not in the pack.</p>")
    hit = int(q.get("row", q.get("line", ["0"]))[0])
    head = f"<h1 style='font-size:20px'>{e(rel)}</h1><p class='lead'>The untouched file from the pack. <a href='/file?path={quote(rel)}'>Open the original</a></p>"
    suffix = path.suffix.lower()
    if suffix in (".jpg", ".jpeg", ".png"):
        return page(rel, head + f"<img class='doc' src='/file?path={quote(rel)}' alt='source document'>")
    if suffix in (".opus", ".ogg", ".mp3", ".m4a", ".wav"):
        return page(rel, head + f"<audio controls preload='metadata' style='width:100%;max-width:520px' src='/file?path={quote(rel)}'></audio>"
                    "<p class='note'>The client's own voice note, exactly as it arrived. Wafy transcribes this audio and attaches the words "
                    "to the item. Words are never proof on their own.</p>")
    if suffix == ".pdf":
        pages = docs.text_of(path).split("\f")
        lines = pages[int(q.get("page", ["1"])[0]) - 1].splitlines()
    elif suffix == ".xlsx":
        rows = chase.read_xlsx(path)
        lines = [""] * max(n for n, _ in rows)
        for n, cells in rows:
            lines[n - 1] = " | ".join(cells[k] for k in sorted(cells))
    elif suffix == ".json" and (tx := bank_json_rows(path)) is not None:
        lines = tx  # one row per transaction, so row N is the Nth transaction in the file
    else:
        data = path.read_bytes()
        try:
            lines = data.decode("utf-8").splitlines()
        except UnicodeDecodeError:
            lines = data.decode("cp1252", errors="replace").splitlines()
    trs = "".join(f"<tr id='r{n}' class='{'hit' if n == hit else ''}'><td class='n'>{n}</td><td>{e(l)}</td></tr>"
                  for n, l in enumerate(lines, start=1))
    return page(rel, head + f"<table class='raw'>{trs}</table><script>document.getElementById('r{hit}')?.scrollIntoView({{block:'center'}})</script>")


class Handler(BaseHTTPRequestHandler):
    def _send(self, body: bytes, ctype="text/html; charset=utf-8", code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, to: str):
        self.send_response(303)
        self.send_header("Location", to)
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            user = team.who(self.headers.get("Cookie"))
            if u.path == "/login":
                return self._send(page("Wafy · Sign in", team.login_page(q.get("e", [""])[0]), ui.CSS + team.CSS, wrap=False))
            if not user and not u.path.startswith("/brand/"):
                return self._redirect("/login")
            if u.path == "/":
                self._send(simple(q, user))
            elif u.path == "/books":
                self._send(books(q, user))
            elif u.path == "/books.csv":
                s = full_state()
                c = next((x for x in s["clients"] if x["folder"] == q.get("client", [""])[0]), s["clients"][0])
                self._send(team.books_csv(c, closed_quarter(c["folder"])), "text/csv; charset=utf-8")
            elif u.path.startswith("/brand/"):
                brand = (HERE.parent / "brand").resolve()
                path = (brand / u.path[7:]).resolve()
                if brand not in path.parents or not path.is_file():
                    return self._send(b"not found", code=404)
                self._send(path.read_bytes(), mimetypes.guess_type(path.name)[0] or "application/octet-stream")
            elif u.path == "/detail":
                self._send(home(q))
            elif u.path == "/raw":
                self._send(raw(q))
            elif u.path == "/file":
                path = (ROOT / q["path"][0]).resolve()
                if ROOT.resolve() not in path.parents or not path.is_file():
                    return self._send(b"not found", code=404)
                ctype = "audio/ogg" if path.suffix.lower() == ".opus" else mimetypes.guess_type(path.name)[0]
                self._send(path.read_bytes(), ctype or "application/octet-stream")
            elif u.path == "/state.json":
                self._send(json.dumps(state(True), default=str, indent=1).encode(), "application/json")
            else:
                self._send(b"not found", code=404)
        except Exception as err:  # show the error instead of a blank page during the demo
            self._send(page("Error", f"<pre>{e(repr(err))}</pre>"), code=500)

    def do_POST(self):
        form = parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode())
        get = lambda k: form.get(k, [""])[0]
        api = self.headers.get("X-Wafy") == "fetch"
        back = "/detail" if urlparse(self.headers.get("Referer", "")).path == "/detail" else "/"
        if self.path == "/login":
            if not team.check_login(get("member"), get("code")):
                return self._redirect("/login?e=" + quote("That passcode is not right."))
            self.send_response(303)
            self.send_header("Set-Cookie", team.cookie_for(get("member")))
            self.send_header("Location", "/")
            return self.end_headers()
        if self.path == "/logout":
            self.send_response(303)
            self.send_header("Set-Cookie", "wafy_user=; Path=/; Max-Age=0")
            self.send_header("Location", "/login")
            return self.end_headers()
        user = team.who(self.headers.get("Cookie"))
        if not user:
            return self._send(json.dumps({"ok": False, "msg": "Sign in first."}).encode(), "application/json", code=401)
        if self.path == "/call":
            try:
                transcript = json.loads(get("transcript") or "[]")
            except ValueError:
                transcript = []
            known = {i["id"] for c in state(True)["clients"] for i in c["items"]}
            if get("id") not in known or not isinstance(transcript, list):
                return self._send(json.dumps({"ok": False}).encode(), "application/json", code=400)
            team.record_call(user, get("id"), transcript)
            return self._send(json.dumps({"ok": True}).encode(), "application/json")
        if self.path in ("/decide", "/send") and not team.can(user, self.path[1:]):
            return self._send(json.dumps({"ok": False, "msg": "Your role cannot do that."}).encode(), "application/json", code=403)
        if self.path == "/decide":
            d = decisions()
            d[get("id")] = {"action": get("action"), "note": get("note"), "at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")}
            OUT.mkdir(exist_ok=True)
            (OUT / "decisions.json").write_text(json.dumps(d, indent=1))
            if api:
                return self._send(json.dumps({"ok": True}).encode(), "application/json")
            return self._redirect(f"{back}?client={get('client')}#{get('id')}")
        if self.path == "/send":
            week = get("week") != "0"
            c = next(x for x in state(week)["clients"] if x["folder"] == get("client"))
            target = os.environ.get("WAFY_SEND_WEBHOOK")
            if not target:
                ok, msg = False, "Not sent: no test channel is set."
            else:
                payload = json.dumps({"client": c["name"], "to": "team test inbox", "test": True, "text": c["message"]}).encode()
                req = urllib.request.Request(target, payload, {
                    "Content-Type": "application/json", "X-Recon-Secret": os.environ.get("N8N_SECRET", "")})
                try:
                    with urllib.request.urlopen(req, timeout=15) as r:
                        ok, msg = True, f"Sent to our phone at {datetime.now(timezone.utc):%H:%M}. Test only."
                    with (OUT / "sent.log").open("a") as f:
                        f.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "client": c["name"], "text": c["message"]}) + "\n")
                except Exception as err:
                    ok, msg = False, f"Not sent: {err}"
                if ok:  # the voice version, to the same Telegram chat; in the background, it can never fail or delay the text
                    from . import voice
                    threading.Thread(target=voice.send_voice_version, args=(c["name"], c["message"]), daemon=True).start()
            if api:
                return self._send(json.dumps({"ok": ok, "msg": msg}).encode(), "application/json")
            return self._redirect(f"{back}?client={get('client')}&week={'1' if week else '0'}&msg={quote(msg)}")
        self._send(b"not found", code=404)

    def log_message(self, *a):
        pass


def main():
    global ROOT
    ap = argparse.ArgumentParser()
    ap.add_argument("--pack", default="pack")
    ap.add_argument("--port", type=int, default=8010)
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 when hosted")
    a = ap.parse_args()
    ROOT = Path(a.pack)
    load_env()
    threading.Thread(target=lambda: state(True), daemon=True).start()
    print(f"Wafy chase screen: http://127.0.0.1:{a.port}/")
    ThreadingHTTPServer((a.host, a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
