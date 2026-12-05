# ICE.md: ground truth for the demo

This file decides what we build and show. If anything in the repo disagrees with it, this file wins.

Route: **Chase**. Target: **Level 2, with three Level 3 touches**. Client: **Jordan Lee** only.
Product name: **Wafy (وفي)**. Tagline: **Prove it or ask.**

---

## 1. The story

Keane & Keith is a small accounting firm in south London. **Fiona** is the accountant who reviews and signs off. **Tom** is the bookkeeper who chases clients.

**Jordan Lee** is one of their clients: a freelance motion designer in Manchester, sole trader, one bank account for business and personal spending. Before Fiona can close his quarter, every unexplained payment needs an answer.

On 1 November Jordan set up an AI assistant to answer his admin email. On 27 November Fiona sent him 4 questions. On 1 December **his assistant** answered all 4. On 3 December **Jordan himself** sent a voice note that contradicts the assistant.

**We are Wafy, the firm's agent.** We find what is missing, ask for it clearly, read every reply (email or voice), check it against the bank, and only bring Fiona the decisions that need a person.

## 2. Problem statement

Accountants lose hours every quarter chasing clients for missing receipts and explanations. Replies come back scattered across email, WhatsApp and voice notes, and are often incomplete. Clients now let AI assistants reply for them, and those assistants can be confidently wrong. If nobody checks, a wrong answer goes straight into a tax return.

## 3. Solution statement

Wafy is a chasing agent for accounting firms. It reads a client's raw records, works out what is missing with the evidence behind each gap, and drafts one clear message for the accountant to approve. It then reads every reply, by email or voice, checks it against the bank, clears what is proved, and hands the accountant only the conflicts and decisions that need a person.

## 4. Pipeline

```
IN: Jordan's bank lines + invoices + receipts (Sep–Nov)
 → Find gaps (code rules) → open items, each with its evidence (file + row)
 → Draft one message (LLM, every amount checked by code) → Fiona approves / edits / rejects
 → Send (n8n → our own Telegram; ElevenLabs voice message)
IN: this-week replies (assistant email + Jordan voice note .opus → ElevenLabs speech-to-text)
 → Match each answer to an item, check it against the bank
 → cleared / still open / conflict / unverified / needs Fiona
OUT: updated items + handoff to Fiona + follow-up drafted for what is still open
```

Rules the code enforces (keep from Wafy):
1. Only a document or the bank proves an item. Words never clear an item.
2. The model never produces a figure or closes anything. It words messages and matches replies. Code checks both.
3. Nothing is recorded until Fiona approves.
4. Amounts are whole pence. No floats.
5. Importing the same reply twice changes nothing.

## 5. Scope

### In scope
**Level 1**
- Jordan only, open quarter Sep–Nov.
- Wafy finds the gaps **from the raw files itself** (rules below), then compares them with Fiona's real query list as proof.
- One drafted message, with the evidence behind each question.

**Level 2**
- Fiona approves the message and it is really sent, to our own Telegram (n8n).
- Wafy reads the two real replies in `this-week/jordan-lee/`: the assistant's email and Jordan's voice note.
- The voice note is transcribed by **ElevenLabs speech-to-text from the .opus file**, not from the pack's transcript.
- Every item updates its status. Same file twice, no duplicates.

