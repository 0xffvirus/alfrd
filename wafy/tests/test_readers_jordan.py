"""Readers added for Jordan Lee: .eml PDF attachments and the xlsx invoice register.

Run: python3 -m unittest wafy.tests.test_readers_jordan
"""
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from wafy import chase, docs, readers

PACK = Path("pack")
EML = PACK / "this-week" / "jordan-lee" / "email" / "01_2026-12-01_0914_assistant_reply.eml"
XLSX = PACK / "clients" / "jordan-lee" / "invoices" / "Invoices 2025-26.xlsx"


@unittest.skipUnless(EML.exists() and XLSX.exists(), "the pack is not downloaded")
class EmlAttachments(unittest.TestCase):
    def test_reads_all_fourteen_pdfs(self):
        records, skipped = docs.read_eml_documents(EML, PACK)
        self.assertEqual(len(records), 14)
        # how many have a text layer depends on the machine; a blank one is warned about, never dropped
        blank = {r["attachment"] for r in records if not r["text"].strip()}
        self.assertEqual({x["attachment"] for x in skipped}, blank)
        self.assertEqual(len({r["sha1"] for r in records}), 14)
        for r in records:
            self.assertEqual(r["file"], "this-week/jordan-lee/email/01_2026-12-01_0914_assistant_reply.eml")
            self.assertTrue(r["attachment"], r)
            self.assertEqual(r["sender"], "client_assistant")
            self.assertEqual(r["kind"], "pdf")
            self.assertIsInstance(r["total"], (Decimal, type(None)))
            self.assertNotIsInstance(r["total"], float)

    def test_importing_twice_gives_the_same_records(self):
        first, warn1 = docs.read_eml_documents(EML, PACK)
        second, warn2 = docs.read_eml_documents(EML, PACK)
        self.assertEqual(first, second)
        self.assertEqual(warn1, warn2)

    def test_assistant_documents_are_unverified_replies(self):
        c = next(x for x in chase.run(PACK)["clients"] if x["folder"] == "jordan-lee")
        attached = [r for r in c["replies_unlinked"] + [x for i in c["items"] for x in i["replies"]]
                    if r.get("document", {}).get("attachment")]
        self.assertEqual(len(attached), 14)
        for r in attached:
            self.assertFalse(r["verified_sender"])
            self.assertTrue(r["document"]["file"].endswith(".eml"))


@unittest.skipUnless(EML.exists() and XLSX.exists(), "the pack is not downloaded")
class InvoiceRegister(unittest.TestCase):
    def test_sniffed_by_content_not_name(self):
        self.assertEqual(readers.sniff(XLSX), "invoice_register")

    def test_one_record_per_invoice_row(self):
        records = readers.read_invoice_register(XLSX, PACK, "jor")
        self.assertEqual(len(records), 137)  # JL-2025-001 .. JL-2026-084, totals rows skipped
        r = next(r for r in records if r["number"] == "JL-2026-062")
        self.assertEqual(r["client"], "Parallax Studio Inc.")
        self.assertEqual(r["date"], date(2026, 9, 25))
        self.assertEqual(r["currency"], "USD")
        self.assertEqual(r["amount"], Decimal("4000"))
        self.assertIsNone(r["paid"])  # still unpaid
        self.assertEqual(r["source"]["sheet"], "Invoices")
        self.assertEqual(r["source"]["row"], 116)
        self.assertEqual(r["source"]["file"], "clients/jordan-lee/invoices/Invoices 2025-26.xlsx")
        for r in records:
            self.assertIsInstance(r["amount"], Decimal)
            self.assertNotIsInstance(r["amount"], float)

    def test_importing_twice_gives_the_same_records(self):
        self.assertEqual(readers.read_invoice_register(XLSX, PACK, "jor"),
                         readers.read_invoice_register(XLSX, PACK, "jor"))

    def test_an_xlsx_that_is_not_a_register_is_skipped_with_a_warning(self):
        data, unread = readers.load([PACK / "firm" / "query-lists" / "Query lists Nov 2026.xlsx"], PACK, "jor")
        self.assertEqual(data["invoice_register"], [])
        self.assertEqual(len(unread), 1)
        self.assertIn("no reader", unread[0]["reason"])

    def test_q3_shows_the_register_row_as_evidence(self):
        c = next(x for x in chase.run(PACK)["clients"] if x["folder"] == "jordan-lee")
        q3 = next(i for i in c["items"] if i["id"] == "jordan-lee-q3")
        reg = [e for e in q3["evidence"] if e["file"].endswith("Invoices 2025-26.xlsx")]
        self.assertEqual(len(reg), 1)
        self.assertEqual(reg[0]["row"], 116)
        self.assertIn("JL-2026-062", reg[0]["label"])

    def test_words_alone_still_clear_nothing(self):
        c = next(x for x in chase.run(PACK)["clients"] if x["folder"] == "jordan-lee")
        for i in c["items"]:
            if i["status"] == "cleared":
                self.assertIsNotNone(i["proof"], i["id"])
        q3 = next(i for i in c["items"] if i["id"] == "jordan-lee-q3")
        self.assertNotEqual(q3["status"], "cleared")  # "in hand" is words, not a document


if __name__ == "__main__":
    unittest.main()
