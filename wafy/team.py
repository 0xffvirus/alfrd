"""The firm's side of Wafy: who is signed in, what their role may do, the calls
Wafy places to them, and the books page.

Rules this file keeps:
- A call only records what a person said. It is attached to the item as words,
  never as proof, and it signs nothing off.
- Only the reviewer can sign off. The server checks the role, not the page.
- The voice agent gets exactly three values: the item id, the question, the channel.
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import html
import io
import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from . import chase

e = html.escape
HERE = Path(__file__).resolve().parent
OUT = Path("out")

# The public ElevenLabs agent set up for the voice challenge, and the pinned SDK it is called with.
AGENT_ID = os.environ.get("ELEVENLABS_AGENT_ID", "agent_4001m918tzwnfaj901z2d9t5nkej")
SDK_SRC = "https://cdn.jsdelivr.net/npm/@elevenlabs/client@1.37.1/dist/lib.iife.js"
SDK_INTEGRITY = "sha384-d/8yGQY+hhf9z59egm0ijEXdmzEmcnCAEWHJsAPYDfVAlmU0cI6Ziq0aiMi+Klfh"

MEMBERS = {
    "fiona": {"id": "fiona", "name": "Fiona", "role": "reviewer", "title": "Reviewer",
              "does": "Signs off what Wafy cannot prove."},
    "tom": {"id": "tom", "name": "Tom Harlow", "role": "bookkeeper", "title": "Bookkeeper",
            "does": "Owns the query list and messages clients."},
}
CAN = {"reviewer": {"decide", "send"}, "bookkeeper": {"send"}}


# ---- sign-in -------------------------------------------------------------------------------

def passcode() -> str:
    return os.environ.get("WAFY_PASSCODE", "")


def _sign(member: str) -> str:
    return hmac.new((passcode() or "wafy-demo").encode(), member.encode(), hashlib.sha256).hexdigest()[:24]


def cookie_for(member: str) -> str:
    return f"wafy_user={member}.{_sign(member)}; Path=/; HttpOnly; SameSite=Lax; Max-Age=43200"


def who(cookie_header: str | None) -> dict | None:
    for part in (cookie_header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == "wafy_user":
            member, _, sig = v.partition(".")
            if member in MEMBERS and hmac.compare_digest(sig, _sign(member)):
                return MEMBERS[member]
    return None


def check_login(member: str, code: str) -> bool:
    return member in MEMBERS and (not passcode() or hmac.compare_digest(code, passcode()))


def can(user: dict, action: str) -> bool:
    return action in CAN.get(user["role"], ())


# ---- calls ---------------------------------------------------------------------------------

def call_log() -> dict:
    f = OUT / "calls.json"
    return json.loads(f.read_text()) if f.exists() else {}


def record_call(user: dict, item_id: str, transcript: list) -> dict:
    """Keep what was said on a call. Words only: this never changes an item's status."""
    lines = [{"who": "Wafy" if t.get("who") == "wafy" else user["name"], "text": str(t.get("text", ""))[:600]}
             for t in transcript[:60] if str(t.get("text", "")).strip()]
    said = " ".join(t["text"] for t in lines if t["who"] != "Wafy")
    log = call_log()
    entry = {"by": user["name"], "role": user["title"], "at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
             "said": said, "transcript": lines}
    log.setdefault(item_id, []).append(entry)
    OUT.mkdir(exist_ok=True)
    (OUT / "calls.json").write_text(json.dumps(log, indent=1))
    return entry


def attach_calls(s: dict) -> None:
    log = call_log()
    for c in s["clients"]:
        for i in c["items"]:
            i["calls"] = log.get(i["id"], [])


def _short(text: str, n: int = 110) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + "…"


def _gbp(i: dict) -> str:
    return chase.gbp(Decimal(str(i["amount"]))) if i.get("amount") is not None else ""


def calls_for(s: dict, user: dict) -> list[dict]:
    """The questions Wafy would rather ask this person out loud. One per item, hardest first."""
    out = []
    for c in s["clients"]:
        first = (c["contact"] or c["name"]).split()[0]
        for i in c["items"]:
            if i.get("decision") or any(k["by"] == user["name"] for k in i.get("calls", [])):
                continue
            about = i["title"].rstrip("…") + (f", {_gbp(i)}" if _gbp(i) and _gbp(i) not in i["title"] else "")
            q = None
            if user["role"] == "reviewer" and i["status"] == "conflict" and len(i["replies"]) >= 2:
                a, b = i["replies"][-2:]
                q = (f"For {c['name']}: {about}. I have two different answers. "
                     f"{a['who'].split('<')[0].strip()} said: \"{_short(a.get('quote') or a['text'])}\" "
                     f"and {b['who'].split('<')[0].strip()} said: \"{_short(b.get('quote') or b['text'])}\" "
                     f"Which one do you believe, or should I ask {first} to confirm?")
                why = "Two different answers"
            elif user["role"] == "reviewer" and i["status"] == "unverified" and i["replies"]:
                r = i["replies"][-1]
                q = (f"For {c['name']}: {about}. The only answer came from {r['who'].split('<')[0].strip()}, "
                     f"who is not the client's contact. They said: \"{_short(r.get('quote') or r['text'])}\" "
                     f"Do you want to rely on that, or should I ask {first} to confirm?")
                why = "Answer is not from the client"
            elif (user["role"] == "bookkeeper" and i["origin"] == "found by Wafy" and i["status"] in ("open", "acknowledged")
                  and i.get("route", {}).get("to") != "reviewer"):
                q = (f"For {c['name']}: {about}. I found this on the statements with no paperwork, and it is not on your "
                     f"query list. Do you already know what it is, or should I ask {first}?")
                why = "Not on your query list"
            if q:
                out.append({"id": i["id"], "client": c["name"], "folder": c["folder"], "title": i["title"],
                            "amount": _gbp(i), "why": why, "question": q})
    return out[:3]


