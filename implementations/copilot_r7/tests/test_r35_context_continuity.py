from __future__ import annotations

import re
import unittest

from rule_core import ConversationSession, Outcome


SOURCE_TURN_PATTERN = re.compile(r"reference_bind:[^;]+;source_turn=(\d+);")


def _source_turns(session: ConversationSession) -> list[int]:
    return [
        int(match.group(1))
        for item in session.last_trace
        if (match := SOURCE_TURN_PATTERN.search(item)) is not None
    ]


class R35ContextContinuityTests(unittest.TestCase):
    def test_group_a_fragment_update_inherits_entity_and_measure(self):
        session = ConversationSession()
        session.process("渌沱桥的水位是5米。")

        updated = session.process("改为7米。")

        self.assertEqual(len(session.quantitative_facts), 2)
        self.assertEqual(session.quantitative_facts[1].aliases, ("渌沱桥",))
        self.assertEqual(session.quantitative_facts[1].measure_label, "水位")
        self.assertEqual(session.quantitative_facts[1].supersedes_turn, 1)
        self.assertEqual(updated.outcome, Outcome.NO_EVIDENCE)

        answer = session.process("渌沱桥的水位是多少？")
        self.assertEqual(answer.outcome, Outcome.ANSWERED)
        self.assertEqual(answer.message, "7 米")
        self.assertEqual(_source_turns(session), [2])

    def test_group_b_omitted_entity_query_uses_topic_entity_and_measure(self):
        session = ConversationSession()
        session.process("渌沱桥的水位是5米。")
        session.process("渌沱桥的水温是14度。")

        answer = session.process("水位是多少？")

        self.assertEqual(answer.outcome, Outcome.ANSWERED)
        self.assertEqual(answer.message, "5 米")
        self.assertEqual(_source_turns(session), [1])

    def test_group_c_omitted_entity_new_measure_keeps_measure_facts_separate(self):
        session = ConversationSession()
        session.process("渌沱桥的水位是5米。")
        session.process("水温是14度。")

        temperature = session.process("渌沱桥的水温是多少？")
        self.assertEqual(temperature.outcome, Outcome.ANSWERED)
        self.assertEqual(temperature.message, "14 度")
        self.assertEqual(_source_turns(session), [2])

        level = session.process("渌沱桥的水位是多少？")
        self.assertEqual(level.outcome, Outcome.ANSWERED)
        self.assertEqual(level.message, "5 米")
        self.assertEqual(_source_turns(session), [1])
        self.assertEqual(len(session.quantitative_facts), 2)
        self.assertEqual(session.quantitative_facts[1].aliases, ("渌沱桥",))

    def test_group_d_fragment_targets_latest_entity_without_touching_old_topic(self):
        session = ConversationSession()
        session.process("渌沱桥的水位是5米。")
        session.process("荻浦舱的库存是12件。")
        session.process("改为9件。")

        inventory = session.process("荻浦舱的库存是多少？")
        self.assertEqual(inventory.outcome, Outcome.ANSWERED)
        self.assertEqual(inventory.message, "9 件")
        self.assertEqual(_source_turns(session), [3])

        level = session.process("渌沱桥的水位是多少？")
        self.assertEqual(level.outcome, Outcome.ANSWERED)
        self.assertEqual(level.message, "5 米")
        self.assertEqual(_source_turns(session), [1])
        self.assertEqual(session.quantitative_facts[2].aliases, ("荻浦舱",))
        self.assertEqual(session.quantitative_facts[2].supersedes_turn, 2)

    def test_group_e_unrelated_query_does_not_change_topic_binding(self):
        session = ConversationSession()
        session.process("渌沱桥的水位是5米。")
        topic_before = session._quantity_topic

        unrelated = session.process("雾苓井的流速是多少？")

        self.assertIn(unrelated.outcome, {Outcome.NEED_INPUT, Outcome.NOT_APPLICABLE})
        self.assertEqual(session._quantity_topic, topic_before)
        self.assertEqual(len(session.quantitative_facts), 1)

        answer = session.process("渌沱桥的水位是多少？")
        self.assertEqual(answer.outcome, Outcome.ANSWERED)
        self.assertEqual(_source_turns(session), [1])

    def test_group_f_multiple_omitted_entity_candidates_are_not_guessed(self):
        session = ConversationSession()
        session.process("渌沱桥的水位是5米。")
        session.process("荻浦舱的水位是8米。")
        facts_before = tuple(session.quantitative_facts)
        topic_before = session._quantity_topic

        answer = session.process("水位是多少？")

        self.assertEqual(answer.outcome, Outcome.NEED_INPUT)
        self.assertIn("reference_ambiguous:omitted_entity_measure", session.last_trace)
        self.assertFalse(
            any(item.startswith("reference_bind:") for item in session.last_trace)
        )
        self.assertEqual(tuple(session.quantitative_facts), facts_before)
        self.assertEqual(session._quantity_topic, topic_before)
        self.assertEqual(len(answer.evidence), 2)

    def test_group_g_fragment_then_full_restatement_keeps_fragment_source(self):
        session = ConversationSession()
        session.process("渌沱桥的水位是5米。")
        session.process("改为7米。")
        repeated = session.process("渌沱桥的水位是7米。")

        self.assertEqual(len(session.quantitative_facts), 2)
        self.assertEqual(
            repeated.outcome,
            Outcome.NO_EVIDENCE,
        )
        self.assertEqual(
            session.last_quantity_memory_diagnostics[0][
                "duplicate_suppression_decision"
            ],
            "suppressed_semantic_duplicate",
        )

        answer = session.process("渌沱桥的水位是多少？")
        self.assertEqual(answer.outcome, Outcome.ANSWERED)
        self.assertEqual(answer.message, "7 米")
        self.assertEqual(_source_turns(session), [2])

    def test_unbound_fragment_is_not_written_as_an_isolated_fact(self):
        session = ConversationSession()

        session.process("改为7米。")

        self.assertEqual(session.quantitative_facts, [])
        self.assertEqual(
            session.last_quantity_memory_diagnostics[0]["skip_reason"],
            "missing_entity_binding",
        )

    def test_incompatible_fragment_unit_does_not_inherit_measure_topic(self):
        session = ConversationSession()
        session.process("渌沱桥的水位是5米。")

        session.process("改为5米每秒。")

        self.assertEqual(len(session.quantitative_facts), 1)
        self.assertEqual(session._quantity_topic.entity, "渌沱桥")
        self.assertEqual(session._quantity_topic.measure_label, "水位")


if __name__ == "__main__":
    unittest.main()
