"""Jordan Lee against the answer key in ICE.md section 6. Skipped when the data pack is not here."""
import copy
import unittest
from decimal import Decimal
from pathlib import Path

from wafy import chase

PACK = Path("pack")
FOLDER = "jordan-lee"


def floats(x, path="state"):
    if isinstance(x, float):
        yield path
    elif isinstance(x, dict):
        for k, v in x.items():
            yield from floats(v, f"{path}.{k}")
    elif isinstance(x, (list, tuple)):
        for n, v in enumerate(x):
            yield from floats(v, f"{path}[{n}]")


@unittest.skipUnless((PACK / "clients" / FOLDER).exists(), "data pack not present")
class Jordan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = chase.run(PACK, only=FOLDER)["clients"][0]
        cls.items = {i["id"].split("-")[-1]: i for i in cls.client["items"]}

    def test_q1_is_a_conflict_with_the_bank_lines_beside_it(self):
        q = self.items["q1"]
        self.assertEqual(q["status"], "conflict")
        self.assertIsNone(q["proof"])
        self.assertEqual(q["rule"], "R1")
        credit = q["bank_evidence"][0]
        self.assertEqual((credit["file"], credit["row"]), ("clients/jordan-lee/bank/transactions-2026-11.json", 25))
        self.assertIn("J LEE", credit["label"])
        pot = [e for e in q["bank_evidence"][1:] if "SAVINGS POT" in e["label"]]
        self.assertEqual(len(pot), 4)
        self.assertIn("Jordan Lee", q["bank_supports"])
        self.assertIn("Nothing is booked", q["bank_supports"])
        for e in q["bank_evidence"]:
            self.assertTrue((PACK / e["file"]).exists())

    def test_q2_is_unverified_and_carries_the_rule(self):
        q = self.items["q2"]
        self.assertEqual(q["status"], "unverified")
        self.assertEqual(q["rule"], "R3")
        self.assertTrue(any("wholly and exclusively" in n for n in q["rule_notes"]))

    def test_q3_in_hand_is_still_open(self):
        q = self.items["q3"]
        self.assertEqual(q["status"], "still_open")
        self.assertEqual(q["rule"], "R2")
        self.assertIn("not an answer", q["reason"])

    def test_q4_each_attachment_is_checked_to_the_penny(self):
        q = self.items["q4"]
        got = q["attachments"]
        self.assertEqual(len(got), 14)
        by = {a["name"]: a for a in got}
        copy_ = by["Renderforge_RFG-8941_copy.pdf"]
        self.assertEqual(copy_["status"], "duplicate")
        self.assertTrue(copy_["duplicate_of"].endswith("Renderforge_RFG-8941.pdf"))
        self.assertEqual({s: sum(1 for a in got if a["status"] == s) for s in ("matched", "duplicate", "unmatched", "unreadable")},
                         {"matched": 8, "duplicate": 6, "unmatched": 0, "unreadable": 0})
        for a in got:
            if a["status"] == "matched":  # the label carries the statement amount: it must equal the document
                self.assertIn(chase.cash(a["total"], a["currency"]), a["line"]["label"])
            if a["status"] == "duplicate":
                self.assertTrue((PACK / a["duplicate_of"]).exists())
        self.assertEqual(q["progress"], {"matched": 8, "of": 10})
        self.assertEqual(q["status"], "still_open")  # two lines still have no receipt
        self.assertEqual(len(q["still_needed"]), 2)
        self.assertIsNone(q["proof"])

    def test_q5_scope_request_goes_to_fiona(self):
        q = self.items["q5"]
        self.assertEqual((q["status"], q["kind"], q["origin"]), ("needs_fiona", "request", "reply"))
        self.assertIn("limited company", q["quote"])
        self.assertIn("has not accepted", q["conflict"])
        self.assertTrue(any(e["file"].endswith(".eml") for e in q["evidence"]))
        self.assertEqual(sum(1 for i in self.client["items"] if i["kind"] == "request"), 1)

    def test_gap_rules_find_fionas_four_without_reading_her_list(self):
        g = self.client["gap_check"]
        self.assertEqual(sorted(g["matched"]), [f"jordan-lee-q{n}" for n in (1, 2, 3, 4)])
        self.assertEqual(g["found"], len(g["matched"]) + len(g["extra"]))
        self.assertIn("Fiona's 4 questions", g["summary"])
        for n in ("q1", "q2", "q3", "q4"):
            self.assertTrue(self.items[n]["found_by_wafy"])
        data = chase.client_data(PACK, FOLDER, "Jordan Lee")  # the rules take no query list at all
        self.assertEqual({x["rule"] for x in chase.find_gaps(data)}, {"R1", "R2", "R3", "R4"})

    def test_same_replies_twice_change_nothing(self):
        data = chase.client_data(PACK, FOLDER, self.client["name"])
        queries = [q for q in chase.query_list(PACK) if chase.folder_for(PACK, q["client"]) == FOLDER]
        items, _ = chase.items_for(PACK, FOLDER, self.client["name"], queries, data)
        lines = {l["id"]: l for l in data["lines"]}
        replies = chase.read_replies(PACK, FOLDER, min(q["sent_on"] for q in queries), {"Fiona", "Tom"})
        self.assertTrue(replies)
        chase.apply_replies(items, lines, replies, self.client["contact"], data)
        once = copy.deepcopy(items)
        again = chase.apply_replies(items, lines, replies, self.client["contact"], data)
        self.assertEqual(items, once)
        self.assertEqual(again, [])
        self.assertEqual([i["id"] for i in items].count("jordan-lee-q5"), 1)

    def test_money_is_decimal_and_words_clear_nothing(self):
        self.assertEqual(list(floats(self.client)), [])
        self.assertIsInstance(self.items["q4"]["attachments"][0]["total"], Decimal)
        for i in self.client["items"]:
            if i["status"] == "cleared":
                self.assertIsNotNone(i["proof"])
        self.assertEqual(self.client["counts"]["cleared"], 0)


if __name__ == "__main__":
    unittest.main()
