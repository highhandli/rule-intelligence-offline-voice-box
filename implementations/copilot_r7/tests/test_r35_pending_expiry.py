from __future__ import annotations

import re
import unittest

from rule_core import ConversationSession, Outcome


SOURCE_TURN_PATTERN = re.compile(r"reference_bind:[^;]+;source_turn=(\d+);")


def _ambiguous_level_session() -> ConversationSession:
    session = ConversationSession()
    session.process("霁滦池的水位是5米。")
    session.process("雾渊井的水位是8米。")
    clarification = session.process("水位是多少？")
    if clarification.outcome is not Outcome.NEED_INPUT:
        raise AssertionError("expected an ambiguous water-level query")
    return session


def _source_turns(session: ConversationSession) -> list[int]:
    return [
        int(match.group(1))
        for item in session.last_trace
        if (match := SOURCE_TURN_PATTERN.search(item)) is not None
    ]


class R35PendingExpiryTests(unittest.TestCase):
    def test_group_a_selection_at_window_boundary_is_live(self):
        session = _ambiguous_level_session()
        window = session.pending_clarification_window

        for _ in range(window - 1):
            session.process("嗯")

        self.assertIsNotNone(session.pending_quantity_clarification)
        self.assertEqual(
            session.pending_quantity_clarification.created_turn,
            3,
        )
        answer = session.process("霁滦池的。")

        self.assertEqual(answer.outcome, Outcome.ANSWERED)
        self.assertEqual(answer.message, "5 米")
        self.assertEqual(_source_turns(session), [1])
        self.assertEqual(
            session.closed_quantity_clarifications[-1].reason,
            "answered_by_selection",
        )
        self.assertEqual(
            session.closed_quantity_clarifications[-1].closed_turn,
            3 + window,
        )

    def test_groups_b_and_c_timeout_is_audited_and_late_choice_is_rejected(self):
        session = _ambiguous_level_session()
        window = session.pending_clarification_window

        for _ in range(window + 1):
            session.process("嗯")

        self.assertIsNone(session.pending_quantity_clarification)
        closure = session.closed_quantity_clarifications[-1]
        self.assertEqual(closure.reason, "expired_by_timeout")
        self.assertEqual(closure.created_turn, 3)
        self.assertEqual(closure.closed_turn, 3 + window + 1)

        late_choice = session.process("霁滦池的。")

        self.assertEqual(late_choice.outcome, Outcome.NEED_INPUT)
        self.assertIn("expired", late_choice.message)
        self.assertEqual(_source_turns(session), [])
        self.assertNotIn("5 米", late_choice.message)
        self.assertNotIn("8 米", late_choice.message)
        self.assertTrue(
            any(
                item.startswith(
                    "quantity_clarification_late_choice_rejected:"
                )
                for item in session.last_trace
            )
        )

    def test_group_d_unrelated_commitment_advances_clock_without_replacing(self):
        session = _ambiguous_level_session()
        window = session.pending_clarification_window

        session.process("澄汐池的库存是30件。")
        self.assertIsNotNone(session.pending_quantity_clarification)
        self.assertEqual(
            session.pending_quantity_clarification.created_turn,
            3,
        )
        for _ in range(window):
            session.process("嗯")

        closure = session.closed_quantity_clarifications[-1]
        self.assertEqual(closure.reason, "expired_by_timeout")
        self.assertEqual(closure.closed_turn, 3 + window + 1)
        late_choice = session.process("霁滦池的。")
        self.assertEqual(late_choice.outcome, Outcome.NEED_INPUT)
        self.assertNotIn("5 米", late_choice.message)
        self.assertEqual(_source_turns(session), [])

    def test_unrelated_commitment_inside_window_preserves_pending_choice(self):
        session = _ambiguous_level_session()
        window = session.pending_clarification_window

        session.process("澄汐池的库存是30件。")
        for _ in range(window - 2):
            session.process("嗯")
        answer = session.process("霁滦池的。")

        self.assertEqual(answer.outcome, Outcome.ANSWERED)
        self.assertEqual(answer.message, "5 米")
        self.assertEqual(_source_turns(session), [1])

    def test_same_measure_commitment_replaces_and_records_pending(self):
        session = _ambiguous_level_session()

        session.process("霁滦池的水位改为6米。")

        self.assertIsNone(session.pending_quantity_clarification)
        closure = session.closed_quantity_clarifications[-1]
        self.assertEqual(closure.reason, "replaced_by_commitment")
        self.assertEqual(closure.created_turn, 3)
        self.assertEqual(closure.closed_turn, session.turn)

    def test_new_clarification_replaces_previous_pending_with_audit(self):
        session = _ambiguous_level_session()

        session.process("霁滦池的水温是14度。")
        session.process("雾渊井的水温是19度。")
        response = session.process("水温是多少？")

        self.assertEqual(response.outcome, Outcome.NEED_INPUT)
        closure = session.closed_quantity_clarifications[-1]
        self.assertEqual(closure.reason, "replaced_by_clarification")
        self.assertEqual(closure.created_turn, 3)
        self.assertEqual(closure.closed_turn, 6)
        pending = session.pending_quantity_clarification
        self.assertIsNotNone(pending)
        assert pending is not None
        self.assertEqual(
            pending.measure_key,
            "水温",
        )

    def test_pending_window_must_be_within_legislated_range(self):
        for valid_window in (4, 20):
            with self.subTest(window=valid_window):
                session = ConversationSession(
                    pending_clarification_window=valid_window
                )
                self.assertEqual(
                    session.pending_clarification_window,
                    valid_window,
                )
        for invalid_window in (3, 21):
            with self.subTest(window=invalid_window):
                with self.assertRaises(ValueError):
                    ConversationSession(
                        pending_clarification_window=invalid_window
                    )

    def test_empty_process_calls_still_advance_the_session_clock(self):
        session = _ambiguous_level_session()

        for _ in range(session.pending_clarification_window + 1):
            response = session.process("")
            self.assertEqual(response.outcome, Outcome.NO_EVIDENCE)

        closure = session.closed_quantity_clarifications[-1]
        self.assertEqual(closure.reason, "expired_by_timeout")
        self.assertEqual(
            closure.closed_turn,
            3 + session.pending_clarification_window + 1,
        )


if __name__ == "__main__":
    unittest.main()