# ---- shared chrome -------------------------------------------------------------------------

def bar(user: dict, nav_html: str, active: str, ncalls: int) -> str:
    link = lambda href, label, key: f"<a href='{href}' {'aria-current=page' if key == active else ''}>{label}</a>"
    return (f"<header class='bar'>{nav_html}<nav class='tabs' aria-label='Sections'>{link('/', 'Chase', 'chase')}"
            f"{link('/books', 'Books', 'books')}{link('/detail', 'Audit', 'audit')}</nav><span class='sp'></span>"
            + (f"<button class='ringer' type='button' data-calls><i></i>{ncalls} call{'' if ncalls == 1 else 's'} from Wafy</button>"
               if ncalls else "")
            + f"<span class='me'><span class='av'>{e(user['name'][:1])}</span><span><b>{e(user['name'])}</b>"
              f"<small>{e(user['title'])}</small></span></span>"
              "<form method='post' action='/logout'><button class='ghost out' title='Sign out'>Sign out</button></form></header>")


def call_layer(user: dict, calls: list[dict]) -> str:
    """The incoming call card, the call screen and the script that runs the voice session."""
    cfg = {"calls": calls, "agentId": AGENT_ID, "sdk": SDK_SRC, "integrity": SDK_INTEGRITY, "me": user["name"],
           "after": ("Recorded on the item. You still sign it off yourself." if can(user, "decide")
                     else "Recorded on the item for Fiona. Nothing is signed off by voice.")}
    return (
        "<aside class='ring' hidden aria-live='polite'><div class='ring-top'><span class='rings'><i></i><i></i>"
        "<wafy-presence state='connecting' size='44' label='Wafy is calling'></wafy-presence></span>"
        "<div><small>Wafy is calling you</small><b class='r-title'></b><span class='r-sub'></span></div></div>"
        "<p class='r-why'></p><div class='ring-act'><button type='button' class='answer' data-mode='call'>Answer</button>"
        "<button type='button' class='quiet' data-mode='chat'>Answer in text</button>"
        "<button type='button' class='quiet later'>Later</button></div><small class='r-more'></small></aside>"
        "<div class='callscreen' hidden role='dialog' aria-modal='true' aria-label='Call with Wafy'><div class='cs-in'>"
        "<div class='cs-head'><small class='cs-client'></small><b class='cs-title'></b></div>"
        "<wafy-presence class='cs-p' state='connecting' size='148' label='Wafy'></wafy-presence>"
        "<p class='cs-status' aria-live='polite'>Connecting…</p><p class='cs-q'></p>"
        "<ol class='cs-log' aria-label='What was said'></ol>"
        "<form class='cs-type' hidden><input name='t' autocomplete='off' placeholder='Type your answer' aria-label='Your answer'>"
        "<button>Send</button></form>"
        "<div class='cs-act'><button type='button' class='quiet cs-mute' hidden>Mute</button>"
        "<button type='button' class='hang'>End call</button></div>"
        "<p class='cs-fine'>Wafy is an AI assistant. It only asks. What you say is saved as words on the item, never as proof.</p>"
        "</div></div>"
        f"<script>window.WAFY = {json.dumps(cfg).replace('</', '<\\/')};</script><script>{CALL_JS}</script>")


