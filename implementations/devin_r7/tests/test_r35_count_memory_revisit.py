import unittest

from ruleintel.core import ResponseStatus
from ruleintel.system import RuleIntelligenceSystem


class R35CountMemoryRevisitTests(unittest.TestCase):
    def test_revisited_superseded_count_value_establishes_new_current_fact(self):
        system = RuleIntelligenceSystem()
        steps = [
            "画面中人物的数量=14个。",
            "人物的数量是多少？",
            "画面中人物的数量=13个。",
            "人物的数量是多少？",
            "画面中人物的数量=14个。",
            "人物的数量是多少？",
            "画面中人物的数量=14个。",
            "人物的数量是多少？",
        ]
        responses = [system.ask(text) for text in steps]

        expected = {
            1: (14, 1),
            3: (13, 3),
            5: (14, 5),
            7: (14, 5),
        }
        for response_index, (value, source_turn) in expected.items():
            response = responses[response_index]
            self.assertEqual(response.status, ResponseStatus.ANSWERED, steps[response_index])
            self.assertEqual(response.payload.get("result"), value, steps[response_index])
            chain = response.payload.get("reference_resolution_chain") or []
            self.assertTrue(chain, steps[response_index])
            self.assertEqual(chain[0].get("source_turn"), source_turn, steps[response_index])

        facts = system.session.quantity_facts
        self.assertEqual(
            [(fact.value, fact.turn, fact.active) for fact in facts],
            [(14, 1, False), (13, 3, False), (14, 5, True)],
        )
        self.assertEqual(len(system.session.quantity_conflicts), 2)
        self.assertEqual(
            [row["new"]["source_turn"] for row in system.session.quantity_conflicts],
            [3, 5],
        )
        latest_lineage = facts[-1].superseded
        self.assertEqual(
            [(row["value"], row["source_turn"]) for row in latest_lineage],
            [(13, 3), (14, 1)],
        )

        duplicates = system.session.quantity_duplicate_observations
        self.assertEqual(len(duplicates), 1)
        self.assertEqual(duplicates[0]["fact_id"], facts[-1].fact_id)
        self.assertEqual(duplicates[0]["first_turn"], 5)
        self.assertEqual(duplicates[0]["repeated_turn"], 7)
        self.assertEqual(
            duplicates[0]["policy"],
            "exact_restatement_is_identity_not_a_new_temporal_observation",
        )

    def test_video_style_count_oscillation_revisits_multiple_superseded_values(self):
        system = RuleIntelligenceSystem()
        observed_values = [14, 13, 14, 20, 19, 19, 17, 23, 19]
        expected_source_turns = [1, 3, 5, 7, 9, 9, 13, 15, 17]
        responses = []
        for value in observed_values:
            system.ask(f"画面中人物的数量={value}个。")
            responses.append(system.ask("人物的数量是多少？"))

        for index, (value, source_turn) in enumerate(zip(observed_values, expected_source_turns), start=1):
            response = responses[index - 1]
            self.assertEqual(response.status, ResponseStatus.ANSWERED, index)
            self.assertEqual(response.payload.get("result"), value, index)
            self.assertEqual(response.payload["reference_resolution_chain"][0]["source_turn"], source_turn, index)

        self.assertEqual(
            [(fact.value, fact.turn, fact.active) for fact in system.session.quantity_facts],
            [
                (14, 1, False),
                (13, 3, False),
                (14, 5, False),
                (20, 7, False),
                (19, 9, False),
                (17, 13, False),
                (23, 15, False),
                (19, 17, True),
            ],
        )
        self.assertEqual(len(system.session.quantity_conflicts), 7)
        duplicates = system.session.quantity_duplicate_observations
        self.assertEqual(len(duplicates), 1)
        self.assertEqual((duplicates[0]["first_turn"], duplicates[0]["repeated_turn"]), (9, 11))

    def test_revisit_repair_is_not_count_surface_specific(self):
        system = RuleIntelligenceSystem()
        system.ask("㐀㐁的长度是5米。")
        first = system.ask("㐀㐁的长度是多少")
        system.ask("㐀㐁的长度是7米。")
        second = system.ask("㐀㐁的长度是多少")
        system.ask("㐀㐁的长度是5米。")
        revisited = system.ask("㐀㐁的长度是多少")

        self.assertEqual((first.payload.get("result"), first.payload["reference_resolution_chain"][0]["source_turn"]), (5, 1))
        self.assertEqual((second.payload.get("result"), second.payload["reference_resolution_chain"][0]["source_turn"]), (7, 3))
        self.assertEqual(revisited.status, ResponseStatus.ANSWERED)
        self.assertEqual(revisited.payload.get("result"), 5)
        self.assertEqual(revisited.payload["reference_resolution_chain"][0]["source_turn"], 5)
        self.assertEqual(
            [(fact.value, fact.turn, fact.active) for fact in system.session.quantity_facts],
            [(5, 1, False), (7, 3, False), (5, 5, True)],
        )


if __name__ == "__main__":
    unittest.main()
