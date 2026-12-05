"""The model can route and word things. These tests pin what it must never be able to do."""
import unittest
from decimal import Decimal

from wafy import agents

EVIDENCE = [{"id": "x/e1", "kind": "closed quarter", "text": "16 payments"},
            {"id": "x/e2", "kind": "chat history", "text": "busy at the market"}]


class Checker(unittest.TestCase):
    def test_route_to_reviewer_needs_real_evidence(self):
        ok = {"route": "reviewer", "cites": ["x/e1"]}
        self.assertTrue(agents._valid_route(ok, EVIDENCE))
        self.assertFalse(agents._valid_route({"route": "reviewer", "cites": []}, EVIDENCE))
        self.assertFalse(agents._valid_route({"route": "reviewer", "cites": ["x/e9"]}, EVIDENCE))

    def test_chat_alone_is_not_enough_to_skip_the_client(self):
        self.assertFalse(agents._valid_route({"route": "reviewer", "cites": ["x/e2"]}, EVIDENCE))

    def test_message_with_an_invented_figure_is_dropped(self):
        allowed = {Decimal("144.00"), Decimal("92.40")}
        self.assertTrue(agents._figures_ok("Hi Maya, receipt for £144.00 please. Tom", allowed, "Maya"))
        self.assertFalse(agents._figures_ok("Hi Maya, receipt for £236.40 in total please. Tom", allowed, "Maya"))
        self.assertFalse(agents._figures_ok("Hello, receipt for £144.00 please.", allowed, "Maya"))

    def test_no_key_and_no_cache_means_no_model_text(self):
        import os
        old = os.environ.pop("ANTHROPIC_API_KEY", None)
        try:
            self.assertIsNone(agents.call_model("never", "seen before 7f3a"))
        finally:
            if old:
                os.environ["ANTHROPIC_API_KEY"] = old


if __name__ == "__main__":
    unittest.main()