CSS = """
:root{--ink:var(--color-text)}
.bar .tabs{display:flex;gap:2px;margin-left:10px;padding-left:12px;border-left:1px solid var(--color-border)}
.bar .tabs a{font-size:14px;font-weight:500;text-decoration:none;color:var(--color-text-secondary);padding:7px 12px;border-radius:var(--radius-pill);transition:background var(--dur-hover) var(--ease),color var(--dur-hover) var(--ease)}
.bar .tabs a:hover{background:var(--color-surface-subtle);color:var(--color-text)}
.bar .tabs a[aria-current]{background:var(--color-text);color:var(--color-surface)}
.bar .me{display:flex;align-items:center;gap:9px;font-size:13.5px;line-height:1.2}
.bar .me small{display:block;color:var(--color-text-muted);font-size:12px}
.bar .me .av,.who .av{width:32px;height:32px;border-radius:50%;background:var(--color-text);color:var(--color-surface);display:grid;place-items:center;font-weight:700;font-size:14px;flex:none}
.bar form{margin:0}.bar .out{padding:7px 13px;font-size:13px;font-weight:500}
.ringer{display:inline-flex;align-items:center;gap:8px;background:var(--color-ask);border-color:var(--color-ask);color:var(--color-on-action);padding:8px 14px;font-size:13.5px}
.ringer:hover{background:var(--color-ask-strong)}
.ringer i{width:8px;height:8px;border-radius:38%;background:currentColor;animation:breathe 1.6s ease-in-out infinite}
.readonly{font-size:13.5px;color:var(--color-text-secondary);margin:14px 0 0}
.said figure.call{border-left-color:var(--color-ask)}
.said + .said{margin-top:10px}

.ring{position:fixed;right:24px;bottom:24px;z-index:30;width:min(380px,calc(100vw - 32px));color:var(--color-on-action);
  background:var(--ink) url('/brand/patterns/svg/05-ask-ripple-dark-subtle.svg') center/cover;border-radius:22px;padding:20px;
  box-shadow:0 24px 60px -18px color-mix(in srgb,var(--color-text) 60%,transparent);animation:ringin .7s var(--spring) both;
  --color-text:var(--color-on-action);--color-ask:var(--color-ask-on-dark)}
.ring[hidden],.callscreen[hidden]{display:none}
.ring-top{display:flex;gap:14px;align-items:center}
.ring-top small{display:block;font-size:12px;letter-spacing:.06em;text-transform:uppercase;opacity:.7;margin-bottom:3px}
.ring-top b{display:block;font-size:16.5px;line-height:1.25}.ring-top .r-sub{font-size:13.5px;opacity:.75}
.rings{position:relative;flex:none;width:52px;height:52px;display:grid;place-items:center}
.rings i{position:absolute;inset:0;border-radius:50%;border:1.5px solid var(--color-ask);animation:ripple 2s cubic-bezier(.25,1,.5,1) infinite}
.rings i + i{animation-delay:1s}
.r-why{font-size:13.5px;margin:14px 0 16px;opacity:.85}
.ring-act{display:flex;gap:8px;flex-wrap:wrap}
.ring button,.callscreen button{border-color:transparent}
.ring .answer{background:var(--color-on-action);color:var(--ink);padding:10px 22px}
.ring .answer:hover{background:var(--color-surface-subtle)}
.quiet{background:color-mix(in srgb,var(--color-on-action) 12%,transparent);color:var(--color-on-action);padding:10px 16px;font-weight:500}
.quiet:hover{background:color-mix(in srgb,var(--color-on-action) 20%,transparent);box-shadow:none}
.r-more{display:block;margin-top:12px;font-size:12.5px;opacity:.6}.r-more:empty{display:none}
@keyframes ringin{from{opacity:0;transform:translateY(24px) scale(.96)}to{opacity:1;transform:none}}

.callscreen{position:fixed;inset:0;z-index:40;display:grid;place-items:center;overflow:auto;color:var(--color-on-action);
  background:var(--ink) url('/brand/patterns/svg/05-ask-ripple-hero-dark.svg') center/cover;animation:fade .35s var(--ease) both;
  --color-text:var(--color-on-action);--color-ask:var(--color-ask-on-dark)}
.cs-in{width:min(620px,100%);padding:36px 20px;display:flex;flex-direction:column;align-items:center;text-align:center;gap:6px}
.cs-head small{display:block;font-size:12px;letter-spacing:.08em;text-transform:uppercase;opacity:.65;margin-bottom:6px}
.cs-head b{font-size:22px;letter-spacing:-.01em;line-height:1.25}
.cs-p{margin:22px 0 4px}
.cs-status{font-size:14px;margin:0;opacity:.75;min-height:1.4em}
.cs-q[hidden]{display:none}
.cs-q{font-size:15px;line-height:1.5;margin:14px 0 0;padding:14px 16px;border-radius:14px;text-align:left;background:color-mix(in srgb,var(--color-on-action) 8%,transparent)}
.cs-log{list-style:none;margin:14px 0 0;padding:0;width:100%;display:flex;flex-direction:column;gap:8px;max-height:30vh;overflow:auto}
.cs-log li{max-width:86%;padding:10px 14px;border-radius:16px;font-size:15px;line-height:1.45;text-align:left;animation:rise .45s var(--spring) both;
  background:color-mix(in srgb,var(--color-on-action) 10%,transparent);align-self:flex-start}
.cs-log li.me{align-self:flex-end;background:var(--color-on-action);color:var(--ink)}
.cs-log li.note{align-self:center;background:none;opacity:.7;font-size:13.5px;text-align:center}
.cs-type{display:flex;gap:8px;width:100%;margin-top:12px}.cs-type[hidden]{display:none}
.cs-type input{flex:1;font:inherit;padding:11px 16px;border-radius:var(--radius-pill);border:1px solid color-mix(in srgb,var(--color-on-action) 30%,transparent);background:transparent;color:inherit}
.cs-type input::placeholder{color:color-mix(in srgb,var(--color-on-action) 55%,transparent)}
.cs-type button{background:var(--color-on-action);color:var(--ink)}
.cs-act{display:flex;gap:10px;margin-top:20px}
.hang{background:var(--color-error);color:var(--color-on-action);padding:11px 26px}.hang:hover{background:var(--color-error);filter:brightness(1.1)}
.cs-fine{font-size:12.5px;opacity:.55;margin:18px 0 0;max-width:44ch}

.login{min-height:100vh;display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr)}
.login .art{position:relative;color:var(--color-on-action);background:var(--ink) url('/brand/patterns/svg/01-tick-field-hero-dark.svg') center/cover;
  padding:48px;display:flex;flex-direction:column;justify-content:space-between;overflow:hidden}
.login .art img{height:44px;width:auto;align-self:flex-start}
.login .art h1{font-size:clamp(34px,4.4vw,58px);line-height:1.04;letter-spacing:-.03em;margin:0 0 14px;animation:rise .8s var(--spring) both .1s}
.login .art p{font-size:17px;opacity:.75;max-width:36ch;margin:0;animation:rise .8s var(--spring) both .2s}
.login .art pre{font-family:"Plex Mono",ui-monospace,monospace;font-size:11px;line-height:1.05;margin:0;opacity:.5;align-self:flex-start}
.login .door{display:grid;place-items:center;padding:40px 24px;background:var(--color-canvas)}
.login .door > div{width:min(400px,100%)}
.login h2{font-size:26px;letter-spacing:-.02em;text-transform:none;color:var(--color-text);margin:0 0 6px;font-weight:700}
.login .sub{color:var(--color-text-secondary);margin:0 0 26px}
.who{display:flex;align-items:center;gap:14px;width:100%;text-align:left;background:var(--color-surface);color:var(--color-text);border:1px solid var(--color-border);
  border-radius:18px;padding:16px 18px;margin-bottom:12px;font-weight:400;animation:rise .7s var(--spring) both;animation-delay:calc(var(--i)*80ms + 200ms)}
.who:hover{background:var(--color-surface);border-color:var(--color-text);box-shadow:var(--shadow-card,0 8px 24px -14px rgb(0 0 0/.3));transform:translateY(-1px)}
.who .av{width:42px;height:42px;font-size:17px}
.who b{display:block;font-size:16px}.who small{color:var(--color-text-secondary);font-size:13.5px}
.who .role{margin-left:auto;font-size:11.5px;letter-spacing:.06em;text-transform:uppercase;color:var(--color-text-muted);font-weight:600}
.login label{display:block;font-size:13.5px;font-weight:600;margin:0 0 6px}
.login input[type=password]{width:100%;font:inherit;padding:12px 14px;border-radius:12px;border:1px solid var(--color-border-control);background:var(--color-surface);margin-bottom:20px}
.login .err{color:var(--color-error);font-weight:600;margin:0 0 16px}
.login .fine{font-size:12.5px;color:var(--color-text-muted);margin-top:18px}
@media(max-width:820px){.login{grid-template-columns:1fr}.login .art{padding:28px 24px;min-height:38vh}.login .art pre{display:none}}

.bk-head{position:relative;border-radius:var(--radius-card);overflow:hidden;padding:30px 28px;margin-bottom:24px;color:var(--color-on-action);
  background:var(--ink) url('/brand/patterns/svg/02-ledger-rules-dark-subtle.svg') center/cover}
.bk-head h1{margin:0 0 4px;font-size:30px;letter-spacing:-.02em}.bk-head p{margin:0;opacity:.75}
.pills{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 22px}
.pills a{text-decoration:none;font-size:14px;font-weight:500;padding:8px 14px;border-radius:var(--radius-pill);border:1px solid var(--color-border);background:var(--color-surface)}
.pills a[aria-current]{background:var(--color-text);color:var(--color-surface);border-color:var(--color-text)}
.figs{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}
.fig{background:var(--color-surface);border:1px solid var(--color-border);border-radius:18px;padding:18px;animation:rise .6s var(--spring) both;animation-delay:calc(var(--i)*60ms)}
.fig small{font-size:11.5px;letter-spacing:.07em;text-transform:uppercase;color:var(--color-text-muted);font-weight:600}
.fig b{display:block;font-size:26px;letter-spacing:-.02em;font-variant-numeric:tabular-nums;margin:6px 0 4px}
.fig span{font-size:13.5px;color:var(--color-text-secondary);line-height:1.35;display:block}
.checks{display:grid;gap:8px}
.checks div{display:flex;gap:10px;align-items:baseline;background:var(--color-surface);border:1px solid var(--color-border);border-radius:14px;padding:12px 16px;font-size:14.5px}
.checks div{flex-wrap:wrap}.checks b{flex:none}.checks span{color:var(--color-text-secondary);min-width:0;flex:1 1 240px}.tbl td:nth-child(3){white-space:nowrap}
.kinds{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 12px}
.kinds button{background:var(--color-surface);color:var(--color-text);border:1px solid var(--color-border);padding:7px 14px;font-size:13.5px;font-weight:500}
.kinds button.on{background:var(--color-text);color:var(--color-surface);border-color:var(--color-text)}
.tbl{max-height:70vh}.tbl .st.none{background:none;color:var(--color-text-muted);padding-left:0;font-weight:500}.tbl .st:empty{display:none}
.prov{font-size:12.5px;color:var(--color-text-muted);margin:12px 0 0}
.tools{display:flex;gap:10px;align-items:center;margin:0 0 12px;flex-wrap:wrap}
.tools input{flex:1;min-width:200px;font:inherit;padding:10px 16px;border-radius:var(--radius-pill);border:1px solid var(--color-border-control);background:var(--color-surface)}
.tools a{font-size:14px;font-weight:600}
.tools .n{font-size:13.5px;color:var(--color-text-muted)}
.tbl{background:var(--color-surface);border:1px solid var(--color-border);border-radius:var(--radius-card);overflow:auto}
.tbl table{width:100%;border-collapse:collapse;font-size:14px}
.tbl th{text-align:left;font-size:11.5px;letter-spacing:.07em;text-transform:uppercase;color:var(--color-text-muted);font-weight:600;padding:12px 16px;border-bottom:1px solid var(--color-border);position:sticky;top:0;background:var(--color-surface);cursor:pointer;white-space:nowrap}
.tbl td{padding:11px 16px;border-bottom:1px solid var(--color-border);vertical-align:top}
.tbl tr:last-child td{border-bottom:0}.tbl tbody tr:hover{background:var(--color-surface-subtle)}
.tbl .num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;font-weight:600}
.tbl .st{font-size:12px;font-weight:600;padding:3px 9px;border-radius:var(--radius-pill);white-space:nowrap;background:var(--color-open-soft);color:var(--color-open)}
.tbl .st.ok{background:var(--color-proved-soft);color:var(--color-proved)}.tbl .st.ask{background:var(--color-ask-soft);color:var(--color-ask)}
.tbl .st.err{background:var(--color-error-soft);color:var(--color-error)}
@media(max-width:900px){.bar .tabs{margin-left:0;padding-left:0;border:0}.bar .me span:last-child,.bar .ctx{display:none}.bar{flex-wrap:wrap;gap:8px}
  .ring{right:16px;bottom:16px}}
@media(prefers-reduced-motion:reduce){.rings i,.ringer i{animation:none}}
"""

