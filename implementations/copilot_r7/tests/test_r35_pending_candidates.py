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


def _prepare_two_water_levels() -> ConversationSession:
    session = ConversationSession()
    session.process("浚泓闸的水位是5米。")
    session.process("涑霁井的水位是8米。")
    clarification = session.process("水位是多少？")
    if clarification.outcome is not Outcome.NEED_INPUT:
        raise AssertionError("expected an ambiguous water-level query")
    return session


class R35PendingCandidateTests(unittest.TestCase):
    def test_group_a_presents_exact_unique_candidate_entities(self):
        session = _prepare_two_water_levels()
        clarification = session.process("水位是多少？")
        pending = session.pending_quantity_clarification
        self.assertIsNotNone(pending)
        assert pending is not None

        self.assertIn(f"1. {pending.candidates[0]}", clarification.message)
        self.assertIn(f"2. {pending.candidates[1]}", clarification.message)
        self.assertIn("Choose one by name or number.", clarification.message)
        self.assertEqual(
            clarification.message.count("浚泓闸"),
            1,
        )
        self.assertEqual(
            clarification.message.count("涑霁井"),
            1,
        )
        self.assertEqual(
            tuple(
                item.removeprefix("reference candidate: ")
                for item in clarification.evidence
                if item.startswith("reference candidate: ")
            ),
            pending.candidates,
        )
        self.assertEqual(
            set(pending.candidates),
            {"浚泓闸", "涑霁井"},
        )
        self.assertEqual(len(pending.candidates), 2)
        self.assertEqual(
            session.last_quantity_memory_diagnostics,
            [],
        )

    def test_group_b_superseded_values_count_as_one_current_candidate(self):
        session = ConversationSession()
        session.process("浚泓闸的水位是5米。")
        session.process("浚泓闸的水位改为7米。")
        session.process("涑霁井的水位是8米。")

        clarification = session.process("水位是多少？")
        pending = session.pending_quantity_clarification
        self.assertEqual(clarification.outcome, Outcome.NEED_INPUT)
        self.assertIsNotNone(pending)
        assert pending is not None
        self.assertEqual(pending.candidates, ("浚泓闸", "涑霁井"))
        self.assertEqual(
            sum("reference candidate: 浚泓闸" == item for item in clarification.evidence),
            1,
        )
        self.assertNotIn("5米", clarification.message)
        self.assertIn("浚泓闸", clarification.message)
        self.assertIn("涑霁井", clarification.message)

        selected = session.process("浚泓闸的。")
        self.assertEqual(selected.outcome, Outcome.ANSWERED)
        self.assertEqual(selected.message, "7 米")
        self.assertEqual(_source_turns(session), [2])
        self.assertIsNone(session.pending_quantity_clarification)

    def test_group_c_ordinal_selects_the_presented_candidate_order(self):
        session = _prepare_two_water_levels()
        clarification = session.process("水位是多少？")
        pending = session.pending_quantity_clarification
        self.assertIsNotNone(pending)
        assert pending is not None
        expected_alias = pending.candidates[0]
        expected_fact = next(
            fact
            for fact in session.quantitative_facts
            if expected_alias in fact.aliases
        )
        self.assertIn(f"1. {expected_alias}", clarification.message)

        selected = session.process("第一个。")

        self.assertEqual(selected.outcome, Outcome.ANSWERED)
        self.assertEqual(_source_turns(session), [expected_fact.turn])
        self.assertEqual(
            selected.message,
            f"{format(expected_fact.value.normalize(), 'f')} {expected_fact.unit}",
        )

    def test_group_d_yes_confirmation_and_named_choice_share_resolution(self):
        session = _prepare_two_water_levels()

        selected = session.process("是浚泓闸的。")

        self.assertEqual(selected.outcome, Outcome.ANSWERED)
        self.assertEqual(selected.message, "5 米")
        self.assertEqual(_source_turns(session), [1])
        self.assertIsNone(session.pending_quantity_clarification)

    def test_group_e_repeated_query_reprompts_without_guessing(self):
        session = _prepare_two_water_levels()
        original_candidates = session.pending_quantity_clarification.candidates

        repeated = session.process("水位是多少？")

        self.assertEqual(repeated.outcome, Outcome.NEED_INPUT)
        self.assertEqual(_source_turns(session), [])
        self.assertEqual(
            tuple(
                item.removeprefix("reference candidate: ")
                for item in repeated.evidence
                if item.startswith("reference candidate: ")
            ),
            original_candidates,
        )
        self.assertIsNotNone(session.pending_quantity_clarification)
        self.assertEqual(
            session.pending_quantity_clarification.created_turn,
            session.turn,
        )

    def test_group_f_new_clarification_replaces_old_and_owns_choice(self):
        session = _prepare_two_water_levels()
        old_pending = session.pending_quantity_clarification
        self.assertIsNotNone(old_pending)

        session.process("浚泓闸的水温是14度。")
        self.assertIsNotNone(session.pending_quantity_clarification)
        session.process("涑霁井的水温是19度。")
        self.assertIsNotNone(session.pending_quantity_clarification)
        new_clarification = session.process("水温是多少？")

        self.assertEqual(new_clarification.outcome, Outcome.NEED_INPUT)
        self.assertIn(
            "quantity_clarification_closed:replaced_by_clarification",
            session.last_trace,
        )
        self.assertEqual(
            session.closed_quantity_clarifications[-1].reason,
            "replaced_by_clarification",
        )
        new_pending = session.pending_quantity_clarification
        self.assertIsNotNone(new_pending)
        assert new_pending is not None
        self.assertEqual(new_pending.measure_key, "水温")
        self.assertEqual(new_pending.candidates, ("浚泓闸", "涑霁井"))

        selected = session.process("涑霁井的。")
        self.assertEqual(selected.outcome, Outcome.ANSWERED)
        self.assertEqual(selected.message, "19 度")
        self.assertEqual(_source_turns(session), [5])
        self.assertIsNone(session.pending_quantity_clarification)

    def test_group_g_pending_expires_after_declared_turn_window(self):
        session = _prepare_two_water_levels()
        self.assertEqual(session.turn, 3)

        expiration_turns = []
        for _ in range(session.pending_clarification_window + 1):
            session.process("今天天气怎么样")
            if any(
                item.startswith("quantity_clarification_expired:")
                for item in session.last_trace
            ):
                expiration_turns.append(session.turn)

        self.assertEqual(expiration_turns, [14])
        self.assertEqual(session.pending_clarification_window, 10)
        self.assertIsNone(session.pending_quantity_clarification)
        closure = session.closed_quantity_clarifications[-1]
        self.assertEqual(closure.reason, "expired_by_timeout")
        self.assertEqual(closure.closed_turn, 14)
        late_choice = session.process("浚泓闸的。")
        self.assertEqual(late_choice.outcome, Outcome.NEED_INPUT)
        self.assertIn("expired", late_choice.message)
        self.assertEqual(_source_turns(session), [])
        self.assertNotIn("5 米", late_choice.message)
        self.assertNotIn("8 米", late_choice.message)


if __name__ == "__main__":
    unittest.main()
