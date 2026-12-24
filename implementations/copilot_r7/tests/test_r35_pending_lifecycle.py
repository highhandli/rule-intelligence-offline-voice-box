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


class R35PendingLifecycleTests(unittest.TestCase):
    def _ambiguous_level_session(self) -> ConversationSession:
        session = ConversationSession()
        session.process("澄汐池的水位是5米。")
        session.process("矶澜仓的水位是8米。")
        response = session.process("水位是多少？")
        self.assertEqual(response.outcome, Outcome.NEED_INPUT)
        self.assertIsNotNone(session.pending_quantity_clarification)
        return session

    def test_group_a_selection_closes_pending_query_and_binds_original_fact(self):
        session = self._ambiguous_level_session()

        answer = session.process("澄汐池的。")

        self.assertEqual(answer.outcome, Outcome.ANSWERED)
        self.assertEqual(answer.message, "5 米")
        self.assertEqual(_source_turns(session), [1])
        self.assertIsNone(session.pending_quantity_clarification)
        self.assertEqual(len(session.quantitative_facts), 2)
        self.assertEqual(
            session.closed_quantity_clarifications[-1].reason,
            "answered_by_selection",
        )
        self.assertEqual(
            session.closed_quantity_clarifications[-1].closed_turn,
            session.turn,
        )

    def test_group_b_cancellation_closes_pending_without_affecting_facts(self):
        session = self._ambiguous_level_session()
        facts_before = tuple(session.quantitative_facts)

        cancelled = session.process("算了")

        self.assertEqual(cancelled.outcome, Outcome.ANSWERED)
        self.assertIsNone(session.pending_quantity_clarification)
        self.assertEqual(tuple(session.quantitative_facts), facts_before)
        self.assertEqual(
            session.closed_quantity_clarifications[-1].reason,
            "cancelled",
        )
        self.assertEqual(
            session.closed_quantity_clarifications[-1].closed_turn,
            session.turn,
        )
        answer = session.process("澄汐池的水位是多少？")
        self.assertEqual(answer.outcome, Outcome.ANSWERED)
        self.assertEqual(_source_turns(session), [1])

    def test_group_c_choice_can_redirect_to_another_candidate(self):
        session = self._ambiguous_level_session()

        answer = session.process("我是问矶澜仓的。")

        self.assertEqual(answer.outcome, Outcome.ANSWERED)
        self.assertEqual(answer.message, "8 米")
        self.assertEqual(_source_turns(session), [2])
        self.assertIsNone(session.pending_quantity_clarification)
        self.assertEqual(len(session.quantitative_facts), 2)

    def test_group_d_correction_is_an_update_to_the_current_topic(self):
        session = ConversationSession()
        session.process("澄汐池的水位是5米。")

        correction = session.process("不对，是7米。")
        answer = session.process("澄汐池的水位是多少？")

        self.assertEqual(correction.outcome, Outcome.NO_EVIDENCE)
        self.assertEqual(len(session.quantitative_facts), 2)
        self.assertEqual(session.quantitative_facts[1].aliases, ("澄汐池",))
        self.assertEqual(session.quantitative_facts[1].measure_label, "水位")
        self.assertEqual(session.quantitative_facts[1].supersedes_turn, 1)
        self.assertEqual(answer.outcome, Outcome.ANSWERED)
        self.assertEqual(answer.message, "7 米")
        self.assertEqual(_source_turns(session), [2])

    def test_group_e_pure_negation_does_not_create_a_quantity_fact(self):
        session = ConversationSession()
        session.process("澄汐池的水位是5米。")

        denial = session.process("水位不是5米。")
        answer = session.process("澄汐池的水位是多少？")

        self.assertEqual(denial.outcome, Outcome.NO_EVIDENCE)
        self.assertEqual(len(session.quantitative_facts), 1)
        self.assertEqual(answer.outcome, Outcome.ANSWERED)
        self.assertEqual(answer.message, "5 米")
        self.assertEqual(_source_turns(session), [1])

    def test_group_f_unrelated_read_query_does_not_kill_pending_choice(self):
        session = self._ambiguous_level_session()

        unrelated = session.process("澄汐池的水温是多少？")
        self.assertEqual(unrelated.outcome, Outcome.NEED_INPUT)
        self.assertIsNotNone(session.pending_quantity_clarification)
        self.assertEqual(len(session.quantitative_facts), 2)

        answer = session.process("澄汐池的。")
        self.assertEqual(answer.outcome, Outcome.ANSWERED)
        self.assertEqual(answer.message, "5 米")
        self.assertEqual(_source_turns(session), [1])
        self.assertIsNone(session.pending_quantity_clarification)

    def test_group_g_full_restatement_keeps_correction_source_turn(self):
        session = ConversationSession()
        session.process("澄汐池的水位是5米。")
        session.process("不对，是7米。")

        repeated = session.process("澄汐池的水位是7米。")
        duplicate_decision = session.last_quantity_memory_diagnostics[0][
            "duplicate_suppression_decision"
        ]
        answer = session.process("澄汐池的水位是多少？")

        self.assertEqual(len(session.quantitative_facts), 2)
        self.assertEqual(duplicate_decision, "suppressed_semantic_duplicate")
        self.assertEqual(repeated.outcome, Outcome.NO_EVIDENCE)
        self.assertEqual(answer.outcome, Outcome.ANSWERED)
        self.assertEqual(answer.message, "7 米")
        self.assertEqual(_source_turns(session), [2])

    def test_new_commitment_replaces_pending_clarification(self):
        session = self._ambiguous_level_session()

        session.process("澄汐池的水位更新为6米。")

        self.assertIsNone(session.pending_quantity_clarification)
        closure = session.closed_quantity_clarifications[-1]
        self.assertEqual(closure.reason, "replaced_by_commitment")
        self.assertEqual(closure.closed_turn, session.turn)
        self.assertEqual(len(session.quantitative_facts), 3)
        self.assertEqual(session.quantitative_facts[-1].supersedes_turn, 1)

    def test_pending_clarification_expires_after_pending_window(self):
        session = self._ambiguous_level_session()

        for _ in range(session.pending_clarification_window + 1):
            session.process("嗯")

        self.assertIsNone(session.pending_quantity_clarification)
        closure = session.closed_quantity_clarifications[-1]
        self.assertEqual(closure.reason, "expired_by_timeout")
        self.assertEqual(closure.created_turn, 3)
        self.assertEqual(closure.closed_turn, session.turn)
        self.assertTrue(
            any(
                item.startswith("quantity_clarification_expired:")
                for item in session.last_trace
            )
        )

    def test_cancellation_with_candidate_or_unrelated_measure_never_answers(self):
        cases = (
            "取消澄汐池的水位。",
            "取消矶澜仓的库存。",
        )
        for utterance in cases:
            with self.subTest(utterance=utterance):
                session = self._ambiguous_level_session()
                facts_before = tuple(session.quantitative_facts)

                result = session.process(utterance)

                self.assertEqual(result.outcome, Outcome.ANSWERED)
                self.assertIn("Cancelled", result.message)
                self.assertNotIn("5 米", result.message)
                self.assertNotIn("8 米", result.message)
                self.assertEqual(_source_turns(session), [])
                self.assertIsNone(session.pending_quantity_clarification)
                self.assertEqual(tuple(session.quantitative_facts), facts_before)

    def test_candidate_mention_in_non_response_input_does_not_close_pending(self):
        cases = (
            "澄汐池的水位已经记录。",
            "矶澜仓的库存需要盘点。",
            "矶澜仓的库存是多少？",
            "请检查澄汐池的水位设备。",
            "不要选澄汐池的。",
        )
        for utterance in cases:
            with self.subTest(utterance=utterance):
                session = self._ambiguous_level_session()
                facts_before = tuple(session.quantitative_facts)

                result = session.process(utterance)

                self.assertNotEqual(result.outcome, Outcome.ANSWERED)
                self.assertIsNotNone(session.pending_quantity_clarification)
                self.assertEqual(tuple(session.quantitative_facts), facts_before)


if __name__ == "__main__":
    unittest.main()
