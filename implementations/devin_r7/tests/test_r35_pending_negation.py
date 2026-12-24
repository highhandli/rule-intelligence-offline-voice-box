import unittest

from ruleintel import RuleIntelligenceSystem
from ruleintel.core import ResponseStatus


def memory_rows(system):
    return [
        (fact.entity_key, fact.measure_key, fact.value, fact.unit, fact.turn, fact.active)
        for fact in system.session.quantity_facts
    ]


def binding_turn(response):
    chain = response.payload.get("reference_resolution_chain") or []
    return chain[0].get("source_turn") if chain else None


def clarification(system):
    return system.session.quantity_clarification


class R35PendingNegationTests(unittest.TestCase):
    def seed_ambiguous_level_clarification(self, system):
        system.ask("澄汐池的水位是5米。")
        system.ask("矶澜仓的水位是8米。")
        response = system.ask("水位是多少？")
        self.assertEqual(response.status, ResponseStatus.NEED_INPUT)
        pending = clarification(system)
        self.assertIsNotNone(pending)
        self.assertTrue(pending["active"])
        self.assertEqual(pending["established_turn"], system.session.turn)
        self.assertEqual([row["entity_key"] for row in pending["candidates"]], ["澄汐池", "矶澜仓"])
        return response

    def test_group_a_candidate_selection_completes_without_new_fact(self):
        system = RuleIntelligenceSystem()
        self.seed_ambiguous_level_clarification(system)
        response = system.ask("澄汐池的。")
        self.assertEqual(response.status, ResponseStatus.ANSWERED)
        self.assertEqual(response.payload["result"], 5)
        self.assertEqual(response.payload["unit"], "米")
        self.assertEqual(binding_turn(response), 1)
        self.assertEqual(response.payload["quantity_clarification_response"]["kind"], "candidate_selection")
        self.assertEqual(len(system.session.quantity_facts), 2)
        pending = clarification(system)
        self.assertFalse(pending["active"])
        self.assertEqual(pending["closure"], "answered_by_candidate_selection")
        self.assertEqual(pending["closed_turn"], 4)

    def test_group_b_cancellation_closes_without_fact_or_contamination(self):
        system = RuleIntelligenceSystem()
        self.seed_ambiguous_level_clarification(system)
        topic_before = (
            system.session.quantity_topic_entity_key,
            system.session.quantity_topic_measure_key,
            system.session.quantity_topic_turn,
        )
        cancel = system.ask("算了。")
        self.assertEqual(cancel.status, ResponseStatus.ANSWERED)
        pending = clarification(system)
        self.assertFalse(pending["active"])
        self.assertEqual(pending["closure"], "cancelled_by_user")
        self.assertEqual(len(system.session.quantity_facts), 2)
        self.assertEqual(
            (
                system.session.quantity_topic_entity_key,
                system.session.quantity_topic_measure_key,
                system.session.quantity_topic_turn,
            ),
            topic_before,
        )
        followup = system.ask("澄汐池的水位是多少？")
        self.assertEqual(followup.payload["result"], 5)
        self.assertEqual(binding_turn(followup), 1)

    def test_group_c_retargeting_binds_selected_candidate_only(self):
        system = RuleIntelligenceSystem()
        self.seed_ambiguous_level_clarification(system)
        response = system.ask("我是问矶澜仓的。")
        self.assertEqual(response.status, ResponseStatus.ANSWERED)
        self.assertEqual(response.payload["result"], 8)
        self.assertEqual(response.payload["unit"], "米")
        self.assertEqual(binding_turn(response), 2)
        self.assertEqual(response.payload["quantity_clarification_response"]["kind"], "candidate_retargeting")
        self.assertEqual(clarification(system)["closure"], "answered_by_candidate_selection")
        self.assertEqual(len(system.session.quantity_facts), 2)

    def test_terminal_candidate_without_possessive_marker_can_retarget(self):
        system = RuleIntelligenceSystem()
        self.seed_ambiguous_level_clarification(system)
        response = system.ask("我是问矶澜仓。")
        self.assertEqual(response.status, ResponseStatus.ANSWERED)
        self.assertEqual(response.payload["result"], 8)
        self.assertEqual(binding_turn(response), 2)
        self.assertEqual(response.payload["quantity_clarification_response"]["kind"], "candidate_retargeting")

    def test_group_d_negative_replacement_fragment_updates_current_topic(self):
        system = RuleIntelligenceSystem()
        system.ask("澄汐池的水位是5米。")
        correction = system.ask("不对，是7米。")
        self.assertEqual(
            correction.payload["ellipsis_resolution"]["kind"],
            "negative_replacement_quantity_correction",
        )
        response = system.ask("澄汐池的水位是多少？")
        self.assertEqual(response.payload["result"], 7)
        self.assertEqual(binding_turn(response), 2)
        self.assertEqual(
            memory_rows(system),
            [("澄汐池", "水位", 5, "米", 1, False), ("澄汐池", "水位", 7, "米", 2, True)],
        )
        self.assertEqual(len(system.session.quantity_conflicts), 1)

    def test_group_e_pure_negation_writes_no_fact_and_original_is_retained(self):
        system = RuleIntelligenceSystem()
        system.ask("澄汐池的水位是5米。")
        negation = system.ask("水位不是5米。")
        self.assertEqual(negation.status, ResponseStatus.NO_EVIDENCE)
        self.assertEqual(negation.reason, "pure_negation_not_a_quantity_commitment")
        self.assertEqual(len(system.session.quantity_facts), 1)
        self.assertTrue(system.session.quantity_facts[0].active)
        response = system.ask("澄汐池的水位是多少？")
        self.assertEqual(response.payload["result"], 5)
        self.assertEqual(binding_turn(response), 1)

    def test_group_f_unrelated_read_only_query_does_not_kill_pending(self):
        system = RuleIntelligenceSystem()
        self.seed_ambiguous_level_clarification(system)
        unrelated = system.ask("澄汐池的水温是多少？")
        self.assertEqual(unrelated.status, ResponseStatus.NEED_INPUT)
        self.assertTrue(clarification(system)["active"])
        response = system.ask("澄汐池的。")
        self.assertEqual(response.payload["result"], 5)
        self.assertEqual(binding_turn(response), 1)
        self.assertEqual(clarification(system)["closure"], "answered_by_candidate_selection")

    def test_group_g_correction_and_full_sentence_share_restatement_identity(self):
        system = RuleIntelligenceSystem()
        system.ask("澄汐池的水位是5米。")
        system.ask("不对，是7米。")
        system.ask("澄汐池的水位是7米。")
        response = system.ask("澄汐池的水位是多少？")
        self.assertEqual(response.payload["result"], 7)
        self.assertEqual(binding_turn(response), 2)
        self.assertEqual(
            memory_rows(system),
            [("澄汐池", "水位", 5, "米", 1, False), ("澄汐池", "水位", 7, "米", 2, True)],
        )
        self.assertEqual(len(system.session.quantity_duplicate_observations), 1)
        self.assertEqual(len(system.session.quantity_conflicts), 1)

    def test_bare_measure_negative_plus_replacement_updates_current_entity(self):
        system = RuleIntelligenceSystem()
        system.ask("澄汐池的水位是5米。")
        correction = system.ask("水位不是5米，而是7米。")
        self.assertEqual(
            correction.payload["ellipsis_resolution"]["correction_target_source"],
            "bare_measure_correction_target",
        )
        response = system.ask("澄汐池的水位是多少？")
        self.assertEqual(response.payload["result"], 7)
        self.assertEqual(binding_turn(response), 2)

    def test_explicit_possessor_negative_plus_replacement_updates_same_target(self):
        system = RuleIntelligenceSystem()
        system.ask("澄汐池的水位是5米。")
        correction = system.ask("澄汐池的水位不是5米，而是7米。")
        self.assertEqual(
            correction.payload["ellipsis_resolution"]["correction_target_source"],
            "explicit_possessor_correction_target",
        )
        response = system.ask("澄汐池的水位是多少？")
        self.assertEqual(response.payload["result"], 7)
        self.assertEqual(binding_turn(response), 2)

    def test_correction_after_topic_switch_belongs_to_latest_commitment(self):
        system = RuleIntelligenceSystem()
        system.ask("澄汐池的水位是5米。")
        system.ask("矶澜仓的库存是8件。")
        system.ask("不对，是9件。")
        inventory = system.ask("矶澜仓的库存是多少？")
        level = system.ask("澄汐池的水位是多少？")
        self.assertEqual(inventory.payload["result"], 9)
        self.assertEqual(binding_turn(inventory), 3)
        self.assertEqual(level.payload["result"], 5)
        self.assertEqual(binding_turn(level), 1)

    def test_correction_without_existing_commitment_creates_no_fact(self):
        system = RuleIntelligenceSystem()
        system.ask("不对，是7米。")
        self.assertEqual(system.session.quantity_facts, [])

    def test_incompatible_correction_unit_is_not_bound_to_current_topic(self):
        system = RuleIntelligenceSystem()
        system.ask("澄汐池的水位是5米。")
        system.ask("不对，是7秒。")
        self.assertEqual(len(system.session.quantity_facts), 1)
        response = system.ask("澄汐池的水位是多少？")
        self.assertEqual(response.payload["result"], 5)
        self.assertEqual(binding_turn(response), 1)

    def test_new_quantity_commitment_replaces_live_clarification(self):
        system = RuleIntelligenceSystem()
        self.seed_ambiguous_level_clarification(system)
        system.ask("雾苓井的水位是3米。")
        pending = clarification(system)
        self.assertFalse(pending["active"])
        self.assertEqual(pending["closure"], "replaced_by_new_quantity_commitment")

    def test_explicit_same_measure_query_can_close_clarification(self):
        system = RuleIntelligenceSystem()
        self.seed_ambiguous_level_clarification(system)
        response = system.ask("澄汐池的水位是多少？")
        self.assertEqual(response.payload["result"], 5)
        self.assertEqual(binding_turn(response), 1)
        pending = clarification(system)
        self.assertFalse(pending["active"])
        self.assertEqual(pending["closure"], "answered_by_candidate_selection")

    def test_unrelated_measure_query_does_not_close_clarification(self):
        system = RuleIntelligenceSystem()
        self.seed_ambiguous_level_clarification(system)
        system.ask("澄汐池的水温是多少？")
        self.assertTrue(clarification(system)["active"])

    def test_cancel_predicate_with_object_is_not_bare_cancellation(self):
        system = RuleIntelligenceSystem()
        self.seed_ambiguous_level_clarification(system)
        system.ask("取消澄汐池的水位。")
        self.assertTrue(clarification(system)["active"])

    def test_newer_quantity_clarification_is_cancelled_before_older_legacy_pending(self):
        system = RuleIntelligenceSystem()
        system.ask("查湿度")
        self.seed_ambiguous_level_clarification(system)
        system.ask("算了。")
        self.assertFalse(clarification(system)["active"])
        self.assertIsNotNone(system.session.pending)
        self.assertTrue(system.session.pending.active)

    def test_newer_legacy_pending_is_cancelled_before_older_quantity_clarification(self):
        system = RuleIntelligenceSystem()
        self.seed_ambiguous_level_clarification(system)
        system.ask("查湿度")
        self.assertIsNotNone(system.session.pending)
        system.ask("算了。")
        self.assertIsNone(system.session.pending)
        self.assertTrue(clarification(system)["active"])


if __name__ == "__main__":
    unittest.main()