CALL_JS = r"""
(() => {
  const W = window.WAFY, $ = s => document.querySelector(s);
  const ring = $('.ring'), cs = $('.callscreen'), log = $('.cs-log'), status = $('.cs-status'), P = $('.cs-p');
  if (!ring) return;
  const skipped = () => JSON.parse(sessionStorage.getItem('wafy-later') || '[]');
  const queue = () => W.calls.filter(c => !skipped().includes(c.id));
  let cur = null, conv = null, lines = [], raf = 0, mode = 'listening', live = false, ending = false;

  const show = (force) => {
    const q = force ? W.calls : queue(); cur = q[0];
    if (!cur) { ring.hidden = true; return; }
    $('.r-title').textContent = cur.title + (cur.amount && !cur.title.includes(cur.amount) ? ' · ' + cur.amount : '');
    $('.r-sub').textContent = cur.client; $('.r-why').textContent = cur.why + '. It takes about a minute.';
    $('.r-more').textContent = q.length > 1 ? (q.length - 1) + ' more waiting after this one' : '';
    ring.hidden = false;
  };
  $('.later').addEventListener('click', () => { sessionStorage.setItem('wafy-later', JSON.stringify([...skipped(), cur.id])); ring.hidden = true; setTimeout(show, 400); });
  document.querySelectorAll('[data-calls]').forEach(b => b.addEventListener('click', () => { sessionStorage.removeItem('wafy-later'); show(true); }));

  const say = (who, text) => {
    if (!text) return;
    if (who !== 'note') lines.push({who, text});
    if (who === 'wafy') $('.cs-q').hidden = true;
    const li = document.createElement('li'); li.className = who === 'me' ? 'me' : who === 'note' ? 'note' : ''; li.textContent = text;
    log.append(li); log.scrollTop = log.scrollHeight;
  };
  const setStatus = t => { status.textContent = t; };
  const sdk = () => window.ElevenLabsClient ? Promise.resolve() : new Promise((ok, no) => {
    const s = document.createElement('script'); s.src = W.sdk; s.integrity = W.integrity; s.crossOrigin = 'anonymous';
    s.onload = ok; s.onerror = () => no(new Error('The voice library did not load.')); document.head.append(s);
  });
  const meter = () => {
    if (!conv || !live) return;
    try { P.level = mode === 'speaking' ? conv.getOutputVolume() : conv.getInputVolume(); } catch (e) { /* not ready */ }
    raf = requestAnimationFrame(meter);
  };

  async function start(kind) {
    ring.hidden = true; cs.hidden = false; document.body.style.overflow = 'hidden';
    lines = []; log.replaceChildren(); ending = false; live = false;
    $('.cs-client').textContent = cur.client; $('.cs-title').textContent = cur.title + (cur.amount && !cur.title.includes(cur.amount) ? ' · ' + cur.amount : '');
    $('.cs-q').textContent = cur.question; $('.cs-q').hidden = false; $('.cs-type').hidden = kind !== 'chat'; $('.cs-mute').hidden = kind !== 'call';
    P.state = 'connecting'; setStatus('Connecting…');
    const base = {
      agentId: W.agentId, textOnly: kind === 'chat',
      dynamicVariables: {line_id: cur.id, question: cur.question, channel: kind},
      clientTools: {show_note: () => {}, show_explainer: () => {}},
      onStatusChange: p => { if (p && p.status === 'connected') { live = true; P.state = 'listening'; setStatus(kind === 'chat' ? 'Connected. Type your answer.' : 'Connected'); if (kind === 'call') meter(); } },
      onModeChange: p => { if (!p) return; mode = p.mode; P.state = p.mode === 'speaking' ? 'speaking' : 'listening'; if (kind === 'call') setStatus(p.mode === 'speaking' ? 'Wafy is speaking' : 'Listening'); },
      onMessage: m => { if (m && m.message) { say(m.source === 'user' ? 'me' : 'wafy', m.message); if (kind === 'chat' && m.source !== 'user') P.state = 'listening'; } },
      onAgentToolResponse: r => { if (r && r.tool_name === 'submit_answer') say('note', 'Wafy has your answer.'); },
      onError: err => { say('note', 'Something went wrong: ' + (err && err.message || err)); },
      onDisconnect: () => { if (!ending) finish(); },
    };
    try {
      await sdk();
      const types = kind === 'chat' ? ['websocket'] : ['webrtc', 'websocket'];
      let last;
      for (const t of types) {
        try { conv = await ElevenLabsClient.Conversation.startSession({...base, connectionType: t}); last = null; break; } catch (err) { last = err; }
      }
      if (last) throw last;
    } catch (err) {
      P.state = 'error'; setStatus('The call could not start.');
      say('note', (err && err.name === 'NotAllowedError') ? 'The microphone is blocked. End the call and choose "Answer in text".' : String(err && err.message || err));
    }
  }

  async function finish() {
    if (ending) return; ending = true; live = false; cancelAnimationFrame(raf);
    const c = conv; conv = null;
    if (c) { try { await c.endSession(); } catch (e) { /* already closed */ } }
    const mine = lines.some(l => l.who === 'me');
    if (!mine) { cs.hidden = true; document.body.style.overflow = ''; show(true); return; }
    P.state = 'thinking'; setStatus('Saving what you said…');
    try {
      const r = await fetch('/call', {method: 'POST', headers: {'X-Wafy': 'fetch', 'Content-Type': 'application/x-www-form-urlencoded'},
        body: new URLSearchParams({id: cur.id, transcript: JSON.stringify(lines)})});
      if (!r.ok) throw new Error('not saved');
      P.state = 'recorded'; setStatus(W.after);
      setTimeout(() => { location.href = '/?client=' + cur.folder + '&t=' + Date.now() + '#' + cur.id; }, 1700);
    } catch (e) { P.state = 'error'; setStatus('Not saved. Nothing was recorded.'); ending = false; }
  }

  ring.querySelectorAll('[data-mode]').forEach(b => b.addEventListener('click', () => start(b.dataset.mode)));
  $('.hang').addEventListener('click', finish);
  $('.cs-mute').addEventListener('click', ev => { if (!conv) return; const on = ev.target.textContent === 'Mute'; try { conv.setMicMuted(on); } catch (e) {} ev.target.textContent = on ? 'Unmute' : 'Mute'; });
  $('.cs-type').addEventListener('submit', ev => { ev.preventDefault(); const i = ev.target.t, t = i.value.trim(); if (!t || !conv) return; conv.sendUserMessage(t); say('me', t); i.value = ''; P.state = 'thinking'; });
  addEventListener('pagehide', () => { if (conv) conv.endSession().catch(() => {}); });
  setTimeout(show, 1400);
})();
"""


