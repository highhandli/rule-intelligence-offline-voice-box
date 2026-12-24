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


class R35TopicEllipsisTests(unittest.TestCase):
    def test_group_a_zero_anaphoric_fragment_update_binds_current_topic(self):
        system = RuleIntelligenceSystem()
        system.ask("渌沱桥的水位是5米。")
        system.ask("改为7米。")
        response = system.ask("渌沱桥的水位是多少？")
        self.assertEqual(response.status, ResponseStatus.ANSWERED)
        self.assertEqual(response.payload["result"], 7)
        self.assertEqual(response.payload["unit"], "米")
        self.assertEqual(binding_turn(response), 2)
        self.assertEqual(
            memory_rows(system),
            [("渌沱桥", "水位", 5, "米", 1, False), ("渌沱桥", "水位", 7, "米", 2, True)],
        )
        self.assertEqual(len(system.session.quantity_conflicts), 1)

    def test_group_b_entityless_measure_query_uses_unique_topic_entity(self):
        system = RuleIntelligenceSystem()
        system.ask("渌沱桥的水位是5米。")
        system.ask("渌沱桥的水温是14度。")
        response = system.ask("水位是多少？")
        self.assertEqual(response.status, ResponseStatus.ANSWERED)
        self.assertEqual(response.payload["result"], 5)
        self.assertEqual(response.payload["unit"], "米")
        self.assertEqual(binding_turn(response), 1)
        self.assertEqual(response.payload["ellipsis_resolution"]["kind"], "entityless_measure_query")

    def test_group_c_entityless_new_measure_declaration_uses_topic_entity_without_contamination(self):
        system = RuleIntelligenceSystem()
        system.ask("渌沱桥的水位是5米。")
        system.ask("水温是14度。")
        temperature = system.ask("渌沱桥的水温是多少？")
        level = system.ask("渌沱桥的水位是多少？")
        self.assertEqual(temperature.payload["result"], 14)
        self.assertEqual(binding_turn(temperature), 2)
        self.assertEqual(level.payload["result"], 5)
        self.assertEqual(binding_turn(level), 1)
        self.assertEqual(
            memory_rows(system),
            [("渌沱桥", "水位", 5, "米", 1, True), ("渌沱桥", "水温", 14, "degree", 2, True)],
        )

    def test_group_d_fragment_belongs_to_most_recent_commitment_and_old_topic_survives(self):
        system = RuleIntelligenceSystem()
        system.ask("渌沱桥的水位是5米。")
        system.ask("荻浦舱的库存是12件。")
        system.ask("改为9件。")
        inventory = system.ask("荻浦舱的库存是多少？")
        level = system.ask("渌沱桥的水位是多少？")
        self.assertEqual(inventory.payload["result"], 9)
        self.assertEqual(binding_turn(inventory), 3)
        self.assertEqual(level.payload["result"], 5)
        self.assertEqual(binding_turn(level), 1)
        self.assertEqual(system.session.quantity_topic_entity_key, "荻浦舱")
        self.assertEqual(system.session.quantity_topic_measure_key, "库存")

    def test_group_e_unrelated_query_neither_borrows_nor_resets_topic(self):
        system = RuleIntelligenceSystem()
        system.ask("渌沱桥的水位是5米。")
        missing = system.ask("雾苓井的流速是多少？")
        self.assertEqual(missing.status, ResponseStatus.NEED_INPUT)
        self.assertIsNone(missing.payload.get("result"))
        system.ask("改为7米。")
        level = system.ask("渌沱桥的水位是多少？")
        self.assertEqual(level.payload["result"], 7)
        self.assertEqual(binding_turn(level), 3)

    def test_group_f_equal_measure_candidates_are_refused_not_guessed(self):
        system = RuleIntelligenceSystem()
        system.ask("渌沱桥的水位是5米。")
        system.ask("荻浦舱的水位是8米。")
        response = system.ask("水位是多少？")
        self.assertEqual(response.status, ResponseStatus.NEED_INPUT)
        self.assertEqual(response.reason, "singular_reference_ambiguous_between_memory_entities")
        self.assertIsNone(response.payload.get("result"))
        self.assertEqual(
            response.payload["ellipsis_resolution"]["candidate_entities"],
            ["渌沱桥", "荻浦舱"],
        )
        self.assertEqual(len(system.session.quantity_facts), 2)

    def test_group_g_fragment_and_full_sentence_share_restatement_identity(self):
        system = RuleIntelligenceSystem()
        system.ask("渌沱桥的水位是5米。")
        system.ask("改为7米。")
        system.ask("渌沱桥的水位是7米。")
        response = system.ask("渌沱桥的水位是多少？")
        self.assertEqual(response.payload["result"], 7)
        self.assertEqual(binding_turn(response), 2)
        self.assertEqual(
            memory_rows(system),
            [("渌沱桥", "水位", 5, "米", 1, False), ("渌沱桥", "水位", 7, "米", 2, True)],
        )
        self.assertEqual(len(system.session.quantity_duplicate_observations), 1)
        self.assertEqual(len(system.session.quantity_conflicts), 1)

    def test_queries_do_not_refresh_or_switch_commitment_topic(self):
        system = RuleIntelligenceSystem()
        system.ask("渌沱桥的水位是5米。")
        system.ask("荻浦舱的库存是12件。")
        old_level = system.ask("渌沱桥的水位是多少？")
        self.assertEqual(old_level.payload["result"], 5)
        system.ask("改为9件。")
        inventory = system.ask("荻浦舱的库存是多少？")
        self.assertEqual(inventory.payload["result"], 9)
        self.assertEqual(binding_turn(inventory), 4)

    def test_entityless_absent_measure_is_refused_without_borrowing_current_measure(self):
        system = RuleIntelligenceSystem()
        system.ask("渌沱桥的水位是5米。")
        response = system.ask("流速是多少？")
        self.assertEqual(response.status, ResponseStatus.NEED_INPUT)
        self.assertIsNone(response.payload.get("result"))
        followup = system.ask("渌沱桥的水位是多少？")
        self.assertEqual(followup.payload["result"], 5)
        self.assertEqual(binding_turn(followup), 1)

    def test_fragment_conversion_equivalence_is_restatement_not_update(self):
        system = RuleIntelligenceSystem()
        system.ask("渌沱桥的水位是5米。")
        system.ask("改为500厘米。")
        response = system.ask("渌沱桥的水位是多少？")
        self.assertEqual(response.payload["result"], 5)
        self.assertEqual(binding_turn(response), 1)
        self.assertEqual(len(system.session.quantity_facts), 1)
        self.assertEqual(len(system.session.quantity_duplicate_observations), 1)
        self.assertEqual(len(system.session.quantity_conflicts), 0)

    def test_incompatible_fragment_unit_is_not_bound_to_current_topic(self):
        system = RuleIntelligenceSystem()
        system.ask("渌沱桥的水位是5米。")
        system.ask("改为7秒。")
        response = system.ask("渌沱桥的水位是多少？")
        self.assertEqual(response.payload["result"], 5)
        self.assertEqual(binding_turn(response), 1)
        self.assertEqual(len(system.session.quantity_facts), 1)

    def test_bare_measure_query_uses_existing_measure_synonym_compatibility(self):
        system = RuleIntelligenceSystem()
        system.ask("甲物长8米。")
        system.ask("甲物重3千克。")
        response = system.ask("长度是多少？")
        self.assertEqual(response.status, ResponseStatus.ANSWERED)
        self.assertEqual(response.payload["result"], 8)
        self.assertEqual(response.payload["unit"], "米")
        self.assertEqual(binding_turn(response), 1)

    def test_measureless_fact_is_not_a_bare_measure_candidate(self):
        system = RuleIntelligenceSystem()
        system.ask("渌沱桥是5米。")
        response = system.ask("水位是多少？")
        self.assertNotEqual(response.status, ResponseStatus.ANSWERED)
        self.assertIsNone(response.payload.get("result"))

    def test_fragment_without_topic_creates_no_fact(self):
        system = RuleIntelligenceSystem()
        system.ask("改为7米。")
        self.assertEqual(system.session.quantity_facts, [])


if __name__ == "__main__":
    unittest.main()
