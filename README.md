<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="brand/logo/wafy-lockup-white.svg">
    <img src="brand/logo/wafy-lockup.svg" alt="Wafy (وفي)" width="360">
  </picture>
</p>

<h3 align="center">Prove it or ask.</h3>

**Wafy (وفي)** is a chasing agent for accounting firms. It reads a client's raw records, works out what is missing with the evidence behind each gap, and drafts one message for the accountant to approve. It then reads every reply, by email or voice, checks it against the bank, clears what is proved, and hands the accountant only the conflicts and decisions that need a person.

| | |
|---|---|
| Event | ALFRD Hackathon, London, 5 December 2026 |
| Track | Alfrd x Cognition "Agents in the Middle", with the ElevenLabs and n8n challenges |
| Route | **Chase** |
| Level | **2, with three Level 3 touches** |
| Client | **Jordan Lee** only |
| Showcase | yes |

## What to check

Start from Jordan's raw files in the pack: `clients/jordan-lee/` (bank, invoices, receipts, email) and the two replies in `this-week/jordan-lee/`. Run the app and compare the screen with this table. `ICE.md` holds the full answer key (section 6).

| Item | Expected result | Source to check |
|---|---|---|
| q1 £3,000 from J LEE, 6 Nov | **Conflict, for Fiona.** The assistant says client income, Jordan's voice note says his own savings. The bank supports Jordan. Not booked. | `clients/jordan-lee/bank/transactions-2026-11.json` row 25 (`jor-bank-202611-0025`), and the earlier `FPO J LEE SAVINGS POT` lines |
| q2 Grocers, takeaway, gym | **Unverified, for Fiona.** The answer came from the AI assistant, and only costs "wholly and exclusively" for the business are allowable. | The card lines for Northern Quarter Grocers, Cardamom Lane Takeaway, Ironworks Gym |
| q3 Parallax JL-2026-062, $4,000 | **Still open.** "In hand" does not prove payment. | `clients/jordan-lee/invoices/Invoices 2025-26.xlsx` |
| q4 Missing receipts | **Still open, 8 of 10 receipts proved.** Each of the 14 attached PDFs is matched to a bank line by code and counts only on a penny match. Six are duplicates of receipts the firm already holds, including `Renderforge_RFG-8941_copy.pdf`. Two USD lines still have no receipt. | `this-week/jordan-lee/email/01_2026-12-01_0914_assistant_reply.eml` |
| q5 Limited company and contract review | **Needs Fiona.** Outside the engagement. Wafy does not accept it. | The same email, and `firm/engagement-letters/Jordan Lee - Engagement Letter.pdf` |

Wafy finds the gaps from the raw files with four code rules (R1 money in with no invoice, R2 invoice past due, R3 personal-looking card spend, R4 spend with no receipt). It then compares them with Fiona's real query list, `clients/jordan-lee/email/25_2026-11-27_1125_fiona_query_list.eml`.

## Rules the code enforces

1. Only a document or the bank proves an item. Words never clear an item.
2. The model never produces a figure or closes anything. It words messages and matches replies. Code checks both.
3. Nothing is recorded until Fiona approves.
4. Amounts are whole pence. No floats.
5. Importing the same reply twice changes nothing.

## Pipeline

```
IN: Jordan's bank lines + invoices + receipts (Sep–Nov)
 → Find gaps (code rules) → open items, each with its evidence (file + row)
 → Draft one message (LLM, every amount checked by code) → Fiona approves / edits / rejects
 → Send (n8n → our own Telegram, plus an ElevenLabs voice version)
IN: this week's replies (assistant email + Jordan's voice note .opus → ElevenLabs speech-to-text)
 → Match each answer to an item, check it against the bank
 → cleared / still open / conflict / unverified / needs Fiona
OUT: updated items + handoff to Fiona + follow-up drafted for what is still open
```

## Setup

Needs Python 3.13, `pdftotext` (poppler) and `tesseract`. The app itself uses the standard library only.

```bash
# 1. Put the unzipped Keane & Keith pack in ./pack (it is not in this repo)
# 2. Keys
cp .env.example .env        # then fill in the placeholders
# 3. Run
python3 -m wafy.app --port 8010
# 4. Tests (no network, no keys)
python3 -m unittest wafy.tests.test_chase wafy.tests.test_jordan wafy.tests.test_agents \
  wafy.tests.test_team wafy.tests.test_readers_jordan wafy.tests.test_voice
```

Sign in as Fiona (reviewer, signs off) or Tom (bookkeeper, sends) with the passcode in `WAFY_PASSCODE`. To send the approved message, start n8n and run `wafy/n8n/install.sh`; it prints the webhook to put in `WAFY_SEND_WEBHOOK`. Optional: `python3 unified/unify.py` (needs `pymupdf`) builds the one-file copy of the pack that the Books page reads.

## What is real, reused and mocked

**Built today (5 December)**
- Everything in `wafy/`: the gap rules, reply matching and statuses (`chase.py`), the file readers (`readers.py`, `docs.py`), the triage and writer agents (`agents.py`), the screen (`app.py`, `ui.py`), sign-in and calls (`team.py`), voice (`voice.py`), and the tests.
- The n8n workflow in `wafy/n8n/` and `unified/unify.py`.

**Reused from before the event**
- The Wafy brand: `brand/tokens.css`, logo, fonts, patterns and `brand/agent/wafy-presence.js`.

**Real**
- The gaps, statuses, bank evidence and receipt matches are computed by code from the pack's raw files.
- The voice note is transcribed by ElevenLabs speech-to-text from the `.opus` file, not read from the pack's transcript. The result is cached in `out/.cache`.
- The approved message goes through n8n to Telegram, with an ElevenLabs voice version.

**Mocked or limited**
- Messages go to the team's own Telegram chat only. No real client is messaged, and there is no real WhatsApp sending.
- Jordan Lee only. The other four clients, the Close route and tax calculations are out of scope.
- Without `ELEVENLABS_API_KEY`, the voice note falls back to the pack's transcript, and the screen says so.
- Decisions are stored in JSON files in `out/`, not a database.

## Team

- **Musa**: ElevenLabs (speech-to-text, voice message, call), n8n, prompts, video, submission.
- **Bahaa**: backend and logic: gap rules, reply matching, statuses, bank evidence, scope requests, no duplicates.
- **Ammar**: data and frontend: readers, the review cards, evidence click-through, approve / edit / reject, the UK rule note.

## How Devin was used

Devin took small tickets with a test each, on a branch, with no push rights. A teammate reviewed and ran the tests before merging. The log is in [`DEVIN.md`](DEVIN.md).

## Credit

Keane & Keith synthetic data, Alfrd. The pack is licensed CC BY 4.0 and is not included in this repo.