# ---- pages ---------------------------------------------------------------------------------

def _ascii() -> str:
    f = HERE.parent / "brand" / "ascii" / "banner-sm.braille.txt"
    return e(f.read_text(encoding="utf-8")) if f.exists() else ""


def login_page(error: str = "") -> str:
    people = "".join(
        f"<button class='who' name='member' value='{m['id']}' style='--i:{n}'><span class='av'>{e(m['name'][:1])}</span>"
        f"<span><b>{e(m['name'])}</b><small>{e(m['does'])}</small></span><span class='role'>{e(m['title'])}</span></button>"
        for n, m in enumerate(MEMBERS.values()))
    code = ("<label for='code'>Team passcode</label><input id='code' type='password' name='code' autocomplete='current-password' required>"
            if passcode() else "")
    return ("<div class='login'><section class='art'><img src='/brand/logo/wafy-lockup-en-white.svg' alt='Wafy'>"
            "<div><h1>Prove it,<br>or ask.</h1><p>Wafy closes what a document proves to the penny, and asks the right person about the rest.</p></div>"
            f"<pre aria-hidden='true'>{_ascii()}</pre></section>"
            "<section class='door'><div><h2>Sign in</h2><p class='sub'>Keane &amp; Keith. Choose who you are.</p>"
            + (f"<p class='err' role='alert'>{e(error)}</p>" if error else "")
            + f"<form method='post' action='/login'>{code}{people}</form>"
            "<p class='fine'>Demo sign-in on synthetic data. Each role sees its own calls and can do only what the role allows.</p>"
            "</div></section></div>")