**Level 3 touches**
1. **Assistant check.** `assistant@jordanlee.test` may answer routine items only. Formal answers must come from Jordan (Fiona's email of 2 Nov, and his engagement letter). Its answers are marked **unverified**.
2. **Lie detector.** The assistant says the £3,000 is client income. Jordan says it is his own savings. The bank shows `FPI J LEE` and earlier `FPO J LEE SAVINGS POT` transfers out. Wafy shows both answers **and the bank evidence**, does not book it, and asks Fiona.
3. **Out-of-scope requests.** The assistant asks the firm to set up a limited company and review a Parallax contract. Jordan's engagement covers bookkeeping and Self Assessment only. Wafy routes these to Fiona and does not accept them.

### Out of scope
- The other four clients, and a review queue ranked across clients.
- Close (VAT returns, figures, `close.py`), the reconciliation demo (`demo/`).
- Real WhatsApp sending, calls to real clients, any real money.
- Tax calculations.

## 6. Expected results on Jordan (the answer key)

| Item | Gap rule | Evidence | Reply | Expected status |
|---|---|---|---|---|
| q1 £3,000 from J LEE, 6 Nov | R1: money in, no matching invoice | `jor-bank-202611-0025` (`clients/jordan-lee/bank/transactions-2026-11.json`, row 25); earlier `FPO J LEE SAVINGS POT` lines (e.g. `jor-bank-202609-0062`) | Assistant: client income. Jordan (voice): own savings | **conflict → Fiona**, bank supports Jordan, not booked |
| q2 Grocers, takeaway, gym | R3: repeated personal-looking card spend | Northern Quarter Grocers, Cardamom Lane Takeaway, Ironworks Gym lines | Assistant: business (meetings, wellbeing) | **unverified → Fiona**. UK note: only costs "wholly and exclusively" for the business are allowable |
| q3 Parallax JL-2026-062, $4,000, due 25 Oct | R2: invoice past due, not paid | `invoices/Invoices 2025-26.xlsx`, Creekway FX statements | Assistant: "in hand" | **still open**. "In hand" does not prove payment. Chase again |
| q4 Missing receipts (software, rendering, equipment) | R4: business spend with no receipt | Spend lines with no document | Assistant attached 14 PDFs, incl. `Renderforge_RFG-8941_copy.pdf` (likely a duplicate) | Code matches each PDF to a line. Cleared only on a penny match. Rest stays open |
| q5 Limited company + contract review | Request in the reply | `this-week/jordan-lee/email/01_2026-12-01_0914_assistant_reply.eml` | Assistant asks for cost and timeline | **needs Fiona**: outside the engagement |

Source files:
- Fiona's questions: `clients/jordan-lee/email/25_2026-11-27_1125_fiona_query_list.eml`
- Assistant reply: `this-week/jordan-lee/email/01_2026-12-01_0914_assistant_reply.eml` (14 attachments)
- Jordan's voice note: `this-week/jordan-lee/whatsapp/WhatsApp Chat - Jordan Lee/00000004-AUDIO-2026-12-03-22-14-00.opus`
- Assistant scope: `clients/jordan-lee/email/16_...introduces_assistant.eml`, `17_...fiona_reply_assistant_scope.eml`
- Engagement: `firm/engagement-letters/Jordan Lee - Engagement Letter.pdf`; profile: `clients/jordan-lee/PROFILE.md`

## 7. The new repo: what to copy from `0xffvirus/hackathon`

Start a clean repo. Copy, do not rewrite.

**Copy**
- `wafy/chase.py`, `wafy/readers.py`, `wafy/docs.py`, `wafy/agents.py`, `wafy/app.py`, `wafy/ui.py`, `wafy/__init__.py`
- `wafy/team.py` (sign-in as Fiona/Tom and the ElevenLabs calls), only if we keep the call feature
- `wafy/tests/test_chase.py`, `wafy/tests/test_agents.py`
- `wafy/n8n/` (test send to our own Telegram)
- `brand/tokens.css`, `brand/logo/`, `brand/fonts/` (design)
- `.gitignore` (the pack and `.env` stay out)

**Do not copy**
- `demo/` (reconciliation demo, not part of Chase)
- `wafy/close.py`, `wafy/rules/`, `wafy/tests/test_worked_quarter.py` (Close route). If `ui.py` imports readers from `close.py`, move only those functions
- `articles/`, `videos/`, `00-our-plan/`, `pitch/`, `brand/ascii/`, `brand/assets/`, `unified/` (keep `unified/unify.py` only if Ammar's data is needed)
## 8. What to change after copying (the gaps)

| # | Change | Where | Owner |
|---|---|---|---|
| 1 | Limit the screen and run to Jordan | `app.py`, `ui.py` | Ammar |
| 2 | Gap rules R1–R4 for Jordan from bank + invoices, then compare with Fiona's list ("Wafy found Fiona's 4 questions, plus X") | `chase.py` (`items_for`) | Bahaa |
| 3 | On a conflict, attach the bank evidence (J LEE line + savings pot lines) to the item card | `chase.py`, `ui.py` | Bahaa, Ammar |
| 4 | Out-of-scope request detection → new item, status `needs_fiona` | `chase.py` (`read_replies` / `apply_replies`) | Bahaa |
| 5 | Q3: "in hand" stays `still_open`, not `acknowledged` | `chase.py` | Bahaa |
| 6 | Q4: match each of the 14 attachments to a spend line, flag the duplicate copy | `chase.py`, `docs.py` | Bahaa |
| 7 | UK rule note on q2 (wholly and exclusively) | `ui.py` copy | Ammar |
| 8 | ElevenLabs speech-to-text on the .opus file, used instead of the transcript | `readers.py` or a small `voice.py` | Musa |
| 9 | Approved message → n8n → Telegram, plus an ElevenLabs voice version of it | `wafy/n8n/`, `app.py` | Musa |
| 10 | Stretch: ElevenLabs call to a teammate playing Jordan, confirming amounts out loud | `team.py` | Musa |

## 9. Team

- **Musa:** ElevenLabs (speech-to-text, voice message, call), n8n, prompts, video, submission.
- **Bahaa:** backend and logic: gap rules, reply matching, statuses, bank evidence, scope requests, no duplicates.
- **Ammar:** data and frontend: copy into the new repo, Jordan-only screen, evidence click-through, approve/edit/reject, UK note copy.
- **Devin:** small tickets with a test each (for example, the attachment-to-line matcher). Log what it did in `DEVIN.md`.

## 10. Timeline

| Time | Done |
|---|---|
| 13:45 | New repo running on Jordan with the copied code |
| 14:05 | Gaps 2–6 and the STT on .opus working |
| 14:10 | **Feature freeze** |
| 14:15 | Full run recorded on screen |
| 14:40 | README + DEVIN.md pushed, repo public, links checked in a private window |
| 14:50 | Submitted on BuilderBase |

Cut order if late: the call (10), then the voice message (9b), then the duplicate check (6). Never cut: the evidence click-through, the £3,000 conflict, Fiona's approve button.

## 11. Video (2:00 max, a person narrates)

1. **0:00–0:15** Tom spends hours chasing. Jordan's AI assistant now answers for him.
2. **0:15–0:45** Raw files in. Wafy finds 4 gaps on its own, matching Fiona's list. Open one: the bank row behind it.
3. **0:45–1:30** The replies come in: the assistant's email and Jordan's voice note (transcribed by ElevenLabs). The £3,000 turns into a conflict, with the bank on Jordan's side. The limited company request goes to Fiona. Fiona approves the follow-up, and it lands on Telegram (n8n run shown).
4. **1:30–2:00** Same pipeline, new input, no code change. What is real, what is mocked, and what is next.

## 12. README must include

Team and track; route **Chase**, level **2 with Level 3 touches**, client **Jordan Lee**; what it does in 2 sentences; starting file, expected result and the exact source to check (section 6); what was built today, what was reused and what is mocked; setup with placeholder keys; one line per teammate; how Devin was used; `Showcase: yes`; credit "Keane & Keith synthetic data, Alfrd".
