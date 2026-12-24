import unittest

from ruleintel import RuleIntelligenceSystem
from ruleintel.core import ResponseStatus


def binding_turn(response):
    chain = response.payload.get("reference_resolution_chain") or []
    return chain[0].get("source_turn") if chain else None


def clarification(system):
    return system.session.quantity_clarification


class R35ClarificationFidelityTests(unittest.TestCase):
    def seed_clarification(self, system):
        system.ask("浚泓闸的水位是5米。")
        system.ask("涑霁井的水位是8米。")
        response = system.ask("水位是多少？")
        self.assertEqual(response.status, ResponseStatus.NEED_INPUT)
        pending = clarification(system)
        self.assertIsNotNone(pending)
        self.assertTrue(pending["active"])
        return response

    def test_group_a_candidate_set_is_exactly_the_legal_bindings(self):
        system = RuleIntelligenceSystem()
        response = self.seed_clarification(system)
        pending = clarification(system)
        entities = [row["entity_key"] for row in pending["candidates"]]
        self.assertEqual(entities, ["浚泓闸", "涑霁井"])
        self.assertEqual([row["value"] for row in pending["candidates"]], [5, 8])
        self.assertEqual([row["source_turn"] for row in pending["candidates"]], [1, 2])
        presented = response.payload["ellipsis_resolution"]["clarification_candidates"]
        self.assertEqual([row["entity_key"] for row in presented], entities)
        self.assertEqual([row["ordinal"] for row in presented], [1, 2])
        self.assertEqual([row["value"] for row in presented], [5, 8])

    def test_group_b_superseded_fact_is_not_a_phantom_candidate(self):
        system = RuleIntelligenceSystem()
        system.ask("浚泓闸的水位是5米。")
        system.ask("浚泓闸的水位改为7米。")
        system.ask("涑霁井的水位是8米。")
        response = system.ask("水位是多少？")
        self.assertEqual(response.status, ResponseStatus.NEED_INPUT)
        pending = clarification(system)
        entities = [row["entity_key"] for row in pending["candidates"]]
        self.assertEqual(entities, ["浚泓闸", "涑霁井"])
        rows = [row for row in pending["candidates"] if row["entity_key"] == "浚泓闸"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["value"], 7)
        self.assertEqual(rows[0]["source_turn"], 2)

    def test_triple_update_same_family_still_single_candidate(self):
        system = RuleIntelligenceSystem()
        system.ask("浚泓闸的水位是5米。")
        system.ask("浚泓闸的水位改为6米。")
        system.ask("浚泓闸的水位改为7米。")
        system.ask("涑霁井的水位是8米。")
        system.ask("水位是多少？")
        pending = clarification(system)
        rows = [row for row in pending["candidates"] if row["entity_key"] == "浚泓闸"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["value"], 7)
        self.assertEqual(rows[0]["source_turn"], 3)

    def test_group_c_ordinal_selection_indexes_presentation_order(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        response = system.ask("第一个。")
        self.assertEqual(response.status, ResponseStatus.ANSWERED)
        self.assertEqual(response.payload["result"], 5)
        self.assertEqual(binding_turn(response), 1)
        self.assertEqual(response.payload["quantity_clarification_response"]["kind"], "ordinal_selection")
        self.assertEqual(response.payload["quantity_clarification_response"]["ordinal"], 1)
        pending = clarification(system)
        self.assertFalse(pending["active"])
        self.assertEqual(pending["closure"], "answered_by_candidate_selection")

    def test_ordinal_selection_second_candidate(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        response = system.ask("第二个。")
        self.assertEqual(response.payload["result"], 8)
        self.assertEqual(binding_turn(response), 2)

    def test_out_of_range_ordinal_is_explicit_failure_not_a_guess(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        response = system.ask("第五个。")
        self.assertNotEqual(response.status, ResponseStatus.ANSWERED)
        self.assertIsNone(response.payload.get("result"))
        self.assertTrue(clarification(system)["active"])

    def test_ordinal_without_pending_is_not_a_binding(self):
        system = RuleIntelligenceSystem()
        response = system.ask("第一个。")
        self.assertNotEqual(response.status, ResponseStatus.ANSWERED)
        self.assertEqual(len(system.session.quantity_facts), 0)

    def test_group_d_copula_confirmation_shares_selection_mechanism(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        response = system.ask("是浚泓闸的。")
        self.assertEqual(response.status, ResponseStatus.ANSWERED)
        self.assertEqual(response.payload["result"], 5)
        self.assertEqual(binding_turn(response), 1)
        pending = clarification(system)
        self.assertFalse(pending["active"])
        self.assertEqual(pending["closure"], "answered_by_candidate_selection")

    def test_group_e_identical_requery_represents_candidates_without_guessing(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        first_pending = dict(clarification(system))
        response = system.ask("水位是多少？")
        self.assertEqual(response.status, ResponseStatus.NEED_INPUT)
        self.assertIsNone(response.payload.get("result"))
        pending = clarification(system)
        self.assertTrue(pending["active"])
        self.assertEqual([row["entity_key"] for row in pending["candidates"]], ["浚泓闸", "涑霁井"])
        self.assertEqual(
            pending.get("replaced_clarification", {}).get("closure"),
            "replaced_by_new_clarification",
        )
        self.assertEqual(first_pending["established_turn"], 3)
        followup = system.ask("涑霁井的。")
        self.assertEqual(followup.payload["result"], 8)
        self.assertEqual(binding_turn(followup), 2)

    def test_group_f_cross_measure_consecutive_pendings_order(self):
        system = RuleIntelligenceSystem()
        system.ask("浚泓闸的水位是5米。")
        system.ask("涑霁井的水位是8米。")
        system.ask("水位是多少？")
        first_pending = clarification(system)
        system.ask("浚泓闸的水温是14度。")
        self.assertTrue(first_pending["active"])
        system.ask("涑霁井的水温是19度。")
        self.assertTrue(first_pending["active"])
        system.ask("水温是多少？")
        second_pending = clarification(system)
        self.assertTrue(second_pending["active"])
        self.assertEqual(second_pending["measure_key"], "水温")
        self.assertFalse(first_pending["active"])
        self.assertEqual(first_pending["closure"], "replaced_by_new_clarification")
        response = system.ask("涑霁井的。")
        self.assertEqual(response.payload["result"], 19)
        self.assertEqual(binding_turn(response), 5)
        self.assertEqual(response.payload["unit"], "degree")

    def test_group_g_pending_survives_ten_unrelated_turns(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        for text in [
            "雾渊井的流量是多少？",
            "霁滦池的库存是30件。",
            "雾渊井的流速是多少？",
            "霁滦池的水温是多少？",
            "霁滦池的库存改为31件。",
            "雾渊井的流向是什么？",
            "霁滦池的库存是多少？",
            "雾渊井的流速是2米每秒。",
            "霁滦池的水温是20度。",
            "雾渊井的流量是9立方米每秒。",
        ]:
            system.ask(text)
            self.assertTrue(clarification(system)["active"], text)
        response = system.ask("浚泓闸的。")
        self.assertEqual(response.status, ResponseStatus.ANSWERED)
        self.assertEqual(response.payload["result"], 5)
        self.assertEqual(binding_turn(response), 1)

    def test_same_measure_commitment_still_replaces_pending(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        system.ask("雾渊井的水位是3米。")
        pending = clarification(system)
        self.assertFalse(pending["active"])
        self.assertEqual(pending["closure"], "replaced_by_new_quantity_commitment")

    def test_same_measure_value_update_replaces_pending_stale_evidence(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        system.ask("浚泓闸的水位改为6米。")
        pending = clarification(system)
        self.assertFalse(pending["active"])
        self.assertEqual(pending["closure"], "replaced_by_new_quantity_commitment")

    def test_unrelated_measure_commitment_does_not_replace_pending(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        system.ask("霁滦池的库存是30件。")
        self.assertTrue(clarification(system)["active"])

    def test_unrelated_measure_commitment_on_candidate_entity_does_not_replace(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        system.ask("浚泓闸的水温是14度。")
        self.assertTrue(clarification(system)["active"])

    def test_selection_produces_no_fact_and_does_not_touch_topic(self):
        system = RuleIntelligenceSystem()
        self.seed_clarification(system)
        topic_before = (
            system.session.quantity_topic_entity_key,
            system.session.quantity_topic_measure_key,
            system.session.quantity_topic_turn,
        )
        fact_count = len(system.session.quantity_facts)
        system.ask("第一个。")
        self.assertEqual(len(system.session.quantity_facts), fact_count)
        self.assertEqual(
            (
                system.session.quantity_topic_entity_key,
                system.session.quantity_topic_measure_key,
                system.session.quantity_topic_turn,
            ),
            topic_before,
        )


if __name__ == "__main__":
    unittest.main()
