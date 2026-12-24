from __future__ import annotations

import re
import unittest

from rule_core import ConversationSession, Outcome, Response


SOURCE_TURN_PATTERN = re.compile(
    r"reference_bind:[^;]+;source_turn=(\d+);"
)


def _process(
    session: ConversationSession,
    text: str,
) -> tuple[Response, tuple[str, ...], list[dict[str, object]]]:
    response = session.process(text)
    return (
        response,
        session.last_trace,
        list(session.last_quantity_memory_diagnostics),
    )


def _source_turns(trace: tuple[str, ...]) -> list[int]:
    return [
        int(match.group(1))
        for item in trace
        if (match := SOURCE_TURN_PATTERN.search(item)) is not None
    ]


class R35MemoryRestatementTests(unittest.TestCase):
    def test_group_a_exact_restatement_does_not_create_a_fact(self):
        session = ConversationSession()
        _process(session, "瑾川井的水位是5米。")
        _, _, duplicate_diagnostics = _process(
            session,
            "瑾川井的水位是5米。",
        )
        response, trace, _ = _process(
            session,
            "瑾川井的水位是多少？",
        )

        self.assertEqual(len(session.quantitative_facts), 1)
        self.assertEqual(
            duplicate_diagnostics[0]["duplicate_suppression_decision"],
            "suppressed_semantic_duplicate",
        )
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(_source_turns(trace), [1])

    def test_group_b_same_value_wording_variant_is_identity_restatement(self):
        session = ConversationSession()
        _process(session, "瑾川井的水位是5米。")
        _, _, duplicate_diagnostics = _process(
            session,
            "瑾川井水位为5米。",
        )
        response, trace, _ = _process(
            session,
            "瑾川井的水位是多少？",
        )

        self.assertEqual(len(session.quantitative_facts), 1)
        self.assertEqual(
            duplicate_diagnostics[0]["duplicate_suppression_decision"],
            "suppressed_semantic_duplicate",
        )
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(_source_turns(trace), [1])

    def test_group_c_unit_equivalent_value_is_identity_restatement(self):
        session = ConversationSession()
        _process(session, "瑾川井的水位是5米。")
        _, _, duplicate_diagnostics = _process(
            session,
            "瑾川井的水位是500厘米。",
        )
        response, trace, _ = _process(
            session,
            "瑾川井的水位是多少？",
        )

        self.assertEqual(len(session.quantitative_facts), 1)
        self.assertEqual(
            duplicate_diagnostics[0]["duplicate_suppression_decision"],
            "suppressed_semantic_duplicate",
        )
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(_source_turns(trace), [1])
        self.assertEqual(response.message, "5 米")

    def test_group_d_oscillation_keeps_complete_supersession_chain(self):
        session = ConversationSession()
        declarations = (
            "瑾川井的水位是5米。",
            "瑾川井的水位改为7米。",
            "瑾川井的水位改为5米。",
            "瑾川井的水位改为7米。",
            "瑾川井的水位改为5米。",
        )
        for declaration in declarations:
            _process(session, declaration)

        response, trace, _ = _process(
            session,
            "瑾川井的水位是多少？",
        )

        facts = session.quantitative_facts
        self.assertEqual(
            [(fact.turn, str(fact.value), fact.supersedes_turn) for fact in facts],
            [
                (1, "5", None),
                (2, "7", 1),
                (3, "5", 2),
                (4, "7", 3),
                (5, "5", 4),
            ],
        )
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "5 米")
        self.assertEqual(_source_turns(trace), [5])

    def test_group_e_same_value_on_other_entity_does_not_cross_bind(self):
        session = ConversationSession()
        _process(session, "瑾川井的水位是5米。")
        _process(session, "岱岭仓的库存是5件。")
        _process(session, "岱岭仓的库存改为9件。")
        response, trace, _ = _process(
            session,
            "瑾川井的水位是多少？",
        )

        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "5 米")
        self.assertEqual(_source_turns(trace), [1])

    def test_group_f_updates_to_other_measure_do_not_replace_water_level(self):
        session = ConversationSession()
        _process(session, "瑾川井的水位是5米。")
        _process(session, "瑾川井的水温是14度。")
        _process(session, "瑾川井的水温改为16度。")
        level, level_trace, _ = _process(
            session,
            "瑾川井的水位是多少？",
        )
        temperature, temperature_trace, _ = _process(
            session,
            "瑾川井的水温是多少？",
        )

        self.assertEqual(level.message, "5 米")
        self.assertEqual(_source_turns(level_trace), [1])
        self.assertEqual(temperature.message, "16 度")
        self.assertEqual(_source_turns(temperature_trace), [3])

    def test_group_g_queries_do_not_mutate_facts_or_lineage(self):
        session = ConversationSession()
        _process(session, "瑾川井的水位是5米。")
        baseline = [
            (fact.turn, str(fact.value), fact.supersedes_turn)
            for fact in session.quantitative_facts
        ]
        results = [
            _process(session, "瑾川井的水位是多少？")
            for _ in range(3)
        ]

        self.assertEqual(
            [
                (fact.turn, str(fact.value), fact.supersedes_turn)
                for fact in session.quantitative_facts
            ],
            baseline,
        )
        for response, trace, diagnostics in results:
            self.assertEqual(response.outcome, Outcome.ANSWERED)
            self.assertEqual(response.message, "5 米")
            self.assertEqual(_source_turns(trace), [1])
            self.assertEqual(diagnostics, [])


if __name__ == "__main__":
    unittest.main()