ITEM_STATUS = {"cleared": ("ok", "Matched to the penny"), "accepted": ("ok", "Signed off"), "answered": ("ask", "Answered in words"),
               "proposed": ("ask", "For the reviewer"), "conflict": ("err", "Two answers"), "unverified": ("ask", "Sender not verified"),
               "acknowledged": ("", "Client replied, no document"), "open": ("", "No reply")}


UNIFIED = HERE.parent / "unified" / "data" / "unified.jsonl"
_unified: dict | None = None
CHANNEL = {"email": "Email", "whatsapp": "WhatsApp", "voice-note": "Voice note"}


def unified(folder: str) -> list[dict]:
    """Ammar's unified pack file (unified/unify.py): every bank line and message for a client, with its source.
    Only the open quarter and this week; the worked examples and firm files stay out of a client's books."""
    global _unified
    if _unified is None:
        _unified = {}
        if UNIFIED.exists():
            with UNIFIED.open(encoding="utf-8") as f:
                for line in f:
                    if '"kind": "transaction"' not in line and '"kind": "message"' not in line and '"kind": "document"' not in line:
                        continue
                    r = json.loads(line)
                    if r["client"] and r["period"] in ("open", "this-week"):
                        _unified.setdefault(r["client"], []).append(r)
    return _unified.get(folder, [])


