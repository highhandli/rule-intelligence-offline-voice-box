import unittest

from ruleintel import RuleIntelligenceSystem
from ruleintel.core import ResponseStatus
from ruleintel.conversation_memory import ConversationQuantityMemory

W = ConversationQuantityMemory.CLARIFICATION_TIMEOUT_TURNS


def binding_turn(response):
    chain = response.payload.get("reference_resolution_chain") or []
    return chain[0].get("source_turn") if chain else None


def clarification(system):
    return system.session.quantity_clarification


class R35PendingTimeoutTests(unittest.TestCase):
    def seed_clarification(self, system):
        system.ask("霁滦池的水位是5米。")
        system.ask("雾渊井的水位是8米。")
        response = system.ask("水位是多少？")
        self.assertEqual(response.status, ResponseStatus.NEED_INPUT)
        self.assertTrue(clarification(system)["active"])
        return response

    def fill(self, system, count, text="澄汐池的库存是多少？"):
        for _ in range(count):
            system.ask(text)

    def test_declared_window_within_legal_interval(self):
        self.assertGreaterEqual(W, 4)
        self.assertLessEqual(W, 20)

    def test_group_a_within_window_survival_closes(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        self.fill(system, W - 2)
        self.assertTrue(clarification(system)["active"])
        response = system.ask("霁滦池的。")
        self.assertEqual(response.status, ResponseStatus.ANSWERED)
        self.assertEqual(response.payload["result"], 5)
        self.assertEqual(binding_turn(response), 1)
        self.assertEqual(clarification(system)["closure"], "answered_by_candidate_selection")

    def test_group_b_beyond_window_expires_and_late_selection_fails(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        self.fill(system, W + 1)
        pending = clarification(system)
        self.assertFalse(pending["active"])
        self.assertEqual(pending["closure"], "expired_by_timeout")
        response = system.ask("霁滦池的。")
        self.assertNotEqual(response.status, ResponseStatus.ANSWERED)
        self.assertIsNone(response.payload.get("result"))
        self.assertEqual(response.reason, "clarification_expired_late_selection_no_binding")

    def test_group_c_expiry_audit_record(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        established = clarification(system)["established_turn"]
        self.fill(system, W + 1)
        pending = clarification(system)
        self.assertEqual(pending["closure"], "expired_by_timeout")
        self.assertEqual(pending["established_turn"], established)
        self.assertGreaterEqual(pending["closed_turn"] - established, W)
        self.assertEqual(pending["timeout_window_turns"], W)
        self.assertIn("expires_after_", pending["expiry_policy"])

    def test_expiry_boundary_is_crisp(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        established = clarification(system)["established_turn"]
        self.fill(system, W - 1)
        self.assertEqual(system.session.turn - established, W - 1)
        self.assertTrue(clarification(system)["active"])
        self.fill(system, 1)
        self.assertFalse(clarification(system)["active"])
        self.assertEqual(clarification(system)["closure"], "expired_by_timeout")

    def test_group_d_clock_not_reset_by_unrelated_commitments(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        for index in range(W + 1):
            system.ask(f"澄汐池的库存是{30 + index}件。")
        self.assertEqual(clarification(system)["closure"], "expired_by_timeout")
        response = system.ask("霁滦池的。")
        self.assertIsNone(response.payload.get("result"))
        self.assertNotEqual(response.status, ResponseStatus.ANSWERED)

    def test_within_window_unrelated_commitments_do_not_kill(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        for index in range(3):
            system.ask(f"澄汐池的库存是{30 + index}件。")
        self.assertTrue(clarification(system)["active"])
        response = system.ask("霁滦池的。")
        self.assertEqual(response.payload["result"], 5)

    def test_group_e_user_visible_numbered_candidates_and_guidance(self):
        system = RuleIntelligenceSystem()
        response = self.seed_clarification(system)
        self.assertIn("霁滦池", response.text)
        self.assertIn("雾渊井", response.text)
        self.assertIn("1号", response.text)
        self.assertIn("2号", response.text)
        self.assertIn("选择", response.text)

    def test_ordinal_selection_after_expiry_also_fails_explicitly(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        self.fill(system, W + 1)
        response = system.ask("第一个。")
        self.assertNotEqual(response.status, ResponseStatus.ANSWERED)
        self.assertIsNone(response.payload.get("result"))
        self.assertEqual(response.reason, "clarification_expired_late_selection_no_binding")

    def test_requery_after_expiry_establishes_fresh_clarification(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        self.fill(system, W + 1)
        self.assertEqual(clarification(system)["closure"], "expired_by_timeout")
        response = system.ask("水位是多少？")
        self.assertEqual(response.status, ResponseStatus.NEED_INPUT)
        pending = clarification(system)
        self.assertTrue(pending["active"])
        followup = system.ask("霁滦池的。")
        self.assertEqual(followup.payload["result"], 5)

    def test_expiry_does_not_create_or_destroy_facts(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        fact_count = len(system.session.quantity_facts)
        self.fill(system, W + 1)
        self.assertEqual(len(system.session.quantity_facts), fact_count)
        response = system.ask("霁滦池的水位是多少？")
        self.assertEqual(response.payload["result"], 5)
        self.assertEqual(binding_turn(response), 1)

    def test_group_f_seam_order4_selection_still_closes_within_window(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        response = system.ask("是雾渊井的。")
        self.assertEqual(response.payload["result"], 8)
        self.assertEqual(binding_turn(response), 2)

    def test_group_f_seam_order5_ordinal_still_closes_within_window(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        response = system.ask("第二个。")
        self.assertEqual(response.payload["result"], 8)
        self.assertEqual(binding_turn(response), 2)

    def test_unrelated_input_during_window_produces_no_expiry_side_effects(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        for _ in range(W - 2):
            response = system.ask("澄汐池的库存是多少？")
        self.assertTrue(clarification(system)["active"])
        self.assertIn("expiry_policy", clarification(system))


if __name__ == "__main__":
    unittest.main()
