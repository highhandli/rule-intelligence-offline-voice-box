import unittest

from ruleintel import ResponseStatus, RuleIntelligenceSystem


class R35RestatementMorphologyTests(unittest.TestCase):
    def assert_memory_answer(self, response, value, unit, source_turn):
        self.assertEqual(response.status, ResponseStatus.ANSWERED)
        self.assertEqual((response.payload["result"], response.payload["unit"]), (value, unit))
        chain = response.payload["reference_resolution_chain"]
        self.assertTrue(chain)
        self.assertEqual(chain[0]["source_turn"], source_turn)
        return chain[0]

    def test_group_a_exact_restatement_is_identity(self):
        system = RuleIntelligenceSystem()
        for text in ("瑾川井的水位是5米。", "瑾川井的水位是5米。"):
            system.ask(text)
        response = system.ask("瑾川井的水位是多少？")

        self.assert_memory_answer(response, 5, "米", 1)
        facts = system.session.quantity_facts
        self.assertEqual([(fact.value, fact.unit, fact.turn, fact.active) for fact in facts], [(5, "米", 1, True)])
        duplicates = system.session.quantity_duplicate_observations
        self.assertEqual([(row["first_turn"], row["repeated_turn"]) for row in duplicates], [(1, 2)])
        self.assertEqual(system.session.quantity_conflicts, [])

    def test_group_b_surface_variant_same_value_is_identity(self):
        system = RuleIntelligenceSystem()
        system.ask("瑾川井的水位是5米。")
        system.ask("瑾川井水位为5米。")
        response = system.ask("瑾川井的水位是多少？")

        self.assert_memory_answer(response, 5, "米", 1)
        facts = system.session.quantity_facts
        self.assertEqual([(fact.value, fact.unit, fact.turn, fact.active, fact.entity_key, fact.measure_key) for fact in facts], [(5, "米", 1, True, "瑾川井", "水位")])
        duplicates = system.session.quantity_duplicate_observations
        self.assertEqual([(row["first_turn"], row["repeated_turn"]) for row in duplicates], [(1, 2)])
        self.assertEqual(system.session.quantity_conflicts, [])

    def test_group_b_reverse_surface_order_recanonicalizes_compact_fact(self):
        system = RuleIntelligenceSystem()
        system.ask("瑾川井水位为5米。")
        system.ask("瑾川井的水位是5米。")
        response = system.ask("瑾川井的水位是多少？")

        self.assert_memory_answer(response, 5, "米", 1)
        facts = system.session.quantity_facts
        self.assertEqual([(fact.value, fact.turn, fact.active, fact.entity_key, fact.measure_key) for fact in facts], [(5, 1, True, "瑾川井", "水位")])
        self.assertEqual([(row["first_turn"], row["repeated_turn"]) for row in system.session.quantity_duplicate_observations], [(1, 2)])
        self.assertEqual(system.session.quantity_conflicts, [])

    def test_group_c_conversion_equivalent_restatement_is_identity(self):
        system = RuleIntelligenceSystem()
        system.ask("瑾川井的水位是5米。")
        system.ask("瑾川井的水位是500厘米。")
        response = system.ask("瑾川井的水位是多少？")

        self.assert_memory_answer(response, 5, "米", 1)
        facts = system.session.quantity_facts
        self.assertEqual([(fact.value, fact.unit, fact.turn, fact.active) for fact in facts], [(5, "米", 1, True)])
        duplicates = system.session.quantity_duplicate_observations
        self.assertEqual(len(duplicates), 1)
        self.assertEqual((duplicates[0]["first_turn"], duplicates[0]["repeated_turn"]), (1, 2))
        self.assertEqual((duplicates[0]["value"], duplicates[0]["unit"]), (500, "厘米"))
        self.assertEqual(system.session.quantity_conflicts, [])

    def test_group_c_reverse_conversion_direction_is_identity(self):
        system = RuleIntelligenceSystem()
        system.ask("瑾川井的水位是500厘米。")
        system.ask("瑾川井的水位是5米。")
        response = system.ask("瑾川井的水位是多少？")

        self.assert_memory_answer(response, 500, "厘米", 1)
        self.assertEqual(len(system.session.quantity_facts), 1)
        self.assertEqual([(row["first_turn"], row["repeated_turn"]) for row in system.session.quantity_duplicate_observations], [(1, 2)])
        self.assertEqual(system.session.quantity_conflicts, [])

    def test_group_d_oscillation_revisits_create_ordered_acyclic_lineage(self):
        system = RuleIntelligenceSystem()
        for value in (5, 7, 5, 7, 5):
            system.ask(f"瑾川井的水位是{value}米。")
        response = system.ask("瑾川井的水位是多少？")

        chain_row = self.assert_memory_answer(response, 5, "米", 5)
        facts = system.session.quantity_facts
        self.assertEqual(
            [(fact.value, fact.turn, fact.active) for fact in facts],
            [(5, 1, False), (7, 2, False), (5, 3, False), (7, 4, False), (5, 5, True)],
        )
        self.assertEqual(len(system.session.quantity_conflicts), 4)
        self.assertEqual(system.session.quantity_duplicate_observations, [])

        superseded = chain_row["superseded"]
        self.assertEqual([(row["value"], row["source_turn"]) for row in superseded], [(7, 4), (5, 3), (7, 2), (5, 1)])
        lineage_ids = [chain_row["fact_id"]] + [row["fact_id"] for row in superseded]
        self.assertEqual(len(lineage_ids), len(set(lineage_ids)))
        self.assertEqual([row["source_turn"] for row in superseded], [4, 3, 2, 1])

    def test_group_e_same_value_on_distinct_entities_does_not_interfere(self):
        system = RuleIntelligenceSystem()
        system.ask("瑾川井的水位是5米。")
        system.ask("岱岭仓的库存是5件。")
        system.ask("岱岭仓的库存是9件。")
        response = system.ask("瑾川井的水位是多少？")

        self.assert_memory_answer(response, 5, "米", 1)
        water = [fact for fact in system.session.quantity_facts if fact.entity_key == "瑾川井"]
        self.assertEqual([(fact.value, fact.turn, fact.active) for fact in water], [(5, 1, True)])
        inventory = [fact for fact in system.session.quantity_facts if fact.entity_key == "岱岭仓"]
        self.assertEqual([(fact.value, fact.turn, fact.active) for fact in inventory], [(5, 2, False), (9, 3, True)])

    def test_group_f_same_entity_distinct_measures_remain_isolated(self):
        system = RuleIntelligenceSystem()
        system.ask("瑾川井的水位是5米。")
        system.ask("瑾川井的水温是14度。")
        system.ask("瑾川井的水温是16度。")
        water_response = system.ask("瑾川井的水位是多少？")
        temperature_response = system.ask("瑾川井的水温是多少？")

        self.assert_memory_answer(water_response, 5, "米", 1)
        self.assert_memory_answer(temperature_response, 16, "degree", 3)
        level_facts = [fact for fact in system.session.quantity_facts if fact.measure_key == "水位"]
        temperature_facts = [fact for fact in system.session.quantity_facts if fact.measure_key == "水温"]
        self.assertEqual([(fact.value, fact.turn, fact.active) for fact in level_facts], [(5, 1, True)])
        self.assertEqual([(fact.value, fact.turn, fact.active) for fact in temperature_facts], [(14, 2, False), (16, 3, True)])

    def test_group_g_repeated_queries_are_side_effect_free(self):
        system = RuleIntelligenceSystem()
        system.ask("瑾川井的水位是5米。")
        responses = [system.ask("瑾川井的水位是多少？") for _ in range(3)]

        observations = [(response.payload["result"], response.payload["unit"], response.payload["reference_resolution_chain"][0]["source_turn"]) for response in responses]
        self.assertEqual(observations, [(5, "米", 1), (5, "米", 1), (5, "米", 1)])
        facts = system.session.quantity_facts
        self.assertEqual([(fact.value, fact.turn, fact.active) for fact in facts], [(5, 1, True)])
        self.assertEqual(system.session.quantity_duplicate_observations, [])
        self.assertEqual(system.session.quantity_conflicts, [])

    def test_negative_space_conversion_compatible_different_value_still_latest_wins(self):
        system = RuleIntelligenceSystem()
        system.ask("瑾川井的水位是5米。")
        system.ask("瑾川井的水位是501厘米。")
        response = system.ask("瑾川井的水位是多少？")

        self.assert_memory_answer(response, 501, "厘米", 2)
        self.assertEqual([(fact.value, fact.unit, fact.turn, fact.active) for fact in system.session.quantity_facts], [(5, "米", 1, False), (501, "厘米", 2, True)])
        self.assertEqual(system.session.quantity_duplicate_observations, [])
        self.assertEqual(len(system.session.quantity_conflicts), 1)

    def test_conversion_equivalent_restatement_applies_only_to_active_current_fact(self):
        system = RuleIntelligenceSystem()
        system.ask("瑾川井的水位是5米。")
        system.ask("瑾川井的水位是7米。")
        system.ask("瑾川井的水位是700厘米。")
        response = system.ask("瑾川井的水位是多少？")

        self.assert_memory_answer(response, 7, "米", 2)
        facts = system.session.quantity_facts
        self.assertEqual([(fact.value, fact.unit, fact.turn, fact.active) for fact in facts], [(5, "米", 1, False), (7, "米", 2, True)])
        duplicates = system.session.quantity_duplicate_observations
        self.assertEqual([(row["first_turn"], row["repeated_turn"]) for row in duplicates], [(2, 3)])
        self.assertEqual(len(system.session.quantity_conflicts), 1)

    def test_negative_space_same_number_in_incompatible_dimension_is_not_identity(self):
        system = RuleIntelligenceSystem()
        system.ask("瑾川井的水位是5米。")
        system.ask("瑾川井的水位是5秒。")

        facts = system.session.quantity_facts
        self.assertEqual([(fact.value, fact.unit, fact.turn, fact.active) for fact in facts], [(5, "米", 1, True), (5, "秒", 2, True)])
        self.assertEqual(system.session.quantity_duplicate_observations, [])
        self.assertEqual(system.session.quantity_conflicts, [])

    def test_negative_space_surface_variant_different_value_updates_same_measure(self):
        system = RuleIntelligenceSystem()
        system.ask("瑾川井的水位是5米。")
        system.ask("瑾川井水位为7米。")
        response = system.ask("瑾川井的水位是多少？")

        self.assert_memory_answer(response, 7, "米", 2)
        facts = system.session.quantity_facts
        self.assertEqual([(fact.value, fact.turn, fact.active, fact.entity_key, fact.measure_key) for fact in facts], [(5, 1, False, "瑾川井", "水位"), (7, 2, True, "瑾川井", "水位")])
        self.assertEqual(system.session.quantity_duplicate_observations, [])
        self.assertEqual(len(system.session.quantity_conflicts), 1)


if __name__ == "__main__":
    unittest.main()