def _src(src: dict) -> dict:
    """A unified source in the shape the source viewer takes: file + row, or file + page + line."""
    if "line" in src and "page" not in src:
        return {"file": src["file"], "row": src["line"]}
    return {k: src[k] for k in ("file", "row", "line", "page") if k in src}


def book_rows(c: dict, closed: dict | None) -> list[dict]:
    """Every figure the platform holds for one client, each with the file and row it came from."""
    rows, known = [], {}
    for i in c["items"]:
        cls, label = ITEM_STATUS[i["status"]]
        src = i["evidence"][0] if i["evidence"] else None
        rows.append({"date": "", "what": i["title"], "kind": "Chase item", "amount": i.get("amount"), "status": label, "cls": cls, "src": src})
        if src and "row" in src:
            known[(src["file"], src["row"])] = (cls, "Chasing: " + label[0].lower() + label[1:])
    closed_rows = []
    for p in (closed or {}).get("payouts", []):
        closed_rows.append((p, p["date"], f"Stripe payout {p['payout_id']}", p["net"]))
    for p in (closed or {}).get("settlements", []):
        closed_rows.append((p, p["due"], f"Market card takings, {p['market_date']}", p["expected"]))
    for p, date, what, amount in closed_rows:
        ok, b = p["status"] == "proved", p.get("bank") or {}
        st = ("ok", "Proved to the penny") if ok else ("ask", "Asked")
        if b.get("file"):
            known[(b["file"], b.get("row"))] = st
    data = unified(c["folder"])
    if not data:  # no unified file on this machine: fall back to what the quarter close found
        for p, date, what, amount in closed_rows:
            ok = p["status"] == "proved"
            rows.append({"date": date, "what": what, "kind": "Bank line", "amount": amount,
                         "status": "Proved to the penny" if ok else "Asked", "cls": "ok" if ok else "ask", "src": p.get("bank")})
        return rows
    for r in data:
        src = _src(r["source"])
        if r["kind"] == "transaction":
            cls, label = known.get((src["file"], src.get("row")), ("none", "On the statement"))
            rows.append({"date": r["date"] or "", "what": r["text"], "kind": "Bank line", "amount": Decimal(r["amount_pence"]) / 100,
                         "status": label, "cls": cls, "src": src})
        elif r["kind"] == "message" and not (r["attrs"]["channel"] == "whatsapp" and r["text"].startswith("Messages and calls are end-to-end")):
            sender = str(r["attrs"].get("sender") or "").split("<")[0].strip()
            rows.append({"date": r["date"] or "", "what": f"{sender}: {_short(r['text'], 150)}", "kind": CHANNEL.get(r["attrs"]["channel"], "Message"),
                         "amount": None, "status": "This week" if r["period"] == "this-week" else "", "cls": "ask" if r["period"] == "this-week" else "none",
                         "src": src})
    return rows


def book_totals(folder: str) -> dict | None:
    """Money in and out over the bank lines, added up in whole pence."""
    data = unified(folder)
    if not data:
        return None
    tx = [r["amount_pence"] for r in data if r["kind"] == "transaction" and r["amount_pence"] is not None]
    return {"lines": len(tx), "in": Decimal(sum(a for a in tx if a > 0)) / 100, "out": Decimal(-sum(a for a in tx if a < 0)) / 100,
            "messages": sum(r["kind"] == "message" for r in data), "documents": sum(r["kind"] == "document" for r in data),
            "unread": sum(r["kind"] == "document" and bool(r["attrs"].get("unreadable")) for r in data)}


def _money(x) -> str:
    if x in (None, ""):
        return ""
    d = Decimal(str(x))
    return ("−" if d < 0 else "") + chase.gbp(abs(d))


