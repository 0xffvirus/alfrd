# DEVIN.md: what Devin did

How we used it: one prompt file per ticket, run inside the repo on a side branch with `devin -p --permission-mode smart`. Devin commits and never pushes. A teammate reads its report, runs the tests, and pushes.

| # | Ticket | What Devin wrote | Test | Reviewed by |
|---|---|---|---|---|
| 1 | Read the attachments of an `.eml` (the assistant's email carries 14 PDFs) | `docs.read_eml_documents` in `wafy/docs.py` | `wafy/tests/test_readers_jordan.py` | Ammar |
| 2 | Read Jordan's invoice register `Invoices 2025-26.xlsx` | `readers.read_invoice_register` and the xlsx helpers in `wafy/readers.py` | `wafy/tests/test_readers_jordan.py` | Ammar |

Both tickets landed in one commit in the hackathon repo: "Readers for .eml attachments and Invoices xlsx (Devin), reviewed and tested by Ammar".
