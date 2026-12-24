from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import r34_continuous_replay as replay_module
from r34_continuous_replay import (
    AUTHORED_STREAM,
    _authored_items,
    _generated_clause_binding_items,
    _generated_difference_variation_items,
    _generated_gap_question_items,
    _read_items,
    _replay,
    _validate_order,
)
from rule_core import ConversationSession, Outcome


class R34ContinuousReplayTests(unittest.TestCase):
    def test_transition_report_streams_common_rows_and_keeps_migrations_unscored(self):
        baseline = {
            "id": "h33-0001",
            "outcome": "no_evidence",
            "semantic_route": None,
            "answer_value": None,
            "answer_unit": None,
            "refusal_boundary": "decline_without_evidence",
            "source_turns": [],
            "binding_diagnostics": [],
        }
        after = {
            **baseline,
            "outcome": "need_input",
            "refusal_boundary": "clarify",
        }
        authored = {
            **baseline,
            "id": "r34-synth-0001",
            "outcome": "answered",
            "semantic_route": "difference",
            "answer_value": "5",
            "answer_unit": "ppm",
            "refusal_boundary": "answered",
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            before_root = root / replay_module.BEFORE_RUN_ID
            run_dir = root / "run"
            for name in ("r33_5000", "r34_authored"):
                (before_root / name).mkdir(parents=True)
                (run_dir / name).mkdir(parents=True)

            def write_rows(path, rows):
                path.write_text(
                    "".join(
                        json.dumps(row, sort_keys=True) + "\n"
                        for row in rows
                    ),
                    encoding="utf-8",
                )

            write_rows(before_root / "r33_5000" / "rows.jsonl", [baseline])
            write_rows(
                run_dir / "r33_5000" / "rows.jsonl",
                [after, {**after, "id": "h33-0002"}],
            )
            write_rows(
                before_root / "r34_authored" / "rows.jsonl",
                [authored],
            )
            write_rows(
                run_dir / "r34_authored" / "rows.jsonl",
                [authored, {**authored, "id": "r34-synth-0002"}],
            )
            with patch.object(replay_module, "OUTPUT_ROOT", root):
                replay_module._write_behavior_transitions(run_dir)
            report = json.loads(
                (run_dir / "behavior_transitions_unscored.json").read_text(
                    encoding="utf-8"
                )
            )

        self.assertEqual(report["scoring"], "unscored")
        r33 = report["streams"]["r33_5000"]
        self.assertEqual(r33["rows_compared"], 1)
        self.assertEqual(r33["new_rows_after_only"], ["h33-0002"])
        self.assertEqual(r33["outcome_migrations_unscored"][0]["rows"], 1)
        self.assertTrue(r33["rows"][0]["changed"])
        authored_report = report["streams"]["r34_authored"]
        self.assertEqual(
            authored_report["new_rows_after_only"],
            ["r34-synth-0002"],
        )
        self.assertFalse(authored_report["rows"][0]["changed"])

    def test_replay_writes_ordered_rows_from_one_session_without_source_text(self):
        items = [
            {"id": "r34-synth-0001", "text": "请登记：㐀井的长度读数是7厘米"},
            {"id": "r34-synth-0002", "text": "请报告㐀井的长度"},
        ]
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary) / "stream"
            summary = _replay(
                items,
                output_dir,
                "test_continuous",
                "r34-synth-",
                2,
            )
            rows = [
                json.loads(line)
                for line in (output_dir / "rows.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]

        self.assertEqual([row["turn"] for row in rows], [1, 2])
        self.assertEqual(
            [row["id"] for row in rows],
            ["r34-synth-0001", "r34-synth-0002"],
        )
        self.assertEqual(summary["session"]["session_instances"], 1)
        self.assertEqual(summary["session"]["resets_within_stream"], 0)
        self.assertEqual(summary["session"]["turns_final"], 2)
        self.assertIn("answer_value", rows[1])
        self.assertIn("refusal_boundary", rows[1])
        self.assertIn("semantic_route", rows[1])
        self.assertTrue(
            any(
                item.startswith("quantity_fact_recorded:turn=1;")
                for item in rows[0]["memory_write_diagnostics"]
            )
        )
        memory_binding = rows[0]["memory_binding_evidence"][0]
        self.assertEqual(memory_binding["canonical_entity_alias"], "㐀井")
        self.assertEqual(memory_binding["canonical_measure_key"], "长度")
        self.assertTrue(
            memory_binding["identity_assertions"][
                "entity_slice_equals_canonical_alias"
            ]
        )
        self.assertTrue(
            memory_binding["identity_assertions"][
                "measure_slice_canonicalizes_to_key"
            ]
        )
        self.assertTrue(memory_binding["written"])
        self.assertEqual(rows[1]["source_turns"], [1])
        self.assertGreater(
            summary["control_counts"]["quantity_facts_recorded"],
            0,
        )
        self.assertNotIn("text", rows[1])
        self.assertNotIn("family", rows[1])

    def test_order_validator_rejects_reordered_or_missing_rows(self):
        rows = [
            {"id": "h33-0001", "text": "a"},
            {"id": "h33-0003", "text": "c"},
        ]
        with self.assertRaisesRegex(ValueError, "discontinuity"):
            _validate_order(rows, "h33-", 2)

    def test_authored_stream_proves_exact_bindings_across_delayed_turns(self):
        items = _authored_items()
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary) / "stream"
            summary = _replay(
                items,
                output_dir,
                "authored_continuous",
                "r34-synth-",
                len(items),
            )
            rows = {
                row["id"]: row
                for row in (
                    json.loads(line)
                    for line in (output_dir / "rows.jsonl")
                    .read_text(encoding="utf-8")
                    .splitlines()
                )
            }

        self.assertEqual(summary["session"]["session_instances"], 1)
        self.assertEqual(summary["session"]["resets_within_stream"], 0)
        self.assertEqual(summary["rows_processed"], len(items))
        declaration = rows["r34-synth-0063"]["memory_binding_evidence"][0]
        self.assertEqual(declaration["canonical_entity_alias"], "㐀井")
        self.assertEqual(declaration["canonical_measure_key"], "长度")
        self.assertTrue(declaration["written"])
        self.assertTrue(
            declaration["identity_assertions"][
                "entity_slice_equals_canonical_alias"
            ]
        )
        self.assertEqual(
            rows["r34-synth-0065"]["source_turns"],
            [63],
        )
        self.assertEqual(
            set(rows["r34-synth-0067"]["source_turns"]),
            {63, 66},
        )
        self.assertIn(68, rows["r34-synth-0070"]["source_turns"])
        self.assertEqual(rows["r34-synth-0020"]["outcome"], "answered")
        self.assertNotEqual(rows["r34-synth-0021"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0029"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0030"]["outcome"], "answered")
        self.assertNotEqual(rows["r34-synth-0028"]["outcome"], "answered")
        self.assertNotEqual(rows["r34-synth-0031"]["outcome"], "answered")
        self.assertEqual(
            rows["r34-synth-0064"]["memory_binding_evidence"],
            [],
        )
        self.assertNotEqual(
            rows["r34-synth-0071"]["outcome"],
            "answered",
        )
        self.assertNotEqual(
            rows["r34-synth-0073"]["outcome"],
            "answered",
        )
        self.assertNotEqual(
            rows["r34-synth-0080"]["outcome"],
            "answered",
        )

        declaration_rows = rows["r34-synth-0559"]
        self.assertEqual(
            [
                item["canonical_entity_alias"]
                for item in declaration_rows["memory_binding_evidence"]
            ],
            ["𫵷", "𫶷"],
        )
        self.assertTrue(
            all(
                item["written"]
                and item["canonical_measure_key"] == "长度"
                and item["identity_assertions"][
                    "entity_slice_equals_canonical_alias"
                ]
                for item in declaration_rows["memory_binding_evidence"]
            )
        )
        self.assertEqual(
            rows["r34-synth-0560"]["memory_write_diagnostics"],
            [],
        )
        for row_id in ("r34-synth-0561", "r34-synth-0562"):
            self.assertEqual(rows[row_id]["outcome"], "answered")
            self.assertEqual(rows[row_id]["answer_value"], "8")
            self.assertEqual(rows[row_id]["answer_unit"], "米")
            self.assertEqual(rows[row_id]["source_turns"], [559])
        difference_row = rows["r34-synth-0563"]
        self.assertEqual(difference_row["outcome"], "answered")
        self.assertEqual(difference_row["semantic_route"], "difference")
        self.assertEqual(difference_row["answer_value"], "7")
        self.assertEqual(difference_row["answer_unit"], "千克")
        for row_id, unit in (
            ("r34-synth-0564", "件"),
            ("r34-synth-0565", "件"),
            ("r34-synth-0566", "千克"),
        ):
            self.assertEqual(rows[row_id]["outcome"], "answered")
            self.assertEqual(rows[row_id]["semantic_route"], "change_net")
            self.assertEqual(rows[row_id]["answer_value"], "23")
            self.assertEqual(rows[row_id]["answer_unit"], unit)
        wrapped_declaration = rows["r34-synth-0086"]["memory_binding_evidence"][0]
        self.assertEqual(
            wrapped_declaration["canonical_entity_alias"],
            "㐀井",
        )
        self.assertEqual(
            wrapped_declaration["canonical_measure_key"],
            "长度",
        )
        self.assertFalse(wrapped_declaration["written"])
        self.assertEqual(
            wrapped_declaration["duplicate_suppression_decision"],
            "suppressed_semantic_duplicate",
        )
        self.assertEqual(
            wrapped_declaration["turn_ordering"]["duplicate_match_turn"],
            68,
        )
        self.assertTrue(
            wrapped_declaration["identity_assertions"][
                "entity_slice_equals_canonical_alias"
            ]
        )
        self.assertIn(68, rows["r34-synth-0088"]["source_turns"])
        self.assertNotIn(86, rows["r34-synth-0088"]["source_turns"])
        self.assertTrue(
            any(
                item.startswith("reference_superseded_excluded:")
                for item in rows["r34-synth-0088"]["binding_diagnostics"]
            )
        )
        self.assertNotEqual(rows["r34-synth-0090"]["outcome"], "answered")
        self.assertNotEqual(rows["r34-synth-0091"]["outcome"], "answered")
        self.assertNotEqual(rows["r34-synth-0094"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0095"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0095"]["source_turns"], [92])
        self.assertEqual(rows["r34-synth-0096"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0096"]["answer_value"], "5")
        self.assertEqual(rows["r34-synth-0097"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0097"]["answer_value"], "4")
        self.assertNotEqual(rows["r34-synth-0098"]["outcome"], "answered")
        self.assertIn(
            "semantic_difference_declined:unresolved_or_incompatible_operands",
            rows["r34-synth-0098"]["boundary_diagnostics"],
        )
        self.assertTrue(
            all(
                not item["written"]
                and item["skip_reason"] == "question_operand_not_declaration"
                for item in rows["r34-synth-0099"]["memory_binding_evidence"]
            )
        )
        self.assertEqual(rows["r34-synth-0100"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0100"]["answer_value"], "2.4")
        self.assertEqual(rows["r34-synth-0100"]["source_turns"], [92])
        mixed_declaration = rows["r34-synth-0101"]["memory_binding_evidence"]
        self.assertEqual(len(mixed_declaration), 1)
        self.assertEqual(
            mixed_declaration[0]["canonical_entity_alias"],
            "梨汀点",
        )
        self.assertFalse(mixed_declaration[0]["written"])
        self.assertEqual(
            mixed_declaration[0]["duplicate_suppression_decision"],
            "suppressed_semantic_duplicate",
        )
        self.assertEqual(
            mixed_declaration[0]["turn_ordering"]["duplicate_match_turn"],
            92,
        )
        self.assertIn(92, rows["r34-synth-0102"]["source_turns"])
        self.assertFalse(
            any(
                item.startswith(
                    "reference_superseded_excluded:alias=梨汀点;source_turn=92;"
                )
                for item in rows["r34-synth-0102"]["binding_diagnostics"]
            )
        )
        self.assertEqual(rows["r34-synth-0105"]["outcome"], "answered")
        self.assertEqual(
            set(rows["r34-synth-0105"]["source_turns"]),
            {103, 104},
        )
        self.assertEqual(rows["r34-synth-0106"]["outcome"], "answered")
        self.assertEqual(
            set(rows["r34-synth-0106"]["source_turns"]),
            {103, 104},
        )
        self.assertNotEqual(rows["r34-synth-0107"]["outcome"], "answered")
        self.assertIsNone(rows["r34-synth-0107"]["answer_value"])
        self.assertEqual(rows["r34-synth-0108"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0108"]["answer_value"], "4")
        self.assertEqual(rows["r34-synth-0108"]["answer_unit"], "厘米")
        self.assertNotEqual(rows["r34-synth-0109"]["outcome"], "answered")
        self.assertEqual(
            rows["r34-synth-0113"]["outcome"],
            "answered",
        )
        self.assertEqual(rows["r34-synth-0113"]["answer_value"], "5.5")
        self.assertEqual(
            set(rows["r34-synth-0113"]["source_turns"]),
            {110, 111, 112},
        )
        aggregate_bindings = [
            item
            for item in rows["r34-synth-0113"]["binding_diagnostics"]
            if item.startswith("reference_bind:")
        ]
        self.assertEqual(len(aggregate_bindings), 3)
        self.assertNotEqual(rows["r34-synth-0114"]["outcome"], "answered")
        self.assertIsNone(rows["r34-synth-0114"]["answer_value"])
        self.assertTrue(
            all(
                not item["written"]
                and item["skip_reason"] == "question_operand_not_declaration"
                for item in rows["r34-synth-0115"]["memory_binding_evidence"]
            )
        )
        self.assertNotEqual(rows["r34-synth-0116"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0118"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0118"]["answer_value"], "4")
        self.assertTrue(
            all(not item["written"] for item in rows["r34-synth-0118"]["memory_binding_evidence"])
        )
        self.assertEqual(rows["r34-synth-0119"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0119"]["answer_value"], "2")
        self.assertEqual(rows["r34-synth-0119"]["source_turns"], [117])
        self.assertTrue(
            any(
                item.startswith("reference_superseded_excluded:")
                and "source_turn=120" in item
                and "latest_turn=122" in item
                for item in rows["r34-synth-0123"]["binding_diagnostics"]
            )
        )
        self.assertEqual(rows["r34-synth-0123"]["answer_value"], "350")
        self.assertEqual(rows["r34-synth-0124"]["outcome"], "answered")
        self.assertEqual(
            rows["r34-synth-0125"]["outcome"],
            "premise_contradiction",
        )
        self.assertIsNone(rows["r34-synth-0125"]["answer_value"])
        for row_id in (
            "r34-synth-0126",
            "r34-synth-0127",
            "r34-synth-0128",
            "r34-synth-0129",
        ):
            with self.subTest(row_id=row_id):
                row = rows[row_id]
                self.assertEqual(row["outcome"], "answered")
                self.assertEqual(row["answer_value"], "3.5")
                bindings = [
                    item
                    for item in row["binding_diagnostics"]
                    if item.startswith("reference_bind:")
                ]
                self.assertEqual(len(bindings), 2)
                self.assertEqual(set(row["source_turns"]), {103, 104})

        missing_aggregate = rows["r34-synth-0130"]
        self.assertNotEqual(missing_aggregate["outcome"], "answered")
        self.assertIsNone(missing_aggregate["answer_value"])
        arithmetic_task = rows["r34-synth-0131"]
        self.assertTrue(
            all(
                not item["written"]
                for item in arithmetic_task["memory_binding_evidence"]
            )
        )
        self.assertFalse(
            any(
                item.startswith("quantity_fact_recorded:")
                for item in arithmetic_task["memory_write_diagnostics"]
            )
        )
        self.assertNotEqual(rows["r34-synth-0132"]["outcome"], "answered")

        framed_declaration = rows["r34-synth-0134"]["memory_binding_evidence"][0]
        self.assertEqual(
            framed_declaration["canonical_entity_alias"],
            "栎湖点",
        )
        self.assertEqual(
            framed_declaration["canonical_measure_key"],
            "长度",
        )
        self.assertFalse(framed_declaration["written"])
        self.assertEqual(
            framed_declaration["duplicate_suppression_decision"],
            "suppressed_semantic_duplicate",
        )
        self.assertEqual(
            framed_declaration["turn_ordering"]["duplicate_match_turn"],
            133,
        )
        self.assertTrue(
            framed_declaration["identity_assertions"][
                "entity_slice_equals_canonical_alias"
            ]
        )
        self.assertTrue(
            framed_declaration["identity_assertions"][
                "measure_slice_canonicalizes_to_key"
            ]
        )
        self.assertEqual(rows["r34-synth-0136"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0136"]["answer_value"], "2")
        self.assertIn(133, rows["r34-synth-0136"]["source_turns"])

        updated_declaration = rows["r34-synth-0137"]["memory_binding_evidence"][0]
        self.assertEqual(
            updated_declaration["canonical_entity_alias"],
            "栎湖点",
        )
        self.assertEqual(updated_declaration["canonical_measure_key"], "长度")
        self.assertTrue(updated_declaration["explicit_update"])
        self.assertTrue(updated_declaration["written"])
        latest = rows["r34-synth-0139"]
        self.assertEqual(latest["outcome"], "answered")
        self.assertEqual(latest["answer_value"], "350")
        self.assertIn(137, latest["source_turns"])
        self.assertTrue(
            any(
                item.startswith(
                    "reference_superseded_excluded:alias=栎湖点;"
                    "source_turn=133;latest_turn=137;"
                )
                for item in latest["binding_diagnostics"]
            )
        )

        temperature = rows["r34-synth-0140"]["memory_binding_evidence"][0]
        self.assertEqual(temperature["canonical_entity_alias"], "嶙谷台")
        self.assertEqual(temperature["canonical_measure_key"], "温度")
        self.assertTrue(temperature["written"])
        self.assertEqual(rows["r34-synth-0141"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0141"]["source_turns"], [140])
        entity_side = rows["r34-synth-0142"]["memory_binding_evidence"][0]
        self.assertEqual(
            entity_side["canonical_entity_alias"],
            "竹岭台",
        )
        self.assertEqual(entity_side["canonical_measure_key"], "长度")
        self.assertTrue(entity_side["written"])
        self.assertTrue(
            entity_side["identity_assertions"][
                "entity_slice_equals_canonical_alias"
            ]
        )
        self.assertEqual(rows["r34-synth-0143"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0143"]["answer_value"], "90")
        self.assertEqual(rows["r34-synth-0143"]["source_turns"], [142])
        self.assertEqual(rows["r34-synth-0144"]["outcome"], "answered")
        self.assertEqual(
            rows["r34-synth-0145"]["outcome"],
            "premise_contradiction",
        )
        self.assertIsNone(rows["r34-synth-0145"]["answer_value"])

        for row_id, expected_value, source_turn in (
            ("r34-synth-0150", "3", 149),
            ("r34-synth-0155", "5", 154),
            ("r34-synth-0158", "90", 157),
            ("r34-synth-0161", "8", 160),
        ):
            with self.subTest(row_id=row_id):
                row = rows[row_id]
                self.assertEqual(row["outcome"], "answered")
                self.assertEqual(row["answer_value"], expected_value)
                self.assertIn(source_turn, row["source_turns"])

        for row_id, expected_turn, expected_update, expected_latest in (
            ("r34-synth-0146", 146, True, 146),
            ("r34-synth-0147", 147, False, 147),
            ("r34-synth-0148", 148, True, 148),
            ("r34-synth-0149", 149, False, 149),
            ("r34-synth-0152", 152, True, 152),
            ("r34-synth-0153", 153, False, 153),
            ("r34-synth-0154", 154, True, 154),
            ("r34-synth-0157", 157, True, 157),
            ("r34-synth-0160", 160, False, 160),
        ):
            with self.subTest(row_id=row_id):
                diagnostic = rows[row_id]["memory_binding_evidence"][0]
                self.assertIsNotNone(diagnostic["raw_entity_span"])
                self.assertIsNotNone(diagnostic["raw_measure_span"])
                self.assertTrue(diagnostic["identity_assertions"][
                    "entity_slice_equals_canonical_alias"
                ])
                self.assertTrue(diagnostic["identity_assertions"][
                    "measure_slice_canonicalizes_to_key"
                ])
                self.assertEqual(diagnostic["source_turn"], expected_turn)
                self.assertEqual(
                    diagnostic["explicit_update"],
                    expected_update,
                )
                self.assertEqual(
                    diagnostic["turn_ordering"]["latest_turn_after_write"],
                    expected_latest,
                )

        for row_id, supersedes_turn in (
            ("r34-synth-0148", 147),
            ("r34-synth-0149", 148),
            ("r34-synth-0153", 152),
            ("r34-synth-0154", 153),
        ):
            diagnostic = rows[row_id]["memory_binding_evidence"][0]
            self.assertTrue(diagnostic["written"])
            self.assertEqual(
                diagnostic["duplicate_suppression_decision"],
                "not_suppressed",
            )
            self.assertEqual(
                diagnostic["turn_ordering"]["latest_turn_after_write"],
                int(row_id[-4:]),
            )
            self.assertEqual(
                diagnostic["turn_ordering"]["supersedes_turn"],
                supersedes_turn,
            )
        self.assertTrue(
            any(
                item.startswith("reference_bind:") and "source_turn=149" in item
                for item in rows["r34-synth-0150"]["binding_diagnostics"]
            )
        )
        self.assertTrue(
            any(
                item.startswith(
                    "reference_superseded_excluded:alias=折岚线;"
                    "source_turn=146;latest_turn=149;"
                )
                for item in rows["r34-synth-0150"]["binding_diagnostics"]
            )
        )
        for row_id, latest_turn, supersedes_turn in (
            ("r34-synth-0153", 153, 152),
            ("r34-synth-0154", 154, 153),
        ):
            diagnostic = rows[row_id]["memory_binding_evidence"][0]
            self.assertTrue(diagnostic["written"])
            self.assertEqual(
                diagnostic["duplicate_suppression_decision"],
                "not_suppressed",
            )
            self.assertEqual(
                diagnostic["turn_ordering"]["latest_turn_after_write"],
                latest_turn,
            )
            self.assertEqual(
                diagnostic["turn_ordering"]["supersedes_turn"],
                supersedes_turn,
            )

        attention = rows["r34-synth-0162"]["memory_binding_evidence"][0]
        self.assertEqual(attention["canonical_entity_alias"], "晖屿台")
        self.assertEqual(attention["canonical_measure_key"], "长度")
        self.assertTrue(attention["written"])
        self.assertTrue(
            attention["identity_assertions"][
                "entity_slice_equals_canonical_alias"
            ]
        )
        self.assertEqual(rows["r34-synth-0163"]["answer_value"], "7")
        self.assertEqual(rows["r34-synth-0164"]["answer_value"], "7")

        for row_id in (
            "r34-synth-0165",
            "r34-synth-0166",
            "r34-synth-0167",
            "r34-synth-0168",
        ):
            row = rows[row_id]
            self.assertEqual(row["outcome"], "answered")
            self.assertEqual(row["answer_value"], "3.5")
            self.assertEqual(set(row["source_turns"]), {103, 104})
            self.assertEqual(
                len(
                    [
                        item
                        for item in row["binding_diagnostics"]
                        if item.startswith("reference_bind:")
                    ]
                ),
                2,
            )
        for row_id in ("r34-synth-0169", "r34-synth-0170"):
            self.assertNotEqual(rows[row_id]["outcome"], "answered")
            self.assertIsNone(rows[row_id]["answer_value"])

        self.assertEqual(rows["r34-synth-0171"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0171"]["answer_value"], "40")
        self.assertEqual(
            rows["r34-synth-0172"]["outcome"],
            "premise_contradiction",
        )
        self.assertIsNone(rows["r34-synth-0172"]["answer_value"])
        self.assertEqual(rows["r34-synth-0173"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0173"]["answer_value"], "3")
        self.assertEqual(
            {
                item["canonical_entity_alias"]
                for item in rows["r34-synth-0173"]["memory_binding_evidence"]
            },
            {"枯汀绳", "云岸尺"},
        )
        self.assertTrue(
            all(
                item["written"]
                for item in rows["r34-synth-0173"]["memory_binding_evidence"]
            )
        )
        self.assertEqual(rows["r34-synth-0174"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0174"]["answer_value"], "5")
        self.assertEqual(rows["r34-synth-0174"]["source_turns"], [173])

        for row_id, value, semantics in (
            ("r34-synth-0212", "3", "signed_delta_sum"),
            ("r34-synth-0214", "0", "signed_delta_sum"),
            ("r34-synth-0215", "5", "sum_positive_delta_magnitudes"),
            ("r34-synth-0216", "2", "sum_negative_delta_magnitudes"),
            ("r34-synth-0217", "23", "baseline_plus_signed_deltas"),
            ("r34-synth-0219", "3", "signed_delta_sum"),
        ):
            with self.subTest(row_id=row_id):
                row = rows[row_id]
                self.assertEqual(row["outcome"], "answered")
                self.assertEqual(row["answer_value"], value)
                self.assertTrue(
                    any(
                        item.startswith("change sequence roles: baseline=")
                        and "signed_delta=" in item
                        for item in row["semantic_evidence"]
                    )
                )
                self.assertIn(
                    f"change aggregate semantics: {semantics}",
                    row["semantic_evidence"],
                )

        for row_id in ("r34-synth-0213", "r34-synth-0218"):
            with self.subTest(row_id=row_id):
                self.assertEqual(
                    rows[row_id]["outcome"],
                    "premise_contradiction",
                )
                self.assertIsNone(rows[row_id]["answer_value"])
                self.assertIn(
                    "premise_truth_report",
                    rows[row_id]["boundary_diagnostics"],
                )
                self.assertTrue(
                    any(
                        "outcome=conflict" in item and "signed_net=" in item
                        for item in rows[row_id]["semantic_evidence"]
                    )
                )

        self.assertEqual(rows["r34-synth-0220"]["answer_value"], "1.5")
        self.assertEqual(rows["r34-synth-0221"]["answer_value"], "4")
        for row_id in ("r34-synth-0224", "r34-synth-0225"):
            row = rows[row_id]
            self.assertEqual(row["outcome"], "answered")
            self.assertEqual(row["answer_value"], "11")
            self.assertEqual(row["source_turns"], [222, 223])
        self.assertEqual(rows["r34-synth-0226"]["answer_value"], "3")
        self.assertEqual(
            rows["r34-synth-0227"]["outcome"],
            "premise_contradiction",
        )
        self.assertEqual(
            rows["r34-synth-0228"]["outcome"],
            "premise_contradiction",
        )
        self.assertIsNone(rows["r34-synth-0228"]["answer_value"])
        self.assertNotEqual(rows["r34-synth-0229"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0230"]["outcome"], "not_applicable")
        self.assertFalse(
            any(
                item.startswith("quantity_fact_recorded:")
                for item in rows["r34-synth-0230"]["memory_write_diagnostics"]
            )
        )
        self.assertEqual(rows["r34-synth-0231"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0231"]["answer_value"], "-3")
        self.assertIn(
            "change aggregate semantics: signed_delta_sum",
            rows["r34-synth-0231"]["semantic_evidence"],
        )
        unresolved_change = rows["r34-synth-0232"]
        self.assertEqual(unresolved_change["outcome"], "need_input")
        self.assertIsNone(unresolved_change["answer_value"])
        self.assertIn(
            "semantic_resolution:change_sequence_unresolved",
            unresolved_change["boundary_diagnostics"],
        )
        self.assertFalse(
            any(
                item.startswith("sum_operands:")
                for item in unresolved_change["boundary_diagnostics"]
            )
        )
        directional_net = rows["r34-synth-0233"]
        self.assertEqual(directional_net["outcome"], "answered")
        self.assertEqual(directional_net["answer_value"], "-3")
        self.assertEqual(directional_net["answer_unit"], "米")
        self.assertIn(
            "change aggregate semantics: signed_delta_sum",
            directional_net["semantic_evidence"],
        )
        ordinary_sum = rows["r34-synth-0234"]
        self.assertEqual(ordinary_sum["outcome"], "answered")
        self.assertEqual(ordinary_sum["answer_value"], "1.5")
        self.assertEqual(ordinary_sum["answer_unit"], "米")
        self.assertIn(
            "semantic_sum_answer",
            ordinary_sum["boundary_diagnostics"],
        )
        positive_net = rows["r34-synth-0235"]
        self.assertEqual(positive_net["outcome"], "answered")
        self.assertEqual(positive_net["answer_value"], "-3")
        self.assertIn(
            "change aggregate semantics: signed_delta_sum",
            positive_net["semantic_evidence"],
        )
        for row_id, value, semantics in (
            ("r34-synth-0236", "5", "sum_positive_delta_magnitudes"),
            ("r34-synth-0237", "2", "sum_negative_delta_magnitudes"),
            ("r34-synth-0238", "3", "signed_delta_sum"),
        ):
            with self.subTest(row_id=row_id):
                row = rows[row_id]
                self.assertEqual(row["outcome"], "answered")
                self.assertEqual(row["answer_value"], value)
                self.assertEqual(row["answer_unit"], "件")
                self.assertIn(
                    f"change aggregate semantics: {semantics}",
                    row["semantic_evidence"],
                )
                self.assertTrue(
                    any(
                        item.startswith("change sequence roles: baseline=")
                        and "baseline_value=20" in item
                        and "signed_delta=" in item
                        for item in row["semantic_evidence"]
                    )
                )
                self.assertTrue(
                    any(
                        item.startswith("semantic_resolution:trend_delta_sequence:")
                        for item in row["boundary_diagnostics"]
                    )
                )
                self.assertNotIn("semantic_sum_answer", row["boundary_diagnostics"])

        false_net = rows["r34-synth-0239"]
        self.assertEqual(false_net["outcome"], "premise_contradiction")
        self.assertIsNone(false_net["answer_value"])
        self.assertTrue(
            any(
                item.startswith("semantic_resolution:trend_delta_sequence:")
                for item in false_net["boundary_diagnostics"]
            )
        )
        self.assertTrue(
            any(
                "signed_net=-3" in item and "outcome=conflict" in item
                for item in false_net["semantic_evidence"]
            )
        )

        for row_id in ("r34-synth-0240", "r34-synth-0241"):
            with self.subTest(row_id=row_id):
                row = rows[row_id]
                self.assertEqual(row["outcome"], "answered")
                self.assertEqual(row["answer_value"], "1.5")
                self.assertEqual(row["answer_unit"], "米")
                self.assertIn("semantic_sum_answer", row["boundary_diagnostics"])
                self.assertFalse(
                    any(
                        item.startswith("semantic_resolution:trend_delta_sequence:")
                        for item in row["boundary_diagnostics"]
                    )
                )
        incompatible_sum = rows["r34-synth-0242"]
        self.assertNotEqual(incompatible_sum["outcome"], "answered")
        self.assertIsNone(incompatible_sum["answer_value"])
        for row_id, value, semantics in (
            ("r34-synth-0243", "5", "sum_positive_delta_magnitudes"),
            ("r34-synth-0244", "2", "sum_negative_delta_magnitudes"),
            ("r34-synth-0245", "-3", "signed_delta_sum"),
            ("r34-synth-0246", "9", "sum_positive_delta_magnitudes"),
            ("r34-synth-0247", "0", "signed_delta_sum"),
            ("r34-synth-0248", "8", "sum_positive_delta_magnitudes"),
            ("r34-synth-0249", "3", "signed_delta_sum"),
        ):
            with self.subTest(row_id=row_id):
                row = rows[row_id]
                self.assertEqual(row["outcome"], "answered")
                self.assertEqual(row["answer_value"], value)
                self.assertEqual(row["answer_unit"], "件")
                self.assertIn(
                    f"change aggregate semantics: {semantics}",
                    row["semantic_evidence"],
                )
                self.assertTrue(
                    any(
                        item.startswith("change sequence roles: baseline=")
                        and "baseline_value=20" in item
                        and "signed_delta=" in item
                        for item in row["semantic_evidence"]
                    )
                )
                self.assertTrue(
                    any(
                        item.startswith("semantic_resolution:trend_delta_sequence:")
                        for item in row["boundary_diagnostics"]
                    )
                )
                self.assertFalse(
                    any(
                        item.startswith("semantic_resolution:sum_operands:")
                        for item in row["boundary_diagnostics"]
                    )
                )
                self.assertNotIn("semantic_sum_answer", row["boundary_diagnostics"])
        expected_coverage = (
            ("r34-synth-0250", "answered", "4", "米", "difference", "comparison_difference_answer"),
            ("r34-synth-0251", "answered", "5", "米", "difference", "comparison_difference_answer"),
            ("r34-synth-0254", "answered", "17", "件", "change_net", "change_sequence_answer"),
            ("r34-synth-0255", "answered", "8", "件", "change_net", "change_sequence_answer"),
            ("r34-synth-0256", "answered", "2", "件", "change_net", "change_sequence_answer"),
            ("r34-synth-0258", "answered", "4", "倍", "ratio", "semantic_ratio_answer"),
            ("r34-synth-0259", "answered", "4", "倍", "ratio", "semantic_ratio_answer"),
            ("r34-synth-0260", "answered", "2", "倍", "ratio", "semantic_ratio_answer"),
            ("r34-synth-0261", "answered", "20", "%", "partwhole", "semantic_part_whole_ratio_answer"),
            ("r34-synth-0262", "answered", "2", "件", "change_net", "change_sequence_answer"),
            ("r34-synth-0263", "answered", "-3", "件", "change_net", "change_sequence_answer"),
            ("r34-synth-0265", "answered", "1.5", "米", "multi_sum", "semantic_sum_answer"),
            ("r34-synth-0266", "answered", "5", "件", "change_cumulative", "change_sequence_answer"),
            ("r34-synth-0277", "answered", "5", "米", "difference", "comparison_difference_answer"),
            ("r34-synth-0282", "answered", "17", "件", "change_net", "change_sequence_answer"),
            ("r34-synth-0283", "answered", "17", "件", "change_net", "change_sequence_answer"),
            ("r34-synth-0284", "answered", "-3", "件", "change_net", "change_sequence_answer"),
            ("r34-synth-0285", "answered", "3", "件", "change_net", "change_sequence_answer"),
            ("r34-synth-0287", "answered", "1.5", "米", "multi_sum", "semantic_sum_answer"),
            ("r34-synth-0288", "answered", "4", "倍", "ratio", "semantic_ratio_answer"),
            ("r34-synth-0289", "answered", "5", "件", "change_cumulative", "change_sequence_answer"),
            ("r34-synth-0290", "answered", "2", "件", "change_cumulative", "change_sequence_answer"),
            ("r34-synth-0291", "answered", "-3", "件", "change_net", "change_sequence_answer"),
            ("r34-synth-0296", "answered", "5", "米", "difference", "comparison_difference_answer"),
            ("r34-synth-0297", "answered", "5", "ppm", "difference", "comparison_difference_answer"),
            ("r34-synth-0298", "answered", "4", "倍", "ratio", "semantic_ratio_answer"),
            ("r34-synth-0299", "answered", "4", "倍", "ratio", "semantic_ratio_answer"),
            ("r34-synth-0300", "answered", "4", "倍", "ratio", "semantic_ratio_answer"),
            ("r34-synth-0303", "answered", "0.4", "无量纲", "partwhole", "semantic_part_whole_ratio_answer"),
            ("r34-synth-0304", "answered", "1.5", "米", "multi_sum", "semantic_sum_answer"),
            ("r34-synth-0305", "answered", "23", "件", "change_net", "change_sequence_answer"),
            ("r34-synth-0307", "answered", "-3", "秒", "change_net", "change_sequence_answer"),
            ("r34-synth-0309", "answered", "6", "°C", "difference", "comparison_difference_answer"),
        )
        for row_id, outcome, value, unit, route, trace_marker in expected_coverage:
            with self.subTest(row_id=row_id):
                row = rows[row_id]
                self.assertEqual(row["outcome"], outcome)
                self.assertEqual(row["answer_value"], value)
                self.assertEqual(row["answer_unit"], unit)
                self.assertEqual(row["semantic_route"], route)
                self.assertIn(trace_marker, row["boundary_diagnostics"])
                if route in {"change_net", "change_cumulative"}:
                    self.assertTrue(
                        any(
                            item.startswith(
                                "semantic_resolution:trend_delta_sequence:"
                            )
                            for item in row["boundary_diagnostics"]
                        )
                    )
                    self.assertTrue(
                        any(
                            item.startswith("change sequence roles: baseline=")
                            for item in row["semantic_evidence"]
                        )
                    )

        opaque_declaration = rows["r34-synth-0292"]["memory_binding_evidence"]
        self.assertEqual(len(opaque_declaration), 2)
        self.assertEqual(
            [item["canonical_entity_alias"] for item in opaque_declaration],
            ["𫠝", "𡎚"],
        )
        self.assertTrue(
            all(
                item["written"]
                and item["canonical_measure_key"] == "unit_feature:dimension:L"
                and item["measure_binding_source"] == "unit_feature"
                and item["measure_feature"] == "dimension:L"
                and item["identity_assertions"][
                    "unit_surface_maps_to_measure_feature"
                ]
                for item in opaque_declaration
            )
        )
        self.assertEqual(rows["r34-synth-0294"]["source_turns"], [292])
        self.assertEqual(rows["r34-synth-0295"]["source_turns"], [292])
        self.assertTrue(
            all(
                not item["written"]
                for item in rows["r34-synth-0293"]["memory_binding_evidence"]
            )
        )
        for row_id in ("r34-synth-0301", "r34-synth-0302", "r34-synth-0306", "r34-synth-0308"):
            with self.subTest(row_id=row_id):
                self.assertNotEqual(rows[row_id]["outcome"], "answered")
                self.assertIsNone(rows[row_id]["answer_value"])

        for row_id, route in (
            ("r34-synth-0252", None),
            ("r34-synth-0253", "difference"),
            ("r34-synth-0257", "change_net"),
            ("r34-synth-0264", "change_net"),
        ):
            with self.subTest(row_id=row_id):
                row = rows[row_id]
                self.assertNotEqual(row["outcome"], "answered")
                self.assertIsNone(row["answer_value"])
                if row_id == "r34-synth-0252":
                    self.assertNotEqual(row["semantic_route"], "difference")
                elif route is not None:
                    self.assertEqual(row["semantic_route"], route)
                if row_id in {"r34-synth-0253", "r34-synth-0257", "r34-synth-0264"}:
                    self.assertEqual(
                        row["outcome"],
                        "premise_contradiction",
                    )
        ratio_rows = (
            ("r34-synth-0267", "4", "slot-a:dimension:L", "slot-b:dimension:L"),
            ("r34-synth-0268", "4", "slot-a:dimension:L", "slot-b:dimension:L"),
            ("r34-synth-0269", "0.25", "slot-b:dimension:L", "slot-a:dimension:L"),
            ("r34-synth-0270", "4", "slot-a:dimension:L", "slot-b:dimension:L"),
            ("r34-synth-0271", "4", "slot-a:dimension:L", "slot-b:dimension:L"),
            ("r34-synth-0276", "4", "slot-a:dimension:L", "slot-b:dimension:L"),
        )
        for row_id, value, numerator, denominator in ratio_rows:
            with self.subTest(row_id=row_id):
                row = rows[row_id]
                self.assertEqual(row["outcome"], "answered")
                self.assertEqual(row["answer_value"], value)
                self.assertEqual(row["answer_unit"], "倍")
                self.assertEqual(row["semantic_route"], "ratio")
                self.assertIn("semantic_ratio_answer", row["boundary_diagnostics"])
                role_diagnostic = next(
                    item
                    for item in row["boundary_diagnostics"]
                    if item.startswith("semantic_resolution:ratio_roles:")
                )
                self.assertIn(f"numerator={numerator}", role_diagnostic)
                self.assertIn(f"denominator={denominator}", role_diagnostic)

        unresolved_ratio = rows["r34-synth-0272"]
        self.assertEqual(unresolved_ratio["outcome"], "need_input")
        self.assertIsNone(unresolved_ratio["answer_value"])
        self.assertIsNone(unresolved_ratio["semantic_route"])
        incompatible_ratio = rows["r34-synth-0273"]
        self.assertEqual(incompatible_ratio["outcome"], "no_evidence")
        self.assertIsNone(incompatible_ratio["answer_value"])
        self.assertEqual(incompatible_ratio["semantic_route"], "ratio")
        part_whole_ratio = rows["r34-synth-0274"]
        self.assertEqual(part_whole_ratio["outcome"], "answered")
        self.assertEqual(part_whole_ratio["answer_value"], "0.4")
        self.assertEqual(part_whole_ratio["answer_unit"], "无量纲")
        self.assertEqual(part_whole_ratio["semantic_route"], "partwhole")
        self.assertIn(
            "semantic_part_whole_ratio_answer",
            part_whole_ratio["boundary_diagnostics"],
        )
        inverse_ratio_trap = rows["r34-synth-0275"]
        self.assertNotEqual(inverse_ratio_trap["outcome"], "answered")
        self.assertIsNone(inverse_ratio_trap["answer_value"])
        for row_id in (
            "r34-synth-0278",
            "r34-synth-0279",
            "r34-synth-0280",
            "r34-synth-0281",
        ):
            with self.subTest(row_id=row_id):
                row = rows[row_id]
                self.assertNotEqual(row["outcome"], "answered")
                self.assertIsNone(row["answer_value"])
                self.assertNotIn(
                    "comparison_difference_answer",
                    row["boundary_diagnostics"],
                )
                self.assertNotIn(
                    "semantic_sum_answer",
                    row["boundary_diagnostics"],
                )
        false_terminal_direction = rows["r34-synth-0286"]
        self.assertEqual(
            false_terminal_direction["outcome"],
            "premise_contradiction",
        )
        self.assertIsNone(false_terminal_direction["answer_value"])
        for row_id, entity, measure in (
            ("r34-synth-0175", "霓汀池", "咸度"),
            ("r34-synth-0178", "澄漪池", "咸度"),
            ("r34-synth-0184", "稀液", "稠度"),
            ("r34-synth-0186", "浓浆", "稠度"),
        ):
            with self.subTest(row_id=row_id):
                memory = rows[row_id]["memory_binding_evidence"][0]
                self.assertEqual(memory["canonical_entity_alias"], entity)
                self.assertEqual(memory["canonical_measure_key"], measure)
                self.assertTrue(memory["written"])
                self.assertTrue(
                    memory["identity_assertions"][
                        "entity_slice_equals_canonical_alias"
                    ]
                )
                self.assertTrue(
                    memory["identity_assertions"][
                        "measure_slice_canonicalizes_to_key"
                    ]
                )
        self.assertEqual(rows["r34-synth-0177"]["answer_value"], "28")
        self.assertEqual(rows["r34-synth-0179"]["answer_value"], "25")
        self.assertEqual(rows["r34-synth-0181"]["answer_value"], "27")
        self.assertIn(180, rows["r34-synth-0181"]["source_turns"])
        self.assertEqual(rows["r34-synth-0182"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0182"]["answer_value"], "55")
        self.assertEqual(
            len(
                [
                    item
                    for item in rows["r34-synth-0182"]["binding_diagnostics"]
                    if item.startswith("reference_bind:")
                ]
            ),
            2,
        )
        self.assertNotEqual(rows["r34-synth-0183"]["outcome"], "answered")
        self.assertIsNone(rows["r34-synth-0183"]["answer_value"])
        self.assertEqual(rows["r34-synth-0185"]["answer_value"], "6")
        self.assertEqual(rows["r34-synth-0187"]["answer_value"], "15")
        self.assertEqual(rows["r34-synth-0188"]["answer_value"], "27")
        self.assertEqual(
            {
                item["canonical_entity_alias"]
                for item in rows["r34-synth-0188"]["memory_binding_evidence"]
            },
            {"线轴", "布边"},
        )
        self.assertTrue(
            all(
                item["written"]
                for item in rows["r34-synth-0188"]["memory_binding_evidence"]
            )
        )
        self.assertNotEqual(rows["r34-synth-0189"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0190"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0190"]["answer_value"], "40")
        self.assertEqual(rows["r34-synth-0191"]["outcome"], "premise_contradiction")
        self.assertIsNone(rows["r34-synth-0191"]["answer_value"])
        for row_id, value, aggregate_semantics in (
            ("r34-synth-0192", "2", "signed_delta_sum"),
            ("r34-synth-0193", "5", "sum_positive_delta_magnitudes"),
            ("r34-synth-0194", "3", "sum_negative_delta_magnitudes"),
            ("r34-synth-0195", "12", "baseline_plus_signed_deltas"),
        ):
            with self.subTest(row_id=row_id):
                row = rows[row_id]
                self.assertEqual(row["outcome"], "answered")
                self.assertEqual(row["answer_value"], value)
                self.assertTrue(
                    any(
                        item.startswith("change sequence roles: baseline=")
                        and "delta-1=" in item
                        and "delta-2=" in item
                        for item in row["semantic_evidence"]
                    )
                )
                self.assertIn(
                    f"change aggregate semantics: {aggregate_semantics}",
                    row["semantic_evidence"],
                )
                self.assertEqual(row["memory_binding_evidence"], [])
        self.assertEqual(rows["r34-synth-0196"]["outcome"], "premise_contradiction")
        self.assertIsNone(rows["r34-synth-0196"]["answer_value"])
        self.assertEqual(rows["r34-synth-0197"]["answer_value"], "28")
        self.assertIn(175, rows["r34-synth-0197"]["source_turns"])

        self.assertEqual(
            rows["r34-synth-0198"]["outcome"],
            "premise_contradiction",
        )
        self.assertIsNone(rows["r34-synth-0198"]["answer_value"])
        self.assertIn(
            "part_whole_relationship_conflict_gate",
            rows["r34-synth-0198"]["boundary_diagnostics"],
        )
        self.assertEqual(rows["r34-synth-0199"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0199"]["answer_value"], "80")

        self.assertEqual(rows["r34-synth-0200"]["memory_binding_evidence"][0][
            "canonical_entity_alias"
        ], "绮岚绳")
        self.assertTrue(rows["r34-synth-0200"]["memory_binding_evidence"][0]["written"])
        self.assertNotEqual(rows["r34-synth-0201"]["outcome"], "answered")
        self.assertIsNone(rows["r34-synth-0201"]["answer_value"])
        self.assertIn(
            "reference_change_unresolved:insufficient_history",
            rows["r34-synth-0201"]["boundary_diagnostics"],
        )
        self.assertEqual(rows["r34-synth-0202"]["answer_value"], "9")
        self.assertEqual(rows["r34-synth-0202"]["source_turns"], [200])
        self.assertTrue(rows["r34-synth-0204"]["memory_binding_evidence"][0]["explicit_update"])
        self.assertEqual(rows["r34-synth-0205"]["outcome"], "answered")
        self.assertEqual(rows["r34-synth-0205"]["answer_value"], "3")
        self.assertEqual(set(rows["r34-synth-0205"]["source_turns"]), {203, 204})

        for row_id, value, aggregate_semantics, signed_deltas in (
            ("r34-synth-0206", "2", "signed_delta_sum", ("+5", "-3")),
            (
                "r34-synth-0207",
                "5",
                "sum_positive_delta_magnitudes",
                ("+5", "-3"),
            ),
            (
                "r34-synth-0208",
                "3",
                "sum_negative_delta_magnitudes",
                ("-3", "+1"),
            ),
            (
                "r34-synth-0209",
                "12",
                "baseline_plus_signed_deltas",
                ("+5", "-3"),
            ),
        ):
            with self.subTest(row_id=row_id):
                row = rows[row_id]
                self.assertEqual(row["outcome"], "answered")
                self.assertEqual(row["answer_value"], value)
                roles = next(
                    item
                    for item in row["semantic_evidence"]
                    if item.startswith("change sequence roles:")
                )
                self.assertIn("baseline_value=10", roles)
                for signed_delta in signed_deltas:
                    self.assertIn(f"signed_delta={signed_delta}", roles)
                self.assertIn(
                    f"change aggregate semantics: {aggregate_semantics}",
                    row["semantic_evidence"],
                )
        for row_id in ("r34-synth-0210", "r34-synth-0211"):
            self.assertEqual(
                rows[row_id]["outcome"],
                "premise_contradiction",
            )
            self.assertIsNone(rows[row_id]["answer_value"])
        authored_count = len(_read_items(AUTHORED_STREAM))
        direction_start = authored_count + 1
        difference_start = direction_start + 120
        generated_rows = [
            rows[f"r34-synth-{index:04d}"]
            for index in range(direction_start, difference_start)
        ]
        self.assertEqual(len(generated_rows), 120)
        self.assertTrue(
            all(
                row["outcome"] == "answered"
                and row["semantic_route"]
                in {"change_net", "change_cumulative"}
                and "change_sequence_answer" in row["boundary_diagnostics"]
                and any(
                    item.startswith("change sequence roles: baseline=")
                    for item in row["semantic_evidence"]
                )
                and not any(
                    item.startswith("semantic_resolution:sum_operands:")
                    for item in row["boundary_diagnostics"]
                )
                for row in generated_rows
            )
        )
        difference_items = _generated_difference_variation_items(
            difference_start
        )
        self.assertEqual(len(difference_items), 129)
        matrix = difference_items[:120]
        bucket_fields = {
            "query": (6, 20),
            "dimension": (5, 24),
            "entity": (2, 60),
            "measure": (2, 60),
            "unit_variant": (2, 60),
        }
        for field, (bucket_count, rows_per_bucket) in bucket_fields.items():
            counts = Counter(
                part
                for item in matrix
                for part in item["variation_bucket"].split(";")
                if part.startswith(f"{field}=")
            )
            self.assertEqual(len(counts), bucket_count, field)
            self.assertEqual(set(counts.values()), {rows_per_bucket}, field)

        matrix_rows = [
            rows[f"r34-synth-{index:04d}"]
            for index in range(difference_start, difference_start + 120)
        ]
        self.assertTrue(
            all(
                row["outcome"] == "answered"
                and row["semantic_route"] == "difference"
                and row["answer_value"] is not None
                and row["answer_unit"] is not None
                and "comparison_difference_answer"
                in row["boundary_diagnostics"]
                for row in matrix_rows
            )
        )
        distance_rows = [
            rows[f"r34-synth-{index:04d}"]
            for index in range(difference_start + 120, difference_start + 124)
        ]
        self.assertTrue(
            all(
                row["outcome"] == "answered"
                and row["semantic_route"] == "difference"
                and row["answer_value"] in {"7", "700"}
                and row["answer_unit"] in {"米", "厘米"}
                for row in distance_rows
            )
        )
        boundary_rows = [
            rows[f"r34-synth-{index:04d}"]
            for index in range(difference_start + 124, difference_start + 127)
        ]
        self.assertTrue(
            all(
                row["outcome"] != "answered"
                and row["answer_value"] is None
                for row in boundary_rows
            )
        )
        kinematics_control = rows[
            f"r34-synth-{difference_start + 127:04d}"
        ]
        self.assertEqual(kinematics_control["outcome"], "answered")
        downstream_probe = rows[
            f"r34-synth-{difference_start + 128:04d}"
        ]
        self.assertEqual(downstream_probe["outcome"], "answered")
        self.assertEqual(downstream_probe["semantic_route"], "difference")
        self.assertEqual(downstream_probe["answer_value"], "5")
        self.assertEqual(downstream_probe["answer_unit"], "ppm")
        self.assertIn(
            "comparison_difference_answer",
            downstream_probe["boundary_diagnostics"],
        )
        for item in difference_items[:124]:
            with self.subTest(production_route_probe=item["id"]):
                session = ConversationSession()
                response = session.process(item["text"])
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertEqual(
                    session.last_semantic_route.species.value,
                    "difference",
                )
                self.assertIn("comparison_difference_answer", session.last_trace)
                self.assertFalse(
                    any(
                        trace.startswith("seed_rule_dispatch")
                        for trace in session.last_trace
                    )
                )
        control = ConversationSession()
        control_response = control.process(difference_items[127]["text"])
        self.assertEqual(control_response.outcome, Outcome.ANSWERED)
        self.assertTrue(
            any(
                trace.startswith("seed_rule_dispatch")
                for trace in control.last_trace
            )
        )

    def test_gap_question_matrix_keeps_parser_and_memory_binding_evidence(self):
        items = _generated_gap_question_items(start_index=1)
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary) / "stream"
            summary = _replay(
                items,
                output_dir,
                "gap_question_matrix",
                "r34-synth-",
                len(items),
            )
            rows = [
                json.loads(line)
                for line in (output_dir / "rows.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]

        self.assertEqual(len(items), 36)
        self.assertEqual(summary["session"]["session_instances"], 1)
        self.assertEqual(summary["session"]["resets_within_stream"], 0)
        self.assertEqual(len(summary["probe_variation_matrix"]["buckets"]), 36)
        for row in rows:
            with self.subTest(row_id=row["id"]):
                self.assertEqual(row["outcome"], "answered")
                self.assertEqual(row["semantic_route"], "difference")
                self.assertIsNotNone(row["answer_value"])
                self.assertIsNotNone(row["answer_unit"])
                self.assertEqual(len(row["memory_binding_evidence"]), 2)
                for evidence in row["memory_binding_evidence"]:
                    if evidence["written"]:
                        self.assertEqual(
                            evidence["source_turn"],
                            row["turn"],
                        )
                        self.assertEqual(
                            evidence["duplicate_suppression_decision"],
                            "not_suppressed",
                        )
                    else:
                        ordering = evidence["turn_ordering"]
                        self.assertEqual(
                            evidence["duplicate_suppression_decision"],
                            "suppressed_semantic_duplicate",
                        )
                        self.assertEqual(
                            ordering["duplicate_match_turn"],
                            ordering["latest_turn_before_write"],
                        )
                        self.assertLess(
                            ordering["duplicate_match_turn"],
                            row["turn"],
                        )
                        self.assertEqual(
                            ordering["latest_turn_after_write"],
                            ordering["latest_turn_before_write"],
                        )
                self.assertEqual(
                    len(
                        {
                            item["canonical_entity_alias"]
                            for item in row["memory_binding_evidence"]
                        }
                    ),
                    2,
                )
                self.assertTrue(
                    all(
                        item["identity_assertions"][
                            "entity_slice_equals_canonical_alias"
                        ]
                        for item in row["memory_binding_evidence"]
                    )
                )
                for evidence in row["memory_binding_evidence"]:
                    measure_identity = evidence["identity_assertions"]
                    self.assertTrue(
                        measure_identity.get(
                            "measure_slice_canonicalizes_to_key",
                            False,
                        )
                        or (
                            evidence.get("measure_binding_source")
                            == "unit_feature"
                            and measure_identity.get(
                                "unit_surface_maps_to_measure_feature",
                                False,
                            )
                        )
                    )
                    if evidence["written"]:
                        self.assertEqual(
                            evidence["duplicate_suppression_decision"],
                            "not_suppressed",
                        )
                        self.assertEqual(evidence["source_turn"], row["turn"])
                    else:
                        ordering = evidence["turn_ordering"]
                        self.assertEqual(
                            evidence["duplicate_suppression_decision"],
                            "suppressed_semantic_duplicate",
                        )
                        self.assertEqual(
                            ordering["duplicate_match_turn"],
                            ordering["latest_turn_before_write"],
                        )
                        self.assertEqual(
                            ordering["latest_turn_after_write"],
                            ordering["latest_turn_before_write"],
                        )

    def test_clause_binding_matrix_preserves_routes_memory_and_refusal_boundary(self):
        items = _generated_clause_binding_items(1)
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary) / "stream"
            summary = _replay(
                items,
                output_dir,
                "clause_binding_matrix",
                "r34-synth-",
                len(items),
            )
            rows = {
                row["id"]: row
                for row in (
                    json.loads(line)
                    for line in (output_dir / "rows.jsonl")
                    .read_text(encoding="utf-8")
                    .splitlines()
                )
            }

        matrix_items = [
            item for item in items if item.get("variation_bucket", "").startswith("structure=")
        ]
        self.assertEqual(len(matrix_items), 32)
        self.assertTrue(
            all(
                rows[item["id"]]["outcome"] == "answered"
                and rows[item["id"]]["semantic_route"] == "difference"
                and rows[item["id"]]["answer_value"] in {"7", "700", "7000"}
                and rows[item["id"]]["answer_unit"] in {"米", "厘米", "千克", "克"}
                for item in matrix_items
                if item["variation_bucket"].startswith("structure=single_turn")
            )
        )
        single_turn_items = [
            item
            for item in matrix_items
            if item["variation_bucket"].startswith("structure=single_turn")
        ]
        self.assertEqual(len(single_turn_items), 16)
        for item in single_turn_items:
            row = rows[item["id"]]
            self.assertEqual(row["source_turns"], [])
            self.assertEqual(len(row["memory_binding_evidence"]), 2)
            self.assertTrue(
                all(
                    (
                        (
                            binding["written"]
                            and binding["source_turn"] == row["turn"]
                            and binding["duplicate_suppression_decision"]
                            == "not_suppressed"
                        )
                        or (
                            not binding["written"]
                            and binding["duplicate_suppression_decision"]
                            == "suppressed_semantic_duplicate"
                            and binding["turn_ordering"]["duplicate_match_turn"]
                            == binding["turn_ordering"]["latest_turn_before_write"]
                            and binding["turn_ordering"]["latest_turn_after_write"]
                            == binding["turn_ordering"]["latest_turn_before_write"]
                        )
                    )
                    and binding["identity_assertions"][
                        "entity_slice_equals_canonical_alias"
                    ]
                    and (
                        binding["identity_assertions"][
                            "measure_slice_canonicalizes_to_key"
                        ]
                        or binding["identity_assertions"].get(
                            "unit_surface_maps_to_measure_feature",
                            False,
                        )
                    )
                    for binding in row["memory_binding_evidence"]
                )
            )

        cross_turn_items = [
            item
            for item in matrix_items
            if item["variation_bucket"].startswith("structure=cross_turn")
        ]
        self.assertEqual(len(cross_turn_items), 16)
        for item in cross_turn_items:
            row = rows[item["id"]]
            self.assertEqual(row["outcome"], "need_input")
            self.assertIsNone(row["answer_value"])
            self.assertIn(
                "reference_ambiguous:multiple_entities",
                row["boundary_diagnostics"],
            )

        task_context = rows[items[-2]["id"]]
        self.assertFalse(
            any(
                item.startswith("quantity_fact_recorded:")
                for item in task_context["memory_write_diagnostics"]
            )
        )
        hypothetical = rows[items[-1]["id"]]
        self.assertNotEqual(hypothetical["outcome"], "answered")
        self.assertIsNone(hypothetical["answer_value"])
        self.assertFalse(
            any(
                item.startswith("quantity_fact_recorded:")
                for item in hypothetical["memory_write_diagnostics"]
            )
        )
        self.assertEqual(
            summary["probe_variation_matrix"]["buckets"][
                "structure=single_turn|entity=opaque|measure=explicit|"
                "dimension=length|query=difference"
            ]["answered"],
            1,
        )
        for row in rows.values():
            self.assertNotIn("variation_bucket", row)
            self.assertNotIn("family", row)
            self.assertNotIn("gold", row)
            self.assertNotIn("correctness", row)

    def test_compact_replay_retains_binding_proof_without_repeated_spans(self):
        item = _generated_clause_binding_items(1)[0]
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary) / "stream"
            _replay(
                [item],
                output_dir,
                "compact_binding_proof",
                "r34-synth-",
                1,
                compact_evidence=True,
            )
            row = json.loads(
                (output_dir / "rows.jsonl").read_text(encoding="utf-8")
            )
            summary = json.loads(
                (output_dir / "summary.json").read_text(encoding="utf-8")
            )

        self.assertEqual(row["outcome"], "answered")
        self.assertEqual(row["semantic_route"], "difference")
        self.assertEqual(row["answer_unit"], "米")
        self.assertEqual(row["source_turns"], [])
        self.assertEqual(len(row["memory_binding_evidence"]), 2)
        for binding in row["memory_binding_evidence"]:
            self.assertTrue(binding["written"])
            self.assertEqual(binding["source_turn"], row["turn"])
            self.assertIn("canonical_entity_alias", binding)
            self.assertIn("canonical_measure_key", binding)
            self.assertIn("value", binding)
            self.assertIn("unit", binding)
            self.assertTrue(
                binding["identity_assertions"][
                    "entity_slice_equals_canonical_alias"
                ]
            )
            self.assertTrue(binding["turn_ordering"]["latest_turn_after_write"])
            self.assertNotIn("raw_entity_span", binding)
            self.assertNotIn("raw_measure_span", binding)
        self.assertTrue(
            all(
                "aliases=" not in marker and "value=" not in marker
                for marker in row["memory_write_diagnostics"]
            )
        )
        self.assertEqual(
            summary["control_counts"]["quantity_facts_recorded"],
            2,
        )
        self.assertEqual(
            summary["control_counts"]["diagnostic_markers"][
                "quantity_fact_recorded"
            ],
            2,
        )
        self.assertFalse(
            any(
                item.startswith("quantity_fact_recorded:")
                for item in row["boundary_diagnostics"]
            )
        )


if __name__ == "__main__":
    unittest.main()