def books_page(s: dict, cur: str | None, closed: dict | None, raw_link) -> tuple[str, str]:
    c = next((x for x in s["clients"] if x["folder"] == cur), s["clients"][0])
    rows = book_rows(c, closed)
    h = [f"<div class='bk-head'><h1>{e(c['name'])}</h1><p>{e(closed['period']['label']) if closed else 'Everything Wafy holds for this client'}"
         " · every figure opens the row it came from</p></div>",
         "<nav class='pills' aria-label='Clients'>" + "".join(
             f"<a href='/books?client={x['folder']}' {'aria-current=page' if x is c else ''}>{e(x['name'])}</a>" for x in s["clients"]) + "</nav>"]
    if closed:
        h.append("<h2>Figures for the return, added up in code</h2><div class='figs'>" + "".join(
            f"<div class='fig' style='--i:{n}'><small>{e(f['box'])}</small><b>{_money(f['amount'])}</b><span>{e(f['label'])}</span></div>"
            for n, f in enumerate(closed["figures"])) + "</div>")
        cov = closed["coverage"]
        h.append("<h2>Checks</h2><div class='checks'>" + "".join(
            f"<div><b class='{'proved' if k['ok'] else 'bad'}'>{'✓' if k['ok'] else '✕'}</b><b>{e(k['name'])}</b><span>{e(k['detail'])}</span></div>"
            for k in closed["checks"])
            + f"<div><b>·</b><b>Bank lines</b><span>{cov['bank_lines']} read: {cov['proved']} proved ({_money(cov['proved_amount'])}), "
              f"{cov['asked']} asked ({_money(cov['asked_amount'])}), {cov['not_covered']} not covered yet.</span></div></div>")
    t = book_totals(c["folder"])
    if t:
        h.append("<h2>In the bank, September to this week</h2><div class='figs'>"
                 f"<div class='fig' style='--i:0'><small>Money in</small><b>{_money(t['in'])}</b><span>across {t['lines']} bank lines</span></div>"
                 f"<div class='fig' style='--i:1'><small>Money out</small><b>{_money(t['out'])}</b><span>added up in whole pence</span></div>"
                 f"<div class='fig' style='--i:2'><small>Messages</small><b>{t['messages']}</b><span>emails, WhatsApp and voice notes</span></div>"
                 f"<div class='fig' style='--i:3'><small>Documents</small><b>{t['documents']}</b><span>{t['unread']} are photos or sheets read separately by Wafy</span></div></div>")
    kinds = list(dict.fromkeys(r["kind"] for r in rows))
    h.append("<h2>Ledger</h2><div class='kinds' role='group' aria-label='Show'><button type='button' class='on' data-k=''>All</button>"
             + "".join(f"<button type='button' data-k='{e(k)}'>{e(k)}</button>" for k in kinds) + "</div>"
             "<div class='tools'><input type='search' placeholder='Search payee, amount or status' aria-label='Search the ledger'>"
             f"<span class='n'></span><a href='/books.csv?client={c['folder']}'>Download CSV</a></div>"
             "<div class='tbl'><table><thead><tr><th>Date</th><th>What</th><th>Kind</th><th class='num'>Amount</th><th>Status</th><th>Source</th></tr></thead><tbody>"
             + "".join(
                 f"<tr data-k='{e(r['kind'])}'><td>{e(str(r['date']))}</td><td>{e(r['what'])}</td><td>{e(r['kind'])}</td><td class='num'>{_money(r['amount'])}</td>"
                 f"<td><span class='st {r['cls']}'>{e(r['status'])}</span></td><td>{raw_link(r['src'], 'Open') if r['src'] else ''}</td></tr>"
                 for r in rows) + "</tbody></table></div>"
             + ("<p class='prov'>Bank lines and messages come from the team's unified pack file (unified/unify.py, by Ammar): one record per line, "
                "rebuilt identically on every run. Matching and statuses are Wafy's.</p>" if t else ""))
    h.append("""<script>(() => {
  const q = document.querySelector('.tools input'), rows = [...document.querySelectorAll('.tbl tbody tr')], n = document.querySelector('.tools .n');
  let kind = '';
  const run = () => { const t = q.value.trim().toLowerCase(); let k = 0; rows.forEach(r => { const on = (!kind || r.dataset.k === kind) && (!t || r.textContent.toLowerCase().includes(t)); r.hidden = !on; k += on; }); n.textContent = k + ' of ' + rows.length + ' rows'; };
  q.addEventListener('input', run); run();
  document.querySelectorAll('.kinds button').forEach(b => b.addEventListener('click', () => { kind = b.dataset.k; document.querySelectorAll('.kinds button').forEach(x => x.classList.toggle('on', x === b)); run(); }));
  document.querySelectorAll('.tbl th').forEach((th, i) => th.addEventListener('click', () => {
    const dir = th.dataset.dir = th.dataset.dir === 'a' ? 'd' : 'a', num = th.classList.contains('num');
    const key = r => { const t = r.children[i].textContent.trim(); return num ? parseFloat(t.replace(/[^0-9.-]/g, '')) || 0 : t.toLowerCase(); };
    rows.sort((a, b) => (key(a) > key(b) ? 1 : key(a) < key(b) ? -1 : 0) * (dir === 'a' ? 1 : -1)).forEach(r => r.parentNode.append(r));
  }));
})();</script>""")
    return f"Wafy · Books · {c['name']}", "".join(h)


def books_csv(c: dict, closed: dict | None) -> bytes:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["date", "what", "kind", "amount", "status", "source_file", "source_row"])
    for r in book_rows(c, closed):
        src = r["src"] or {}
        w.writerow([r["date"], r["what"], r["kind"], r["amount"] if r["amount"] is not None else "", r["status"], src.get("file", ""), src.get("row", "")])
    return out.getvalue().encode("utf-8")
