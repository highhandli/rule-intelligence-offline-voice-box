"""Curated self-contained regression tests exported from the original season workspace.

Classes that required private holdout corpora, historical evidence files, or legacy
season harness modules are intentionally not part of this open export.
"""
import json
import unittest
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
import re

import rule_core as rule_core_module
from rule_core import (
    BoundFact,
    CaseState,
    CaseStore,
    CandidateGenerator,
    CandidateInputShape,
    CandidateOperation,
    CandidateRuleSpec,
    CandidateStrategy,
    ChangeDirection,
    ChangeDirectionAssertion,
    ComparisonRelation,
    ConversationSession,
    DatasetVersion,
    EvidenceLevel,
    GeneratedHypothesisSpaceProposal,
    GeneratedNotSignedProposal,
    HypothesisDecision,
    InputSemantics,
    OracleEvidenceAssessment,
    OracleEvidenceReview,
    OperandBindingPolicy,
    HypothesisUncertainty,
    InputSemanticParser,
    Outcome,
    PremiseTruthReport,
    PremiseTruthReporter,
    ProposalLineage,
    QuantityComparisonAssertion,
    QuantityDifferenceAssertion,
    QuantityOrder,
    PartWholeAssertion,
    QuantityRatioAssertion,
    QuantitySumAssertion,
    ReplayCase,
    ReplaySource,
    RuleStatus,
    SEED_RELATION_RULES,
    SeedLibrary,
    ShapeAbstractor,
    ShadowActor,
    ShadowEvent,
    ShadowStatus,
    SharedMemory,
    SignedRule,
    ShadowLog,
    ShadowTrack,
    SemanticAssertion,
)


def _oracle_reviews(
    proposal,
    rationale,
    reviewed_operation,
    reviewed_scale,
    reviewed_left_slot=None,
    left_role_markers=(),
    right_role_markers=(),
    reviewed_binding_policy=OperandBindingPolicy.ORDERED,
    reject_all=False,
):
    def role_order(text):
        if not left_role_markers and not right_role_markers:
            return ()
        positions = tuple(
            (text.find(marker), role)
            for markers, role in (
                (left_role_markers, "left"),
                (right_role_markers, "right"),
            )
            for marker in markers
        )
        return tuple(role for _, role in sorted(positions))

    return tuple(
        OracleEvidenceReview(
            hypothesis_id=hypothesis.hypothesis_id,
            witness_issue_id=witness.issue_id,
            witness_text=witness.original_text,
            matrix_row_id=(
                f"proposal-{proposal.proposal_id}:"
                f"hypothesis-{hypothesis.hypothesis_id}:"
                f"witness-{witness.issue_id}"
            ),
            text_cues=(witness.original_text,),
            reviewed_dimensions=(
                "operation",
                "scale",
                "binding",
                "structure",
                "units",
            ),
            surface_role_order=role_order(witness.original_text),
            assessment=(
                OracleEvidenceAssessment.NOT_SELECTED
                if reject_all
                else OracleEvidenceAssessment.SUPPORTS
                if hypothesis.operation is reviewed_operation
                and hypothesis.scale == reviewed_scale
                and hypothesis.binding_policy is reviewed_binding_policy
                and (
                    hypothesis.binding_policy
                    is OperandBindingPolicy.UNORDERED
                    or bool(left_role_markers)
                    or hypothesis.left_slot == reviewed_left_slot
                )
                else OracleEvidenceAssessment.NOT_SELECTED
            ),
            rationale=(
                f"{rationale} [proposal-{proposal.proposal_id}:"
                f"hypothesis-{hypothesis.hypothesis_id}:"
                f"witness-{witness.issue_id}]"
            ),
            binding_policy=hypothesis.binding_policy,
        )
        for hypothesis in proposal.hypotheses
        for witness in proposal.shadow_witnesses
    )




class FourStateTests(unittest.TestCase):
    def test_force_query_answers_with_derivation(self):
        session = ConversationSession()
        result = session.process("质量2kg，加速度10m/s²，求合力")
        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertEqual(result.message, "合力=20 N")
        self.assertIn("derived by F=m*a", result.evidence)

    def test_incomplete_force_preserves_partial_binding_and_asks_named_slot(self):
        session = ConversationSession()
        first = session.process("质量2kg，求合力")
        self.assertEqual(first.outcome, Outcome.NEED_INPUT)
        self.assertEqual(first.missing, ("acceleration",))
        second = session.process("加速度3m/s²")
        self.assertEqual(second.outcome, Outcome.ANSWERED)
        self.assertEqual(second.message, "合力=6 N")
        self.assertNotIn("physics.force", session.pending)

    def test_zero_is_a_present_value(self):
        session = ConversationSession()
        result = session.process("质量3kg，加速度0m/s²，求合力")
        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertEqual(result.message, "合力=0 N")

    def test_unknown_in_domain_does_not_fall_back_to_generation(self):
        result = ConversationSession().process("求合力")
        self.assertEqual(result.outcome, Outcome.NEED_INPUT)
        self.assertEqual(result.missing, ("mass", "acceleration"))

    def test_unowned_request_is_not_applicable(self):
        result = ConversationSession().process("给我讲一个笑话")
        self.assertEqual(result.outcome, Outcome.NOT_APPLICABLE)


class PremiseTruthReportingTests(unittest.TestCase):
    def test_comparison_violation_is_reported_and_declined_before_dispatch(self):
        shared = SharedMemory()
        session = ConversationSession(shared)
        semantics = InputSemantics(
            (
                QuantityComparisonAssertion(
                    "slot-a:currency",
                    ComparisonRelation.GREATER_THAN,
                    "slot-b:currency",
                ),
            )
        )
        result = session.process(
            "entity-one 28元; entity-two 41元",
            semantics=semantics,
        )

        self.assertEqual(result.outcome, Outcome.PREMISE_CONTRADICTION)
        self.assertEqual(len(result.premise_reports), 1)
        report = result.premise_reports[0]
        self.assertIsInstance(report, PremiseTruthReport)
        self.assertEqual(report.violation_type, "comparison_order")
        assert report.comparison_order is not None
        self.assertEqual(report.comparison_order.left_value, Decimal("28"))
        self.assertEqual(
            report.comparison_order.observed_order,
            QuantityOrder.LESS_THAN,
        )
        self.assertEqual(report.comparison_order.right_value, Decimal("41"))
        self.assertIn("premise_truth_report", session.last_trace)
        self.assertEqual(
            len(shared.shadow.issues_for_track(ShadowTrack.CONTRADICTION)),
            1,
        )

    def test_generic_part_whole_role_is_not_stored_as_an_entity_alias(self):
        session = ConversationSession()
        source = session.process("成分8升")
        self.assertEqual(source.outcome, Outcome.NO_EVIDENCE)
        self.assertEqual(session.quantitative_facts, [])

        result = session.process("这个成分是多少")
        self.assertEqual(result.outcome, Outcome.NEED_INPUT)
        self.assertIsNone(re.search(r"\d", result.message))
        self.assertFalse(
            any(item.startswith("reference_bind:") for item in session.last_trace)
        )

        named = ConversationSession()
        named.process("甲的构成成分8升")
        self.assertEqual(named.quantitative_facts[0].aliases, ("甲",))
        named_result = named.process("甲的构成成分是多少")
        self.assertEqual(named_result.outcome, Outcome.ANSWERED)
        self.assertIn("8", named_result.message)

    def test_true_incomparable_and_unasserted_inputs_are_not_flagged(self):
        semantics = InputSemantics(
            (
                QuantityComparisonAssertion(
                    "slot-a:currency",
                    ComparisonRelation.GREATER_THAN,
                    "slot-b:currency",
                ),
            )
        )
        true_result = ConversationSession().process(
            "entity-one 41元; entity-two 28元",
            semantics=semantics,
        )
        self.assertEqual(true_result.premise_reports, ())
        self.assertNotEqual(
            true_result.outcome,
            Outcome.PREMISE_CONTRADICTION,
        )

        incomparable_result = ConversationSession().process(
            "entity-one 41元; entity-two 28米",
            semantics=InputSemantics(
                (
                    QuantityComparisonAssertion(
                        "slot-a:currency",
                        ComparisonRelation.GREATER_THAN,
                        "slot-b:dimension:L",
                    ),
                )
            ),
        )
        self.assertEqual(incomparable_result.premise_reports, ())
        self.assertNotEqual(
            incomparable_result.outcome,
            Outcome.PREMISE_CONTRADICTION,
        )

        unasserted_result = ConversationSession().process(
            "entity-one 28元; entity-two 41元"
        )
        self.assertEqual(unasserted_result.premise_reports, ())
        self.assertNotEqual(
            unasserted_result.outcome,
            Outcome.PREMISE_CONTRADICTION,
        )

    def test_semantic_assertion_with_missing_numeric_slots_fails_explicitly(self):
        semantics = InputSemantics(
            (
                QuantityComparisonAssertion(
                    "slot-a:currency",
                    ComparisonRelation.GREATER_THAN,
                    "slot-b:currency",
                ),
            )
        )
        with self.assertRaisesRegex(ValueError, "references missing slot"):
            ConversationSession().process("no quantities", semantics=semantics)

    def test_reporter_accepts_additional_registered_assertion_validators(self):
        class MarkerAssertion(SemanticAssertion):
            pass

        assertion = MarkerAssertion()
        reporter = PremiseTruthReporter()
        def validate_marker(candidate, slots):
            return (
                PremiseTruthReport(
                    violation_type="registered_check",
                    assertion=candidate,
                    evidence=("registered validation evidence",),
                )
                if isinstance(candidate, MarkerAssertion) and len(slots) == 2
                else None
            )

        reporter.register_validator(validate_marker)
        session = ConversationSession(premise_truth_reporter=reporter)

        result = session.process(
            "entity-one 28元; entity-two 41元",
            semantics=InputSemantics((assertion,)),
        )

        self.assertEqual(result.outcome, Outcome.PREMISE_CONTRADICTION)
        self.assertEqual(result.premise_reports[0].violation_type, "registered_check")


class NaturalLanguageFrontEndTests(unittest.TestCase):
    def test_comparison_uses_relevant_values_and_audits_distractors(self):
        examples = (
            "A长度165厘米，今年12岁，B150厘米，A比B高多少",
            "A原值150厘米，现值165厘米，B150厘米，A比B高多少",
        )
        for text in examples:
            with self.subTest(text=text):
                session = ConversationSession()
                parsed = InputSemanticParser().parse(text)
                result = session.process(text)
                self.assertEqual(result.outcome, Outcome.ANSWERED)
                self.assertIn("15 厘米", result.message)
                self.assertTrue(parsed.semantics.selected_slot_ids)
                self.assertTrue(parsed.semantics.excluded_slot_ids or len(parsed.slots) == 2)
                self.assertTrue(
                    any(item.startswith("slot_selected:") for item in session.last_trace)
                )
                if len(parsed.slots) == 3:
                    self.assertTrue(
                        any(item.startswith("slot_excluded:") for item in session.last_trace)
                    )

    def test_part_whole_and_change_direction_conflicts_are_first_class(self):
        part_whole = ConversationSession().process(
            "总数29人，其中部分43人，部分占多少"
        )
        self.assertEqual(part_whole.outcome, Outcome.PREMISE_CONTRADICTION)
        self.assertEqual(
            part_whole.premise_reports[0].violation_type,
            "part_exceeds_whole",
        )
        self.assertIsInstance(
            part_whole.premise_reports[0].assertion,
            PartWholeAssertion,
        )

        direction = ConversationSession().process("数量从500增加到300")
        self.assertEqual(direction.outcome, Outcome.PREMISE_CONTRADICTION)
        self.assertEqual(
            direction.premise_reports[0].violation_type,
            "change_direction",
        )
        self.assertEqual(
            direction.premise_reports[0].assertion.direction,
            ChangeDirection.INCREASE,
        )

    def test_compositional_morphemes_resolve_unseen_trend_compounds(self):
        examples = (
            ("货量由700件跃升至500件", ChangeDirection.INCREASE),
            ("库存自500件暴跌至700件", ChangeDirection.DECREASE),
            ("货量由500件滑落至700件", ChangeDirection.DECREASE),
        )
        for text, expected_direction in examples:
            with self.subTest(text=text):
                parsed = InputSemanticParser().parse(text)
                assertion = next(
                    item
                    for item in parsed.semantics.assertions
                    if isinstance(item, ChangeDirectionAssertion)
                )
                self.assertEqual(assertion.direction, expected_direction)
                self.assertTrue(
                    any(
                        item.startswith("trend_morpheme:")
                        for item in parsed.semantics.resolution_evidence
                    )
                )
                result = ConversationSession().process(text)
                self.assertEqual(
                    result.outcome,
                    Outcome.PREMISE_CONTRADICTION,
                )
                self.assertEqual(
                    result.premise_reports[0].violation_type,
                    "change_direction",
                )

        true_session = ConversationSession()
        true_trend = true_session.process("货量由500件跃升至700件")
        self.assertEqual(true_trend.premise_reports, ())
        self.assertIn(
            "semantic_resolution:trend_morpheme:升:increase",
            true_session.last_trace,
        )

    def test_scoped_quantity_structure_identifies_part_and_whole(self):
        contradictory = ConversationSession()
        result = contradictory.process("清册共记40件，内含45件，求比例")
        self.assertEqual(result.outcome, Outcome.PREMISE_CONTRADICTION)
        self.assertEqual(
            result.premise_reports[0].violation_type,
            "part_exceeds_whole",
        )
        self.assertIn(
            "semantic_resolution:part_whole_scope_morpheme:内",
            contradictory.last_trace,
        )

        consistent = ConversationSession().process(
            "清册共记50件，内含45件，求比例"
        )
        self.assertEqual(consistent.premise_reports, ())

        unrelated = InputSemanticParser().parse(
            "库存40件，另有45件，求比例"
        )
        self.assertFalse(unrelated.semantics.assertions)
        misleading = InputSemanticParser().parse("水从3升到5升")
        self.assertFalse(
            any(
                isinstance(item, ChangeDirectionAssertion)
                for item in misleading.semantics.assertions
            )
        )

    def test_r32_actual_part_whole_ratio_preserves_scoped_slot_roles(self):
        text = (
            "把牍皤看作10升，其中指定部分是3升，"
            "指定部分相当于整体的几分之几"
        )
        parsed = InputSemanticParser().parse(text)
        premise = parsed.semantics.premise_assertions
        self.assertEqual(len(premise), 1)
        self.assertEqual(premise[0].part_slot, "slot-b:dimension:L^3")
        self.assertEqual(premise[0].whole_slot, "slot-a:dimension:L^3")

        result = ConversationSession().process(text)
        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertEqual(result.premise_reports, ())
        self.assertIn("0.3", result.message)

    def test_r32_actual_reversed_capacity_part_whole_conflicts_are_rejected(self):
        examples = (
            (
                "h32-0248",
                "香油有8升，而烬盘的总容积只有3升，"
                "香油在烬盘中占比多少",
                "slot-a:dimension:L^3",
                "slot-b:dimension:L^3",
            ),
            (
                "h32-1171",
                "烬盘满装不超过2升，现在香油量为5升，"
                "求香油对烬盘的占比",
                "slot-b:dimension:L^3",
                "slot-a:dimension:L^3",
            ),
        )
        for row_id, text, part_slot, whole_slot in examples:
            with self.subTest(row_id=row_id):
                parsed = InputSemanticParser().parse(text)
                premise = next(
                    item
                    for item in parsed.semantics.premise_assertions
                    if isinstance(item, PartWholeAssertion)
                )
                self.assertEqual(premise.part_slot, part_slot)
                self.assertEqual(premise.whole_slot, whole_slot)

                session = ConversationSession()
                result = session.process(text)
                self.assertEqual(result.outcome, Outcome.PREMISE_CONTRADICTION)
                self.assertEqual(
                    result.premise_reports[0].violation_type,
                    "part_exceeds_whole",
                )
                self.assertIn("premise_truth_report", session.last_trace)
                self.assertIn("contradiction_detection", session.last_trace)
                self.assertIn("shadow_contradiction", session.last_trace)

    def test_r32_actual_direction_conflict_keeps_premise_gate(self):
        result = ConversationSession().process(
            "牋玦由15度升至23度，那么牋玦下降了多少"
        )
        self.assertEqual(result.outcome, Outcome.PREMISE_CONTRADICTION)
        self.assertEqual(
            result.premise_reports[0].violation_type,
            "change_query_direction",
        )

    def test_reverse_comparison_polarity_follows_predicate_not_slot_order(self):
        true_reverse = InputSemanticParser().parse(
            "R=12厘米，S=15厘米，R比S偏低多少"
        )
        assertion = next(
            item
            for item in true_reverse.semantics.assertions
            if isinstance(item, QuantityComparisonAssertion)
        )
        self.assertEqual(assertion.relation, ComparisonRelation.LESS_THAN)
        answered = ConversationSession().process(
            "R=12厘米，S=15厘米，R比S偏低多少"
        )
        self.assertEqual(answered.outcome, Outcome.ANSWERED)

        violated_reverse = ConversationSession().process(
            "R=15厘米，S=12厘米，R比S偏低多少"
        )
        self.assertEqual(
            violated_reverse.outcome,
            Outcome.PREMISE_CONTRADICTION,
        )
        self.assertEqual(
            violated_reverse.premise_reports[0].violation_type,
            "comparison_order",
        )

    def test_comparison_extraction_uses_roles_not_quantity_or_entity_names(self):
        examples = (
            "霁蜃的悬度12cm，锆鸢的悬度15cm，霁蜃比锆鸢浅多少",
            "皎獭的浮序8cm，昴兔的浮序11cm，皎獭比昴兔浅多少",
        )
        shared = SharedMemory()
        for text in examples:
            response = ConversationSession().process(text)
            self.assertEqual(response.outcome, Outcome.ANSWERED)
            self.assertIn("3 cm", response.message)
            assertion = next(
                item
                for item in InputSemanticParser().parse(text).semantics.assertions
                if isinstance(item, QuantityComparisonAssertion)
            )
            self.assertEqual(assertion.relation, ComparisonRelation.LESS_THAN)
            shared.shadow.record(text, "unseen-vocabulary-probe")
        clusters = ShapeAbstractor().mine(shared.shadow)
        self.assertEqual(len(clusters), 1)
        self.assertEqual(clusters[0].frequency, 2)
        self.assertIn("operation:comparison-difference:less_than", clusters[0].signature)

    def test_unresolved_quantity_structure_is_visible_in_the_trace(self):
        session = ConversationSession()
        response = session.process("mori 3 qzx, nalu 4 qzx, compute")
        self.assertEqual(response.outcome, Outcome.NO_EVIDENCE)
        self.assertIn("no supported operation", response.message)
        self.assertIn(
            "semantic_fallback:unresolved-quantity-structure",
            session.last_trace,
        )
        self.assertIn(
            "unresolved_numeric_slots:slot-a:unit:qzx,slot-b:unit:qzx",
            session.last_trace,
        )

    def test_directional_morphemes_need_a_numeric_transition_context(self):
        non_quantity = InputSemanticParser().parse("团队士气被抬升")
        self.assertFalse(non_quantity.semantics.assertions)

        unit_only = InputSemanticParser().parse("水从3升到5升")
        self.assertFalse(
            any(
                isinstance(item, ChangeDirectionAssertion)
                for item in unit_only.semantics.assertions
            )
        )

    def test_true_assertions_and_unasserted_quantities_are_not_flagged(self):
        true_comparison = ConversationSession().process(
            "A165厘米，B150厘米，A比B高多少"
        )
        self.assertEqual(true_comparison.outcome, Outcome.ANSWERED)
        self.assertEqual(true_comparison.premise_reports, ())

        true_change = ConversationSession().process("数量从300增加到500")
        self.assertNotEqual(
            true_change.outcome,
            Outcome.PREMISE_CONTRADICTION,
        )
        self.assertEqual(true_change.premise_reports, ())

        unasserted = ConversationSession().process("A165厘米，B150厘米")
        self.assertEqual(unasserted.premise_reports, ())

    def test_surface_variants_keep_slot_selection_and_response(self):
        variants = (
            "A165厘米，B150厘米，A比B高多少",
            "A 比 B 高多少？已知A长度是165厘米，B长度是150厘米。",
            "已知A为165厘米。B为150厘米，A比B高多少。",
        )
        results = []
        selections = []
        for text in variants:
            session = ConversationSession()
            result = session.process(text)
            results.append((result.outcome, result.message))
            selections.append(
                tuple(
                    entry
                    for entry in session.last_trace
                    if entry.startswith("slot_selected:")
                    or entry.startswith("slot_excluded:")
                )
            )
        self.assertEqual(len(set(results)), 1)
        self.assertTrue(all(selection == selections[0] for selection in selections))


class UnitNormalizationTests(unittest.TestCase):
    def test_library_conversion_drives_cross_unit_comparison_and_difference(self):
        difference_session = ConversationSession()
        difference = difference_session.process(
            "R=2.4m，S=230cm，R比S高多少"
        )
        self.assertEqual(difference.outcome, Outcome.ANSWERED)
        self.assertEqual(difference.message, "差值=0.1 m")
        self.assertTrue(
            any(
                "source=built_in" in evidence
                for evidence in difference.evidence
            )
        )
        self.assertTrue(
            any(
                item.startswith("unit_normalization:")
                for item in difference_session.last_trace
            )
        )

        comparison = ConversationSession().process(
            "R=2.4m，S=230cm，R比S高"
        )
        self.assertEqual(comparison.outcome, Outcome.ANSWERED)
        self.assertEqual(comparison.message, "比较结果=左侧量更大")

    def test_text_conversion_is_used_and_its_numbers_are_not_operands(self):
        text = (
            "P为1.75米，Q为169厘米；换算依据："
            "1米等于100厘米。P比Q高多少"
        )
        interpretation = InputSemanticParser().parse(text)
        self.assertEqual(len(interpretation.slots), 2)
        self.assertEqual(len(interpretation.unit_conversions), 1)

        result = ConversationSession().process(text)
        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertEqual(result.message, "差值=0.06 米")
        self.assertTrue(
            any("source=text" in evidence for evidence in result.evidence)
        )

    def test_conflicting_text_conversion_is_rejected_without_library_fallback(self):
        session = ConversationSession()
        result = session.process(
            "P=1米，Q=90厘米，声明1米等于120厘米，P比Q高多少"
        )
        self.assertEqual(result.outcome, Outcome.NO_EVIDENCE)
        self.assertIn("unit_incompatibility", session.last_trace)
        self.assertIn("conflicts with the unit library", result.evidence[0])

    def test_mass_volume_and_time_aliases_normalize_to_the_left_unit(self):
        cases = (
            ("P=1.2kg，Q=900g，P比Q重多少", "差值=0.3 kg"),
            (
                "仓储质量为1.2千克，另一批为900克，前者较重多少",
                "差值=0.3 千克",
            ),
            ("P=4L，Q=750ml，P比Q多多少", "差值=3.25 L"),
            ("P=4分钟，Q=120秒，P比Q长多少", "差值=2 分钟"),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                result = ConversationSession().process(text)
                self.assertEqual(result.outcome, Outcome.ANSWERED)
                self.assertEqual(result.message, expected)

    def test_unlike_dimensions_are_identified_and_never_compared(self):
        session = ConversationSession()
        result = session.process(
            "P=30米，Q=5秒，P比Q大多少"
        )
        self.assertEqual(result.outcome, Outcome.NO_EVIDENCE)
        self.assertIn("unit_incompatibility", session.last_trace)
        self.assertTrue(
            any("incompatible" in evidence for evidence in result.evidence)
        )

    def test_premise_checks_normalize_before_comparison_trend_and_part_whole(self):
        cases = (
            ("R=2.4m，S=250cm，R比S高多少", "comparison_order"),
            ("库存由1500克增加到1.2千克", "change_direction"),
            ("总体2千克，其中部分2500克，部分有多少", "part_exceeds_whole"),
        )
        for text, violation_type in cases:
            with self.subTest(text=text):
                result = ConversationSession().process(text)
                self.assertEqual(result.outcome, Outcome.PREMISE_CONTRADICTION)
                self.assertEqual(
                    result.premise_reports[0].violation_type,
                    violation_type,
                )
                self.assertTrue(
                    any(
                        "built-in unit registry" in evidence
                        or "source=built_in" in evidence
                        for evidence in result.evidence
                    )
                )

        controls = (
            "R=2.4m，S=230cm，R比S高多少",
            "库存由1.2千克增加到1500克",
            "总体2千克，其中部分1500克，部分有多少",
        )
        for text in controls:
            with self.subTest(control=text):
                result = ConversationSession().process(text)
                self.assertEqual(result.premise_reports, ())

    def test_quantities_without_comparison_claim_remain_unflagged(self):
        parsed = InputSemanticParser().parse("R=2.4m，S=230cm")
        self.assertEqual(parsed.semantics.assertions, ())
        result = ConversationSession().process("R=2.4m，S=230cm")
        self.assertEqual(result.premise_reports, ())


class TopicAndReferenceTests(unittest.TestCase):
    def test_c1_fragment_fills_site_and_c2_new_intent_segments(self):
        session = ConversationSession()
        pending = session.process("湿度多少")
        self.assertEqual(pending.outcome, Outcome.NEED_INPUT)
        filled = session.process("二号")
        self.assertEqual(filled.outcome, Outcome.NO_EVIDENCE)
        self.assertIn("二号棚", filled.message)

        session.process("湿度多少")
        new_topic = session.process("今天天气怎么样")
        self.assertEqual(new_topic.outcome, Outcome.NOT_APPLICABLE)
        self.assertEqual(session.active_topic, "weather")
        self.assertIn("greenhouse.humidity", session.pending)

    def test_c3_fragment_fills_but_c4_complete_query_is_not_absorbed(self):
        session = ConversationSession()
        session.process("查湿度")
        filled = session.process("三棚")
        self.assertIn("三号棚", filled.message)

        session.process("查湿度")
        complete = session.process("查三棚温度多少")
        self.assertEqual(complete.outcome, Outcome.NO_EVIDENCE)
        self.assertNotIn("三号棚", session.pending["greenhouse.humidity"].bound)

    def test_time_alone_does_not_cut_a_pending_topic(self):
        session = ConversationSession(max_reference_age=600)
        session.process("湿度多少")
        session.turn += 600
        result = session.process("二号")
        self.assertIn("二号棚", result.message)

    def test_recent_unique_reference_resolves(self):
        session = ConversationSession()
        session.process("一号棚湿度多少")
        result = session.process("它现在怎么样")
        self.assertEqual(result.outcome, Outcome.NO_EVIDENCE)
        self.assertIn("一号棚", result.message)

    def test_two_references_choose_most_recent(self):
        session = ConversationSession()
        session.process("一号棚湿度多少")
        session.process("二号棚湿度多少")
        result = session.process("它现在怎么样")
        self.assertIn("二号棚", result.message)

    def test_more_than_two_candidates_requires_clarification(self):
        session = ConversationSession()
        for site in ("一号棚", "二号棚", "三号棚"):
            session.process(f"{site}湿度多少")
        result = session.process("它现在怎么样")
        self.assertEqual(result.outcome, Outcome.NEED_INPUT)
        self.assertEqual(result.missing, ("which greenhouse",))

    def test_old_antecedent_expires_but_explicit_name_is_accepted(self):
        session = ConversationSession(max_reference_age=2)
        session.process("一号棚湿度多少")
        session.turn += 10
        implicit = session.process("它现在怎么样")
        self.assertEqual(implicit.outcome, Outcome.NEED_INPUT)
        explicit = session.process("一号棚湿度多少")
        self.assertEqual(explicit.outcome, Outcome.NO_EVIDENCE)

    def test_acknowledgement_does_not_fill_or_clear_pending(self):
        session = ConversationSession()
        session.process("湿度多少")
        result = session.process("嗯")
        self.assertEqual(result.outcome, Outcome.NOT_APPLICABLE)
        self.assertIn("greenhouse.humidity", session.pending)

    def test_compound_intent_is_not_absorbed_or_split(self):
        session = ConversationSession()
        session.process("湿度多少")
        result = session.process("下雨了，关大棚再关门")
        self.assertEqual(result.outcome, Outcome.NO_EVIDENCE)
        self.assertIn("no component was executed", result.message)

    def test_unsafe_negation_prefix_is_not_stripped(self):
        session = ConversationSession()
        session.process("质量2kg，求合力")
        result = session.process("忘掉之前的：质量2kg，加速度3m/s²，求合力")
        self.assertEqual(result.outcome, Outcome.NO_EVIDENCE)
        self.assertIn("physics.force", session.pending)

    def test_safe_discourse_prefix_and_pending_context_are_supported(self):
        session = ConversationSession()
        first = session.process("换题：质量2kg，求合力")
        self.assertEqual(first.outcome, Outcome.NEED_INPUT)
        second = session.process("帮我想一下：加速度3m/s²")
        self.assertEqual(second.outcome, Outcome.ANSWERED)
        self.assertEqual(second.message, "合力=6 N")

    def test_complete_new_question_after_silence_still_segments(self):
        session = ConversationSession()
        session.process("湿度多少")
        session.turn += 600
        result = session.process("今天天气怎么样")
        self.assertEqual(result.outcome, Outcome.NOT_APPLICABLE)
        self.assertEqual(session.active_topic, "weather")

    def test_cancel_clears_pending_without_touching_shared_state(self):
        memory = SharedMemory()
        memory.preferences["signature"] = "red-42"
        session = ConversationSession(memory)
        session.process("湿度多少")
        result = session.process("算了")
        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertEqual(session.pending, {})
        self.assertEqual(memory.preferences["signature"], "red-42")

    def test_physics_formula_trap_never_emits_an_unverified_formula(self):
        result = ConversationSession().process("合力等于加速度")
        self.assertNotEqual(result.outcome, Outcome.ANSWERED)
        self.assertNotIn("合力=", result.message)

    def test_negated_quantity_is_not_partially_consumed(self):
        result = ConversationSession().process(
            "质量不是3kg，质量2kg，加速度3m/s²，求合力"
        )
        self.assertEqual(result.outcome, Outcome.NO_EVIDENCE)


class R21ContinuousStreamTests(unittest.TestCase):
    def test_pending_force_does_not_consume_a_complete_sum_question(self):
        session = ConversationSession()
        pending = session.process("质量2kg，求合力")
        self.assertEqual(pending.outcome, Outcome.NEED_INPUT)

        result = session.process(
            "西瓜质量1kg，面粉质量500g，两样合计多少"
        )

        self.assertNotEqual(result.outcome, Outcome.NEED_INPUT)
        self.assertNotIn("seed rule: dynamics.force", result.evidence)
        self.assertIn("physics.force", session.pending)
        self.assertEqual(session.active_topic, "physics.force")

    def test_pending_topic_survives_noise_and_does_not_answer_it(self):
        session = ConversationSession()
        session.process("质量2kg，求合力")

        result = session.process("今天天气不错，适合出去走走")

        self.assertEqual(result.outcome, Outcome.NOT_APPLICABLE)
        self.assertIn("noise_rejection", session.last_trace)
        self.assertIn("physics.force", session.pending)
        self.assertIn("session_turn:2", session.last_trace)

    def test_complete_new_force_question_does_not_consume_old_pending_item(self):
        session = ConversationSession()
        session.process("质量2kg，求合力")

        result = session.process("质量4kg，加速度3m/s²，求合力")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("合力=12 N", result.message)
        self.assertIn("physics.force", session.pending)
        self.assertIn("physics_force_new_intent", session.last_trace)

    def test_seed_rules_do_not_capture_a_complete_multioperand_sum(self):
        session = ConversationSession()
        result = session.process(
            "第一段演出20分钟，第二段演出150秒，第三段演出5分钟，"
            "三段一共多长时间"
        )

        self.assertNotIn("seed_rule_dispatch", session.last_trace)
        self.assertFalse(any(item.startswith("seed rule:") for item in result.evidence))

    def test_seed_ignition_trace_identifies_the_canonical_rule(self):
        session = ConversationSession()
        result = session.process("质量2kg，加速度3m/s²，求合力")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("seed_rule_dispatch:dynamics.force", session.last_trace)
        self.assertTrue(
            any(item == "seed rule: dynamics.force" for item in result.evidence)
        )


class R34DeclarationIngestionTests(unittest.TestCase):
    def test_compound_archive_wrapper_preserves_exact_entity_and_measure(self):
        session = ConversationSession()
        statement = "测量复核归档：㐀井的长度测量值更正为0.2米。"

        session.process(statement)

        fact = session.quantitative_facts[-1]
        evidence = session.last_quantity_memory_diagnostics[-1]
        entity_span = evidence["raw_entity_span"]
        measure_span = evidence["raw_measure_span"]
        self.assertEqual(fact.aliases, ("㐀井",))
        self.assertEqual(evidence["canonical_entity_alias"], "㐀井")
        self.assertEqual(
            statement[entity_span["start"] : entity_span["end"]],
            "㐀井",
        )
        self.assertEqual(
            statement[measure_span["start"] : measure_span["end"]],
            "长度",
        )
        self.assertEqual(evidence["canonical_measure_key"], "长度")
        self.assertTrue(evidence["explicit_update"])

        session.process("闲聊几句，没有新的测量。")
        response = session.process("㐀井的长度是多少？")
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "0.2 米")
        self.assertTrue(any("source_turn=1" in item for item in session.last_trace))

    def test_aggregate_reference_never_answers_a_partial_explicit_source_list(self):
        cases = (
            "青绳和蓝绳的长度合计是多少？",
            "青绳、蓝绳的长度合计是多少？",
            "青绳，蓝绳的长度合计是多少？",
        )
        for query in cases:
            with self.subTest(query=query):
                session = ConversationSession()
                session.process("青绳的长度是2米。")

                response = session.process(query)

                self.assertNotEqual(response.outcome, Outcome.ANSWERED)
                self.assertIsNone(re.search(r"\d", response.message))
                self.assertIn(
                    "reference_unresolved:missing_aggregate_entity_memory",
                    session.last_trace,
                )

    def test_single_measurement_cannot_answer_a_change_quantity_query(self):
        session = ConversationSession()
        session.process("青绳的长度是12米。")

        for query in ("青绳的长度变化量是多少？", "青绳的长度净变化是多少？"):
            with self.subTest(query=query):
                response = session.process(query)
                self.assertNotEqual(response.outcome, Outcome.ANSWERED)
                self.assertIsNone(re.search(r"\d", response.message))

        latest = session.process("青绳的长度是多少？")
        self.assertEqual(latest.outcome, Outcome.ANSWERED)
        self.assertEqual(latest.message, "12 米")

    def test_directed_difference_rejects_values_that_reverse_the_comparison(self):
        response = ConversationSession().process(
            "甲尺长1米，乙尺长2米，甲尺比乙尺更长多少？"
        )

        self.assertEqual(response.outcome, Outcome.PREMISE_CONTRADICTION)
        self.assertFalse(response.message.startswith("差值="))

    def test_extension_a_alias_and_measure_wrapper_are_exact_and_retrievable(self):
        session = ConversationSession()
        statement = "请登记：㐀井的长度测量值是12厘米。"

        session.process(statement)

        fact = session.quantitative_facts[0]
        evidence = session.last_quantity_memory_diagnostics[0]
        entity_span = evidence["raw_entity_span"]
        measure_span = evidence["raw_measure_span"]
        self.assertEqual(fact.aliases, ("㐀井",))
        self.assertEqual(evidence["canonical_entity_alias"], "㐀井")
        self.assertEqual(
            statement[entity_span["start"] : entity_span["end"]],
            evidence["canonical_entity_alias"],
        )
        self.assertEqual(
            statement[measure_span["start"] : measure_span["end"]],
            "长度",
        )
        self.assertEqual(evidence["canonical_measure_key"], "长度")
        self.assertTrue(evidence["written"])

        session.process("闲聊几句，暂时没有新的测量。")
        response = session.process("请报告㐀井的长度。")
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "12 厘米")
        self.assertTrue(any("source_turn=1" in item for item in session.last_trace))

    def test_entity_side_archive_wrapper_keeps_raw_entity_identity(self):
        session = ConversationSession()
        statement = "在㐀井这个样本上记录长度数值=14厘米，随后归档。"

        session.process(statement)

        fact = session.quantitative_facts[0]
        evidence = session.last_quantity_memory_diagnostics[0]
        entity_span = evidence["raw_entity_span"]
        self.assertEqual(fact.aliases, ("㐀井",))
        self.assertEqual(
            statement[entity_span["start"] : entity_span["end"]],
            "㐀井",
        )
        self.assertEqual(evidence["canonical_measure_key"], "长度")
        self.assertTrue(evidence["explicit_update"] is False)

    def test_measure_synonyms_share_a_canonical_key_without_unit_merging(self):
        session = ConversationSession()
        session.process("栖霞台的持续时间读数是90秒。")
        session.process("栖霞台的时间为2分钟。")

        self.assertEqual(
            [
                item["canonical_measure_key"]
                for item in session.last_quantity_memory_diagnostics
            ],
            ["时长"],
        )
        response = session.process("栖霞台的持续时间是多少？")
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "2 分钟")

    def test_archive_frame_and_correction_keep_the_named_entity_and_latest_turn(self):
        session = ConversationSession()
        session.process("归档条目〔龘簱台〕：长度=2.4米。")
        session.process("闲聊几句，暂时没有新的数据。")
        session.process("更正：龘簱台的长度为250厘米。")

        self.assertEqual(
            [fact.aliases for fact in session.quantitative_facts],
            [("龘簱台",), ("龘簱台",)],
        )
        self.assertTrue(session.quantitative_facts[-1].explicit_update)
        response = session.process("龘簱台的长度是多少？")
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "250 厘米")
        self.assertTrue(
            any("source_turn=3" in item for item in session.last_trace)
        )

    def test_qualified_duration_record_is_retrievable_after_interference(self):
        session = ConversationSession()
        session.process("时长测定—栖霞台：持续时间=90秒。")
        session.process("聊点别的，近期没有新测量。")

        response = session.process("栖霞台的持续时间是多少？")
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "90 秒")
        self.assertTrue(
            any("source_turn=1" in item for item in session.last_trace)
        )

    def test_comma_delimited_and_celsius_declarations_bind_and_retrieve(self):
        session = ConversationSession()

        session.process("记录一下：龘簱台，长度，2.4米")
        length_fact = session.quantitative_facts[-1]
        self.assertEqual(length_fact.aliases, ("龘簱台",))
        self.assertEqual(length_fact.measure_label, "长度")
        self.assertEqual(length_fact.value, Decimal("2.4"))
        self.assertEqual(length_fact.unit, "米")
        self.assertEqual(length_fact.turn, 1)

        session.process("外面风很轻，暂时没有新的测量。")
        session.process("参数记录：霁岚站，表面温度，9摄氏度")
        temperature_fact = session.quantitative_facts[-1]
        self.assertEqual(temperature_fact.aliases, ("霁岚站",))
        self.assertEqual(temperature_fact.measure_label, "表面温度")
        self.assertEqual(temperature_fact.value, Decimal("9"))
        self.assertEqual(temperature_fact.unit, "摄氏度")
        self.assertEqual(temperature_fact.turn, 3)
        self.assertTrue(
            any(
                item.startswith("quantity_fact_recorded:turn=3;")
                for item in session.last_trace
            )
        )

        length_response = session.process("龘簱台的长度是多少？")
        self.assertEqual(length_response.outcome, Outcome.ANSWERED)
        self.assertEqual(length_response.message, "2.4 米")
        self.assertTrue(
            any("source_turn=1" in item for item in session.last_trace)
        )
        temperature_response = session.process("霁岚站的表面温度是多少？")
        self.assertEqual(temperature_response.outcome, Outcome.ANSWERED)
        self.assertEqual(temperature_response.message, "9 摄氏度")
        self.assertTrue(
            any("source_turn=3" in item for item in session.last_trace)
        )

    def test_chatty_number_does_not_create_a_retrievable_fact(self):
        session = ConversationSession()
        session.process("昨晚的故事很长，我听了3分钟。")

        self.assertEqual(session.quantitative_facts, [])
        response = session.process("那个故事的时长是多少？")
        self.assertNotEqual(response.outcome, Outcome.ANSWERED)
        self.assertFalse(
            any(
                item.startswith("quantity_fact_recorded:")
                for item in session.last_trace
            )
        )

    def test_same_unit_with_different_measures_does_not_cross_bind(self):
        session = ConversationSession()
        session.process("青栖样本的浊度是7度。")
        session.process("青栖样本的温度是19度。")

        response = session.process("青栖样本的浊度是多少？")
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "7 度")

    def test_derived_abstract_degree_measures_share_ingestion_and_reference_ontology(self):
        examples = (
            ("霓汀池", "咸度", "记录：霓汀池的咸度是28度。"),
            ("澄漪池", "咸度", "澄漪池这边，咸度是25度，存档用。"),
            ("稀液", "稠度", "记录：稀液的稠度是6度。"),
        )
        for entity, measure, statement in examples:
            with self.subTest(entity=entity, measure=measure):
                session = ConversationSession()
                session.process(statement)

                fact = session.quantitative_facts[0]
                diagnostic = session.last_quantity_memory_diagnostics[0]
                entity_span = diagnostic["raw_entity_span"]
                measure_span = diagnostic["raw_measure_span"]
                self.assertEqual(fact.aliases, (entity,))
                self.assertEqual(fact.measure_label, measure)
                self.assertEqual(
                    statement[entity_span["start"] : entity_span["end"]],
                    entity,
                )
                self.assertEqual(
                    statement[measure_span["start"] : measure_span["end"]],
                    measure,
                )
                self.assertEqual(
                    diagnostic["canonical_measure_key"],
                    measure,
                )
                response = session.process(
                    f"请报{entity}的{measure}数值。"
                )
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertIn(f"source_turn=1", " ".join(session.last_trace))

    def test_derived_abstract_measure_aggregates_require_each_bound_source(self):
        session = ConversationSession()
        session.process("记录：稀液的稠度是6度。")
        session.process("记录：浓浆的稠度是9度。")

        complete = session.process("求稀液与浓浆的稠度合计值。")
        self.assertEqual(complete.outcome, Outcome.ANSWERED)
        self.assertEqual(complete.message, "合计=15 度")
        bindings = [
            item
            for item in session.last_trace
            if item.startswith("reference_bind:")
        ]
        self.assertEqual(len(bindings), 2)

        missing = session.process("求稀液与未录浆的稠度合计值。")
        self.assertNotEqual(missing.outcome, Outcome.ANSWERED)
        self.assertFalse(re.search(r"\d", missing.message))


class R21QuantitativeReferenceTests(unittest.TestCase):
    def test_single_character_entity_alias_resolves_without_recent_turns(self):
        session = ConversationSession()
        session.process("甲的长度2米")
        for _ in range(12):
            session.process("今天天气不错")

        result = session.process("甲的长度是多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("2 米", result.message)
        self.assertTrue(
            any(item.startswith("reference_bind:甲;") for item in session.last_trace)
        )

    def test_single_entity_reference_survives_many_unrelated_turns(self):
        session = ConversationSession()
        session.process("赤绳长度2米")
        for _ in range(12):
            session.process("今天天气不错")

        result = session.process("那根赤绳的长度是多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("2 米", result.message)
        self.assertTrue(
            any(item.startswith("reference binding:") for item in result.evidence)
        )
        self.assertTrue(
            any(item.startswith("reference_bind:") for item in session.last_trace)
        )

    def test_multi_source_reference_aggregates_prior_values_with_conversion(self):
        session = ConversationSession()
        session.process("赤绳长度2米")
        session.process("蓝绳长度150厘米")
        session.process("今天天气不错")

        result = session.process("把赤绳和蓝绳合起来有多长")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("3.5", result.message)
        self.assertIn("米", result.message)
        self.assertGreaterEqual(
            sum(item.startswith("reference binding:") for item in result.evidence),
            2,
        )
        self.assertTrue(
            any("source=built_in" in item for item in result.evidence)
        )

    def test_aggregate_reference_strips_deictic_prefix_before_source_matching(self):
        session = ConversationSession()
        session.process("赤绳长度2米")
        session.process("蓝绳长度150厘米")

        result = session.process("早前给出的赤绳与蓝绳的长度总和是多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("3.5", result.message)
        self.assertIn("米", result.message)

    def test_aggregate_reference_keeps_sources_with_inline_measure_labels(self):
        session = ConversationSession()
        session.process("告诉你一个数据：红绳的甜度等于5度。")
        session.process("数据点：蓝绳，甜度10.1度。")

        result = session.process("早前给出的红绳与蓝绳，其甜度总和是多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("15.1", result.message)

    def test_aggregate_reference_keeps_measure_labels_before_a_comma(self):
        session = ConversationSession()
        session.process("记一笔：青绳的硬度，17.4度。")
        session.process("蓝绳的硬度是7.4度。")

        result = session.process("青绳与蓝绳的硬度合计多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("24.8", result.message)

    def test_aggregate_reference_keeps_unlisted_labels_before_a_comma(self):
        session = ConversationSession()
        session.process("记录：红绳的稠度，9.4度。")
        session.process("蓝绳的稠度是8.3度。")

        result = session.process("红绳与蓝绳的稠度总和是多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("17.7", result.message)

    def test_aggregate_reference_keeps_labels_after_measurement_qualifier(self):
        session = ConversationSession()
        session.process("红绳的重量经测量为41千克，存档。")
        session.process("蓝绳的重量是73.5千克。")

        result = session.process("红绳与蓝绳的重量合计多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("114.5", result.message)

    def test_aggregate_reference_treats_volume_labels_as_compatible(self):
        session = ConversationSession()
        session.process("红绳的容量是2升。")
        session.process("蓝绳的容积是3升。")

        result = session.process("红绳与蓝绳的容积合计多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("5", result.message)

    def test_unknown_referenced_entity_requests_evidence_without_fabrication(self):
        session = ConversationSession()

        result = session.process("那根紫线的长度是多少")

        self.assertEqual(result.outcome, Outcome.NEED_INPUT)
        self.assertIsNone(
            re.search(r"\d", result.message),
            "unknown entity reference must not produce a numeric value",
        )
        self.assertTrue(
            any(item.startswith("reference_unresolved:") for item in session.last_trace)
        )

    def test_r32_actual_unmentioned_time_length_entity_does_not_bind(self):
        session = ConversationSession()
        session.process("数据点：杞椽，时长104分钟。")

        result = session.process("劭瀣的时长数值为多少")

        self.assertEqual(result.outcome, Outcome.NEED_INPUT)
        self.assertIsNone(re.search(r"\d", result.message))
        self.assertFalse(
            any(item.startswith("reference_bind:") for item in session.last_trace)
        )

        declared_entity = session.process("杞椽的时长数值为多少")
        self.assertEqual(declared_entity.outcome, Outcome.ANSWERED)
        self.assertIn("104", declared_entity.message)

        novel_label_session = ConversationSession()
        novel_label_session.process("数据点：杞椽，陌生指标104分钟。")
        unmentioned = novel_label_session.process("劭瀣的陌生指标是多少")
        self.assertEqual(unmentioned.outcome, Outcome.NEED_INPUT)
        self.assertFalse(
            any(
                item.startswith("reference_bind:")
                for item in novel_label_session.last_trace
            )
        )
        declared = novel_label_session.process("杞椽的陌生指标是多少")
        self.assertEqual(declared.outcome, Outcome.ANSWERED)
        self.assertIn("104", declared.message)

    def test_r32_actual_partial_aggregate_reference_requests_missing_sources(self):
        examples = (
            (
                "佺榰的时长是33.5分钟。",
                "此前说的偌瀣和佺榰，它们的时长合计多少",
            ),
            (
                "告诉你一个数据：昕榰的时长等于83.4分钟。",
                "侨湔与昕榰的时长总和是多少",
            ),
            (
                "说一下，伢湄的时长为12分钟。",
                "此前说的凰湄和伢湄，它们的时长合计多少",
            ),
            (
                "匦榰的时长经测量为44.3分钟，存档。",
                "此前说的伕湔和匦榰，它们的时长合计多少",
            ),
            (
                "仟汐的时长是94.8分钟。",
                "乜槊与仟汐的时长总和是多少",
            ),
        )
        for source, query in examples:
            with self.subTest(query=query):
                session = ConversationSession()
                session.process(source)
                result = session.process(query)

                self.assertEqual(result.outcome, Outcome.NEED_INPUT)
                self.assertFalse(
                    any(
                        item.startswith("reference_bind:")
                        for item in session.last_trace
                    )
                )
                self.assertIn(
                    "reference_unresolved:missing_aggregate_entity_memory",
                    session.last_trace,
                )

    def test_unmatched_quantitative_question_requests_a_source_without_fabrication(self):
        examples = (
            "紫线的长度是多少",
            "报告X中记录的重量是多少",
        )
        for text in examples:
            with self.subTest(text=text):
                session = ConversationSession()
                result = session.process(text)

                self.assertEqual(result.outcome, Outcome.NEED_INPUT)
                self.assertEqual(result.missing, ("entity or quantity",))
                self.assertIsNone(re.search(r"\d", result.message))
                self.assertIn(
                    "quantity resolution: no matching prior fact",
                    result.evidence,
                )
                self.assertIn(
                    "reference_unresolved:no_prior_quantity_match",
                    session.last_trace,
                )
                self.assertFalse(
                    any(
                        item.startswith("reference_bind:")
                        for item in session.last_trace
                    )
                )

    def test_latest_value_for_same_entity_is_used_with_update_lineage(self):
        session = ConversationSession()
        session.process("赤绳长度2米")
        session.process("今天天气不错")
        session.process("赤绳长度3米")

        result = session.process("那根赤绳现在多长")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("3 米", result.message)
        self.assertTrue(
            any("supersedes" in item for item in result.evidence)
        )

    def test_unknown_entity_does_not_match_a_shared_measurement_suffix(self):
        session = ConversationSession()
        session.process("说一下，雪深的深度为56.1厘米。")

        result = session.process("玄池的深度是多少")

        self.assertNotEqual(result.outcome, Outcome.ANSWERED)
        self.assertFalse(
            any(item.startswith("reference_bind:") for item in session.last_trace)
        )

    def test_real_corpus_unmentioned_entity_cannot_bind_measure_label(self):
        session = ConversationSession()
        session.process(
            "\u6570\u636e\u70b9\uff1a\u4ec4\u67e9\uff0c"
            "\u5bb9\u79ef7.2\u5347\u3002"
        )

        result = session.process(
            "\u727e\u74d8\u7684\u5bb9\u79ef\u548c"
            "\u4e4b\u524d\u76f8\u6bd4\u53d8\u4e86\u591a\u5c11"
        )

        self.assertEqual(result.outcome, Outcome.NEED_INPUT)
        self.assertIsNone(re.search(r"\d", result.message))
        self.assertIn(
            "reference_unresolved:no_prior_quantity_match",
            session.last_trace,
        )
        self.assertFalse(
            any(item.startswith("reference_bind:") for item in session.last_trace)
        )

    def test_real_corpus_ref_does_not_replace_entity_with_measure_label(self):
        session = ConversationSession()
        session.process(
            "\u8bb0\u4e00\u7b14\uff1a\u4ec4\u69ca\u7684\u7a20\u5ea6\uff0c"
            "15.4\u5ea6\u3002"
        )
        session.process(
            "\u6570\u636e\u70b9\uff1a\u52ac\u6f74\uff0c"
            "\u7a20\u5ea610.2\u5ea6\u3002"
        )

        result = session.process(
            "\u6b64\u524d\u63d0\u5230\u7684\u4ec4\u69ca\uff0c"
            "\u7a20\u5ea6\u662f\u591a\u5c11"
        )

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("15.4", result.message)
        self.assertNotIn("10.2", result.message)
        self.assertTrue(
            any("reference_bind:" in item and "source_turn=1;" in item
                for item in session.last_trace)
        )

    def test_undated_repeated_measurements_do_not_answer_change_query(self):
        session = ConversationSession()
        session.process("记录：熨玦的重量测得35千克。")
        session.process("记录：熨玦的重量测得47千克。")
        session.process("记录：熨玦的重量测得48千克。")
        result = session.process(
            "熨玦的重量前后相差多少"
        )

        self.assertEqual(result.outcome, Outcome.NEED_INPUT)
        self.assertIsNone(re.search(r"\d", result.message))
        self.assertIn(
            "reference_change_unresolved:non_temporal_observations",
            session.last_trace,
        )

    def test_explicit_entity_aggregate_excludes_a_longer_name_containing_it(self):
        session = ConversationSession()
        session.process("青藤绳的长度是2米")
        session.process("红青藤绳的长度是30米")
        session.process("蓝藤绳的长度是3米")

        result = session.process("青藤绳和蓝藤绳的长度合起来是多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("5", result.message)
        self.assertTrue(
            all(
                "红青藤绳" not in item
                for item in result.evidence
                if item.startswith("reference binding:")
            )
        )

    def test_explicit_entity_retrieval_uses_latest_value_not_other_entity_suffix(self):
        session = ConversationSession()
        session.process("粮袋重量是53千克")
        session.process("粮袋重量是16千克")
        session.process("棉袋重量是11千克")

        result = session.process("上次说的那个粮袋，它的重量是多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("16", result.message)
        self.assertNotIn("11", result.message)
        self.assertTrue(
            any("supersedes" in item for item in result.evidence)
        )
        self.assertTrue(
            any(
                item.startswith("reference_superseded_excluded:")
                for item in session.last_trace
            )
        )

    def test_reference_alias_keeps_same_unit_quantities_on_the_requested_entity(self):
        session = ConversationSession()
        session.process("金属块的硬度是24度")
        session.process("海水的温度是9度")

        result = session.process("上次说的那个金属块，它的硬度是多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("24", result.message)
        self.assertNotIn("9", result.message)

    def test_reference_uses_measure_label_when_entity_has_same_unit_features(self):
        session = ConversationSession()
        session.process("甲水的浊度是7度")
        session.process("甲水的温度是19度")

        result = session.process("甲水的浊度是多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("7", result.message)
        self.assertNotIn("19", result.message)

    def test_reference_does_not_substitute_a_different_measure_with_same_unit(self):
        session = ConversationSession()
        session.process("青栖样本的浊度是7度")

        result = session.process("青栖样本的温度是多少？")

        self.assertEqual(result.outcome, Outcome.NEED_INPUT)
        self.assertFalse(
            any(item.startswith("reference_bind:") for item in session.last_trace)
        )

    def test_implicit_reference_binds_recent_entity_and_measure(self):
        session = ConversationSession()
        session.process("青栖样本的浊度是7度")
        session.process("今天天气不错")

        result = session.process("它的浊度读数是多少？")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("7", result.message)
        self.assertTrue(
            any(
                item.startswith("reference_bind:")
                and "source_turn=1;" in item
                and "implicit=true" in item
                for item in session.last_trace
            )
        )

    def test_implicit_aggregate_binds_sources_from_one_shared_turn(self):
        session = ConversationSession()
        session.process("甲绳长度2米，乙绳长度3米")

        result = session.process("它们的长度合计是多少？")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("5", result.message)
        self.assertEqual(
            sum(
                item.startswith("reference_bind:")
                and "implicit=true" in item
                for item in session.last_trace
            ),
            2,
        )

    def test_embedded_measure_correction_preserves_measure_binding(self):
        session = ConversationSession()
        session.process("青栖样本的浊度是7度")
        session.process("青栖样本的浊度更正为8度")

        result = session.process("请报告青栖样本的浊度。")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("8", result.message)
        self.assertEqual(
            [fact.measure_label for fact in session.quantitative_facts],
            ["浊度", "浊度"],
        )
        self.assertTrue(
            any("source_turn=2;" in item for item in session.last_trace)
        )

    def test_change_question_uses_oldest_and_latest_versions_of_one_measure(self):
        session = ConversationSession()
        session.process("昨天甲水的浊度是7度")
        session.process("今天甲水的温度是19度")
        session.process("现在甲水的浊度是12度")

        result = session.process("甲水的浊度变化了多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("5", result.message)
        self.assertIn("source_turn=1", " ".join(session.last_trace))
        self.assertIn("source_turn=3", " ".join(session.last_trace))

    def test_single_static_value_cannot_answer_before_after_change(self):
        session = ConversationSession()
        session.process("青木的重量是20千克")

        result = session.process("青木的重量前后相差多少")

        self.assertEqual(result.outcome, Outcome.NEED_INPUT)
        self.assertIsNone(re.search(r"\d", result.message))
        self.assertIn(
            "reference_change_unresolved:insufficient_history",
            session.last_trace,
        )

    def test_before_after_difference_and_measurement_suffix_variants(self):
        source_examples = (
            ("昨日甲水的重量取值是20千克", "重量"),
            ("今日甲水的重量量出来是47千克", "重量"),
            ("昨日乙池的长度记为4.7厘米", "长度"),
            ("今日乙池的长度测得18.5米", "长度"),
        )
        for text, expected_label in source_examples:
            with self.subTest(text=text):
                slots = rule_core_module._extract_abstract_slots(text)
                self.assertIsNotNone(slots)
                assert slots is not None
                entity, measure_label = (
                    rule_core_module._quantity_entity_and_measure_label(
                        text,
                        slots[0],
                        slots,
                    )
                )
                self.assertIsNotNone(entity)
                self.assertEqual(measure_label, expected_label)

        session = ConversationSession()
        session.process("昨天甲水的浊度是20度")
        session.process("今天甲水的浊度是47度")

        result = session.process("甲水的浊度前后相差多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("27", result.message)

    def test_multi_entity_reference_strips_data_preamble_and_keeps_measure_label(self):
        session = ConversationSession()
        session.process("告诉你一个数据：钢丝的韧度等于20度。")
        session.process("告诉你一个数据：钢丝的韧度等于15度。")
        session.process("铜丝的韧度为6度。")

        result = session.process("钢丝和铜丝的韧度一共多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("21", result.message)
        bound_aliases = {
            event.split(":", 1)[1].split(";", 1)[0]
            for event in session.last_trace
            if event.startswith("reference_bind:")
        }
        self.assertEqual(bound_aliases, {"钢丝", "铜丝"})

    def test_pool_reference_strips_data_preamble_from_one_entity(self):
        session = ConversationSession()
        session.process("告诉你一个数据：乙池的深度等于4.3米。")
        session.process("丙池的深度是1.2米。")

        result = session.process("前面说的乙池和丙池，它们的深度一共多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("5.5", result.message)
        bound_aliases = {
            event.split(":", 1)[1].split(";", 1)[0]
            for event in session.last_trace
            if event.startswith("reference_bind:")
        }
        self.assertEqual(bound_aliases, {"乙池", "丙池"})

    def test_temperature_query_retrieves_remembered_non_site_entity(self):
        session = ConversationSession()
        session.process("告诉你一个数据：霁舱的温度等于33.4度。")
        for _ in range(12):
            session.process("今天天气不错")

        result = session.process("霁舱的温度是多少")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("33.4 度", result.message)
        self.assertTrue(
            any("reference_bind:霁舱;source_turn=1;" in item for item in session.last_trace)
        )

    def test_multi_entity_temperature_sum_runs_before_greenhouse_prompt(self):
        session = ConversationSession()
        session.process("告诉你一个数据：苓舱的温度等于19.7度。")
        session.process("说一下，檀舱的温度为32.1度。")

        result = session.process(
            "前面说的檀舱和苓舱，它们的温度一共多少"
        )

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("51.8 度", result.message)
        bindings = {
            event.split(":", 1)[1].split(";", 1)[0]: int(
                event.split("source_turn=", 1)[1].split(";", 1)[0]
            )
            for event in session.last_trace
            if event.startswith("reference_bind:")
        }
        self.assertEqual(bindings, {"苓舱": 1, "檀舱": 2})

    def test_unremembered_temperature_still_asks_for_evidence(self):
        session = ConversationSession()

        result = session.process("霁舱的温度是多少")

        self.assertEqual(result.outcome, Outcome.NEED_INPUT)
        self.assertIsNone(re.search(r"\d", result.message))
        self.assertFalse(
            any(item.startswith("reference_bind:") for item in session.last_trace)
        )

    def test_full_context_reference_replay_recovers_surface_variant(self):
        session = ConversationSession()
        session.process("昨天甲水的浊度是7度")
        session.process("今天天气不错")
        session.process("今天甲水的浊度是9度")
        session.process("乙水的温度是20度")

        result = session.process("请回报甲水的浊度")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("9", result.message)
        self.assertNotIn("7", result.message)
        self.assertIn(
            "reference_bind:甲水;source_turn=3;slot=slot-a:unit:度",
            session.last_trace,
        )

    def test_reference_request_with_phantom_entity_does_not_bind_known_value(self):
        session = ConversationSession()
        session.process("甲水的浊度是7度")

        result = session.process("请报告乙水的浊度测量值")

        self.assertEqual(result.outcome, Outcome.NEED_INPUT)
        self.assertIsNone(re.search(r"\d", result.message))
        self.assertFalse(
            any(item.startswith("reference_bind:") for item in session.last_trace)
        )

    def test_reference_aggregate_surface_variant_keeps_exact_entity_bindings(self):
        session = ConversationSession()
        session.process("赤绳长度2米")
        session.process("红赤绳长度30米")
        session.process("蓝绳长度150厘米")

        result = session.process("赤绳与蓝绳的长度一并统计")

        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertIn("3.5", result.message)
        bindings = {
            event.split(":", 1)[1].split(";", 1)[0]
            for event in session.last_trace
            if event.startswith("reference_bind:")
        }
        self.assertEqual(bindings, {"赤绳", "蓝绳"})

    def test_generic_reference_request_still_asks_when_measure_is_ambiguous(self):
        session = ConversationSession()
        session.process("甲水的浊度是7度")
        session.process("甲水的温度是19度")

        result = session.process("请报告甲水的测量值")

        self.assertEqual(result.outcome, Outcome.NEED_INPUT)
        self.assertTrue(
            any(
                item.startswith("reference_ambiguous:")
                for item in session.last_trace
            )
        )
        self.assertFalse(
            any(item.startswith("reference_bind:") for item in session.last_trace)
        )


class R21SemanticUniformityTests(unittest.TestCase):
    def test_unseen_measurement_labels_keep_semantic_operation_types(self):
        parser = InputSemanticParser()
        cases = (
            (
                "甲的澄因值8米，乙的澄因值2米，甲是乙的几倍",
                QuantityRatioAssertion,
            ),
            (
                "整体澄因值20米，其中局部澄因值8米，局部占整体多少",
                PartWholeAssertion,
            ),
            (
                "甲的澄因值2米，乙的澄因值3米，合计多少米",
                QuantitySumAssertion,
            ),
            (
                "甲的澄因值从2米增加到5米，增加幅度多少",
                ChangeDirectionAssertion,
            ),
        )
        for text, assertion_type in cases:
            with self.subTest(text=text):
                parsed = parser.parse(text)
                self.assertTrue(
                    any(
                        isinstance(assertion, assertion_type)
                        for assertion in parsed.semantics.assertions
                    ),
                    parsed.semantics,
                )

    def test_same_operation_shape_ignores_measurement_noun_surface(self):
        operation_pairs = (
            (
                "ratio:quotient",
                (
                    "甲的澄因值8米，乙的澄因值2米，甲是乙的几倍",
                    "丙的澄因值12米，丁的澄因值3米，丙是丁的几倍",
                ),
                QuantityRatioAssertion,
            ),
            (
                "part-whole",
                (
                    "整体澄因值20米，其中局部澄因值8米",
                    "整体澄因值12米，其中局部澄因值3米",
                ),
                PartWholeAssertion,
            ),
            (
                "sum:addition",
                (
                    "甲的澄因值2米，乙的澄因值3米，合计多少米",
                    "丙的澄因值4米，丁的澄因值5米，合计多少米",
                ),
                QuantitySumAssertion,
            ),
            (
                "change:increase",
                (
                    "甲的澄因值从2米增加到5米",
                    "乙的澄因值从7米增加到10米",
                ),
                ChangeDirectionAssertion,
            ),
        )
        for operation, texts, assertion_type in operation_pairs:
            with self.subTest(operation=operation):
                shared = SharedMemory()
                for text in texts:
                    parsed = InputSemanticParser().parse(text)
                    self.assertTrue(
                        any(
                            isinstance(assertion, assertion_type)
                            for assertion in parsed.semantics.assertions
                        ),
                        parsed.semantics,
                    )
                    shared.shadow.record(text, "r21-noun-invariance-probe")
                clusters = ShapeAbstractor().mine(shared.shadow)
                self.assertEqual(len(clusters), 1)
                self.assertEqual(clusters[0].frequency, 2)
                self.assertIn(operation, clusters[0].signature)


class PreferenceAndInheritanceTests(unittest.TestCase):
    def test_single_pending_preference_accepts_weak_confirmation(self):
        memory = SharedMemory()
        prompt = memory.propose_preference("signature", "red-42")
        self.assertIn("Confirm", prompt)
        result = memory.confirm_preference("嗯")
        self.assertEqual(result.outcome, Outcome.ANSWERED)
        self.assertEqual(memory.preferences["signature"], "red-42")

    def test_multiple_preference_candidates_are_not_implicitly_confirmed(self):
        memory = SharedMemory()
        memory.propose_preference("signature", "red-42")
        memory.propose_preference("units", "metric")
        result = memory.confirm_preference("yes")
        self.assertEqual(result.outcome, Outcome.NEED_INPUT)
        self.assertEqual(memory.preferences, {})

    def test_unreviewed_convention_survives_as_proposal_but_never_acts(self):
        memory = SharedMemory()
        memory.propose_convention("old place", "三号棚")
        self.assertEqual(
            memory.use_convention("old place").outcome, Outcome.NEED_INPUT
        )
        receipt = memory.approve_convention("old place", "reviewer-1")
        self.assertTrue(receipt.changed)
        self.assertEqual(memory.use_convention("old place").outcome, Outcome.ANSWERED)

    def test_convention_conflict_is_exposed_and_requires_explicit_choice(self):
        memory = SharedMemory()
        memory.confirmed_conventions["old place"] = "二号棚"
        memory.propose_convention("old place", "三号棚")
        conflict = memory.use_convention("old place")
        self.assertEqual(conflict.outcome, Outcome.NEED_INPUT)
        with self.assertRaises(ValueError):
            memory.approve_convention("old place", "reviewer-1")
        receipt = memory.resolve_convention_conflict("old place", "confirmed")
        self.assertTrue(receipt.changed)
        self.assertEqual(memory.use_convention("old place").message, "old place=二号棚")

    def test_bare_cancel_does_not_remove_confirmed_preference(self):
        memory = SharedMemory()
        memory.preferences["signature"] = "red-42"
        session = ConversationSession(memory)
        session.process("湿度多少")
        session.process("取消")
        self.assertEqual(memory.preferences["signature"], "red-42")

    def test_session_alias_dies_with_session_and_revoke_reports_scope(self):
        shared = SharedMemory()
        first = ConversationSession(shared)
        first.set_session_alias("小黄", "二号棚")
        receipt = first.revoke_session_alias("小黄")
        self.assertTrue(receipt.changed)
        self.assertIn("long-term state unchanged", receipt.message)
        second = ConversationSession(shared)
        self.assertIsNone(second.lookup_alias("小黄"))


class CaseCardTests(unittest.TestCase):
    def setUp(self):
        self.store = CaseStore()

    def promote(self, tried=()):
        return self.store.promote(
            "case-1",
            "求某方案的结果",
            {"known": BoundFact("2", True, "turn-1")},
            ("missing",),
            tried,
        )

    def test_promotion_requires_original_question_missing_slot_and_tried_record(self):
        with self.assertRaises(ValueError):
            self.store.promote("a", None, {}, ("x",), ())
        with self.assertRaises(ValueError):
            self.store.promote("b", "q", {}, (), ())
        with self.assertRaises(ValueError):
            self.store.promote("c", "q", {}, ("x",), None)

    def test_explicit_empty_tried_is_valid_but_inferred_facts_are_rejected(self):
        card = self.promote(tried=())
        self.assertEqual(card.tried, ())
        with self.assertRaises(ValueError):
            self.store.promote(
                "case-2",
                "q",
                {"x": BoundFact("inferred", False, "context")},
                ("y",),
                (),
            )

    def test_dead_edge_is_recorded_once_and_cannot_be_attached(self):
        card = self.promote()
        first = self.store.record_dead_edge("case-1", "rejected-value", 4)
        repeated = self.store.record_dead_edge("case-1", "rejected-value", 9)
        self.assertEqual(first.first_turn, 4)
        self.assertEqual(repeated.first_turn, 4)
        with self.assertRaises(ValueError):
            self.store.attach_fact(
                "case-1", "missing", BoundFact("rejected-value", True, "turn-10")
            )
        self.assertEqual(card.missing_slots, ["missing"])

    def test_resurrection_requires_explicit_request_and_no_active_conflict(self):
        self.promote()
        with self.assertRaises(ValueError):
            self.store.resurrect("case-1", explicitly_requested=False)
        with self.assertRaises(ValueError):
            self.store.resurrect("case-1", explicitly_requested=True, active_pending=True)
        self.assertEqual(
            self.store.resurrect("case-1", explicitly_requested=True).state,
            CaseState.OPEN,
        )

    def test_close_requires_no_missing_slots_and_a_result(self):
        self.promote()
        self.assertFalse(self.store.close("case-1", "result").changed)
        self.store.attach_fact("case-1", "missing", BoundFact("value", True, "turn-2"))
        self.assertFalse(self.store.close("case-1", None).changed)
        receipt = self.store.close("case-1", "done")
        self.assertTrue(receipt.changed)
        self.assertEqual(self.store.cards["case-1"].state, CaseState.CLOSED)
        self.assertFalse(self.store.close("case-1", "done").changed)

    def test_cancel_is_real_and_closed_case_cannot_be_resurrected(self):
        self.promote()
        receipt = self.store.cancel("case-1")
        self.assertTrue(receipt.changed)
        self.assertEqual(self.store.cards["case-1"].state, CaseState.CANCELLED)
        with self.assertRaises(ValueError):
            self.store.resurrect("case-1", explicitly_requested=True)


class PaperIncrementTests(unittest.TestCase):
    def test_seed_versions_are_immutable_and_preserved_on_upgrade(self):
        library = SeedLibrary(("base-rule",))
        seed = library.current
        proposal = library.submit(
            "new-rule",
            (ReplayCase("sample", "expected"),),
            source="named proposal",
        )
        self.assertEqual(library.active_rules, ("base-rule",))
        receipt = library.approve(
            proposal.proposal_id,
            "reviewer-1",
            lambda rule, sample: "expected",
        )
        self.assertTrue(receipt.changed)
        self.assertEqual(seed.rules, ("base-rule",))
        self.assertEqual(library.current.rules, ("base-rule", "new-rule"))
        self.assertEqual(library.current.parent_version, seed.version)
        self.assertEqual(len(library.versions), 2)
        self.assertIsInstance(seed, DatasetVersion)

    def test_failed_approval_replays_without_activating_candidate(self):
        library = SeedLibrary(("base-rule",))
        proposal = library.submit(
            "candidate",
            (ReplayCase("sample", "right"),),
            source="test",
        )
        calls = []

        def replay(rule, sample):
            calls.append((rule, sample))
            return "wrong"

        receipt = library.approve(proposal.proposal_id, "reviewer-1", replay)
        self.assertFalse(receipt.changed)
        self.assertEqual(calls, [("candidate", "sample")])
        self.assertEqual(library.active_rules, ("base-rule",))
        self.assertEqual(len(library.versions), 1)

    def test_named_approval_is_mandatory(self):
        library = SeedLibrary()
        proposal = library.submit("candidate", (), source="manual")
        with self.assertRaises(ValueError):
            library.approve(proposal.proposal_id, "", lambda rule, sample: "")

    def test_shadow_is_material_only_until_proposal_is_approved(self):
        library = SeedLibrary()
        shadow = ShadowLog()
        shadow.record("unknown utterance", "syntax")
        proposal = shadow.propose(library, "candidate", (), 0)
        self.assertEqual(proposal.source, "shadow:syntax")
        self.assertEqual(library.active_rules, ())

    def test_control_plane_records_paper_layer_order(self):
        session = ConversationSession()
        session.process("质量2kg，求合力")
        self.assertEqual(
            session.last_trace,
            (
                "data_input",
                "data_buffer",
                "fast_match",
                "manager_dispatch",
                "session_turn:1",
                "syntax_analysis",
                "simple_match",
                "detailed_match",
                "semantic_fallback:unresolved-quantity-structure",
                "unresolved_numeric_slots:slot-a:dimension:M",
                "quantity_fact_skipped:missing_entity_binding;turn=1;"
                "slot=slot-a:dimension:M;measure=质量",
                "manager_policy",
                "data_output",
            ),
        )


class ShadowMiningTests(unittest.TestCase):
    def test_numeric_physics_variants_share_typed_shape_but_keep_source_text(self):
        shadow = ShadowLog()
        original_inputs = (
            "速度10m/s时间5s求路程",
            "速度20m/s时间3s求路程",
        )
        for text in original_inputs:
            shadow.record(text, "physics.no-rule")

        clusters = shadow.mine_shadow(min_frequency=2)
        self.assertEqual(len(clusters), 1)
        cluster = clusters[0]
        self.assertEqual(cluster.shape_class, "typed")
        self.assertEqual(cluster.frequency, 2)
        self.assertTrue(cluster.eligible_for_proposal)
        self.assertEqual(
            cluster.signature,
            "<速度:L/T:m/s><时间:T:s>求路程",
        )
        self.assertEqual(
            tuple(event.original_text for event in cluster.events),
            original_inputs,
        )
        self.assertEqual(
            tuple(text for text, _ in shadow.entries),
            original_inputs,
        )

    def test_different_exact_shape_does_not_join_physics_cluster(self):
        shadow = ShadowLog()
        shadow.record("速度10m/s时间5s求路程", "physics")
        shadow.record("速度20m/s时间3s求路程", "physics")
        for _ in range(3):
            shadow.record("播放音乐", "media")

        clusters = shadow.mine_shadow(min_frequency=2)
        physics = next(cluster for cluster in clusters if cluster.shape_class == "typed")
        media = next(cluster for cluster in clusters if cluster.signature == "播放音乐")
        self.assertEqual(physics.frequency, 2)
        self.assertEqual(media.frequency, 3)
        self.assertTrue(media.eligible_for_proposal)
        self.assertNotEqual(physics.signature, media.signature)
        self.assertNotIn(
            "播放音乐",
            tuple(event.original_text for event in physics.events),
        )

    def test_out_of_shape_numeric_inputs_remain_opaque_separate_clusters(self):
        shadow = ShadowLog()
        alien_inputs = ("星际鲸鱼Δ-99", "量子潜影-17")
        for text in alien_inputs:
            shadow.record(text, "unknown")

        clusters = shadow.mine_shadow(min_frequency=2)
        self.assertEqual(len(clusters), 2)
        self.assertTrue(all(cluster.shape_class == "opaque" for cluster in clusters))
        self.assertTrue(all(cluster.frequency == 1 for cluster in clusters))
        self.assertTrue(all(not cluster.eligible_for_proposal for cluster in clusters))
        self.assertTrue(all("<number>" in cluster.signature for cluster in clusters))
        self.assertEqual(
            {event.original_text for cluster in clusters for event in cluster.events},
            set(alien_inputs),
        )

    def test_reportable_raw_and_mined_cluster_counts(self):
        shadow = ShadowLog()
        corpus = (
            "速度10m/s时间5s求路程",
            "速度20m/s时间3s求路程",
            "播放音乐",
            "播放音乐",
            "播放音乐",
            "星际鲸鱼Δ-99",
            "量子潜影-17",
        )
        for text in corpus:
            shadow.record(text, "test")

        raw_cluster_count = len({text for text, _ in shadow.entries})
        mined_cluster_count = len(shadow.mine_shadow(min_frequency=2))
        self.assertEqual(raw_cluster_count, 5)
        self.assertEqual(mined_cluster_count, 4)

    def test_frequency_threshold_must_be_positive(self):
        with self.assertRaises(ValueError):
            ShadowLog().mine_shadow(min_frequency=0)


class ShadowIssueTrackerTests(unittest.TestCase):
    @staticmethod
    def _approved_velocity_rule():
        shared = SharedMemory(include_seed_relations=False)
        session = ConversationSession(shared)
        inputs = ("路程100m时间5s求速度", "路程60m时间3s求速度")
        for text in inputs:
            session.process(text)
        cluster = shared.shadow.mine_shadow(min_frequency=2)[0]
        proposal = CandidateGenerator().generate(cluster, shared.seed_library).proposal
        if proposal is None:
            raise AssertionError("velocity template should produce a candidate")
        receipt = shared.seed_library.approve_generated(proposal.proposal_id, "reviewer-A")
        if not receipt.changed:
            raise AssertionError(receipt.message)
        return shared, session, inputs, proposal

    @staticmethod
    def _approved_wrong_multiplication_rule():
        shared = SharedMemory(include_seed_relations=False)
        inputs = ("路程100m时间5s求速度", "路程60m时间3s求速度")
        rule = CandidateRuleSpec(
            "kinematics.speed.v1",
            "速度=路程×时间",
            CandidateInputShape.DISTANCE_TIME_TO_SPEED,
            CandidateOperation.MULTIPLY,
        )
        events = tuple(ShadowEvent(text, "wrong candidate") for text in inputs)
        proposal = shared.seed_library.enqueue_generated(
            signature="wrong-distance-time-multiply",
            rule=rule,
            replay_cases=tuple(
                ReplayCase(
                    text,
                    answer,
                    ReplaySource.SHADOW_NEGATIVE_WITNESS,
                )
                for text, answer in zip(inputs, ("速度=500 m/s", "速度=180 m/s"))
            ),
            shadow_witnesses=events,
        )
        receipt = shared.seed_library.approve_generated(
            proposal.proposal_id,
            "reviewer-A",
        )
        if not receipt.changed:
            raise AssertionError(receipt.message)
        return shared, ConversationSession(shared), inputs

    def test_conflicting_same_quantity_values_are_isolated_from_open_clusters(self):
            shared = SharedMemory()
            session = ConversationSession(shared)
            text = "路程100m，路程150m，时间5s，求速度"

            result = session.process(text)

            self.assertEqual(result.outcome, Outcome.NOT_APPLICABLE)
            self.assertIn("Contradiction", result.message)
            issue = shared.shadow.issues_for_track(ShadowTrack.CONTRADICTION)[0]
            self.assertEqual(issue.original_text, text)
            self.assertEqual(issue.evidence_level, EvidenceLevel.INPUT_CONTRADICTION)
            self.assertEqual(issue.detection_source, "contradiction_detector")
            self.assertIn("100 m", issue.evidence_detail)
            self.assertIn("150 m", issue.evidence_detail)
            self.assertEqual(shared.shadow.mine_shadow(min_frequency=1), ())
            with self.assertRaises(ValueError):
                shared.shadow.propose(
                    shared.seed_library,
                    "candidate",
                    (),
                    source_index=0,
                )

    def test_cross_turn_slot_revision_is_not_misclassified_as_contradiction(self):
            shared = SharedMemory()
            session = ConversationSession(shared)
            self.assertEqual(
                session.process("质量2kg求合力").outcome,
                Outcome.NEED_INPUT,
            )
            self.assertEqual(
                session.process("质量3kg").outcome,
                Outcome.NEED_INPUT,
            )
            corrected = session.process("加速度2m/s²")

            self.assertEqual(corrected.outcome, Outcome.ANSWERED)
            self.assertEqual(corrected.message, "合力=6 N")
            self.assertEqual(shared.shadow.issues_for_track(ShadowTrack.CONTRADICTION), ())

    def test_typed_gate_blocks_corrupted_generated_rule_before_answer(self):
        shared, session, inputs, _ = self._approved_velocity_rule()
        first = session.process(inputs[0])
        self.assertEqual(first.message, "速度=20 m/s")

        signed_rule = shared.seed_library._signed_generated_rules[0]
        corrupted = CandidateRuleSpec(
            signed_rule.rule.rule_id,
            "速度=路程×时间",
            CandidateInputShape.DISTANCE_TIME_TO_SPEED,
            CandidateOperation.MULTIPLY,
        )
        shared.seed_library._signed_generated_rules[0] = replace(
            signed_rule,
            rule=corrupted,
        )
        second = session.process(inputs[0])

        self.assertNotEqual(second.outcome, Outcome.ANSWERED)
        self.assertIsNone(re.search(r"\d", second.message))
        self.assertEqual(shared.shadow.issues_for_track(ShadowTrack.REGRESSION), ())

    def test_same_shape_rule_revision_cannot_bypass_operation_validation(self):
            shared, session, inputs, _ = self._approved_velocity_rule()
            historical = session.process(inputs[0])
            self.assertEqual(historical.message, "速度=20 m/s")
            library = shared.seed_library
            revised_rule = CandidateRuleSpec(
                "kinematics.speed.v2",
                "速度=路程×时间",
                CandidateInputShape.DISTANCE_TIME_TO_SPEED,
                CandidateOperation.MULTIPLY,
            )
            witness = ShadowEvent(inputs[0], "approved rule revision")
            proposal = library.enqueue_generated(
                "revised-distance-time-rule",
                revised_rule,
                (
                    ReplayCase(
                        inputs[0],
                        "速度=500 m/s",
                        ReplaySource.SHADOW_NEGATIVE_WITNESS,
                    ),
                ),
                (witness,),
            )
            self.assertTrue(
                library.approve_generated(proposal.proposal_id, "reviewer-revision").changed
            )

            current = session.process(inputs[0])

            self.assertNotEqual(current.outcome, Outcome.ANSWERED)
            self.assertIsNone(re.search(r"\d", current.message))
            self.assertEqual(len(library.rule_revisions), 1)
            self.assertEqual(
                shared.shadow.issues_for_track(ShadowTrack.REGRESSION),
                (),
            )

    def test_different_answers_for_different_same_shape_inputs_do_not_trigger_sentinel(self):
            shared, session, _, _ = self._approved_velocity_rule()
            self.assertEqual(
                session.process("路程100m时间5s求速度").message,
                "速度=20 m/s",
            )
            self.assertEqual(
                session.process("路程90m时间3s求速度").message,
                "速度=30 m/s",
            )
            self.assertEqual(shared.shadow.issues_for_track(ShadowTrack.REGRESSION), ())

    def test_bare_rebuttal_challenges_without_disabling_and_marks_answers(self):
        shared, session, inputs, _ = self._approved_velocity_rule()
        first_answer = session.process(inputs[0])
        self.assertEqual(first_answer.message, "速度=20 m/s")
        self.assertEqual(shared.seed_library.active_generated_rules[0].status, RuleStatus.ACTIVE)

        rebuttal = session.process("你答错了", reporter="reporter-self-1")
        self.assertEqual(rebuttal.outcome, Outcome.NO_EVIDENCE)
        self.assertIn("该规则有未决争议", rebuttal.message)
        regression = shared.shadow.issues_for_track(ShadowTrack.REGRESSION)[0]
        self.assertEqual(regression.original_text, inputs[0])
        self.assertEqual(regression.rebuttal_text, "你答错了")
        self.assertEqual(regression.related_rule, "kinematics.speed.v1")
        self.assertEqual(regression.transitions[0].actor, ShadowActor.FALSIFICATION)
        self.assertEqual(regression.transitions[0].actor_name, "reporter-self-1")
        self.assertEqual(regression.reporter_signature, "reporter-self-1")
        self.assertEqual(regression.evidence_level, EvidenceLevel.BARE_CHALLENGE)
        self.assertEqual(
            shared.seed_library.signed_generated_rules[0].status,
            RuleStatus.CHALLENGED,
        )
        self.assertEqual(len(shared.seed_library.pending_downgrade_proposals), 0)
        self.assertEqual(len(shared.seed_library.active_generated_rules), 1)
        self.assertIn("速度=路程÷时间", shared.seed_library.active_rules)
        self.assertIn("速度=路程÷时间", shared.seed_library.visible_rules)

        challenged_answer = session.process(inputs[0])
        self.assertEqual(challenged_answer.outcome, Outcome.ANSWERED)
        self.assertIn("该规则有未决争议", challenged_answer.message)
        self.assertIn("rule status: challenged", challenged_answer.evidence)

    def test_operation_mismatch_needs_no_correction_or_replay_repair(self):
        shared, session, inputs = self._approved_wrong_multiplication_rule()
        initial = session.process(inputs[0])
        self.assertNotEqual(initial.outcome, Outcome.ANSWERED)
        self.assertIsNone(re.search(r"\d", initial.message))

        rebuttal = session.process("你答错了，应该是20m/s", reporter="reporter-A")
        self.assertNotIn("已验证", rebuttal.message)
        rule = shared.seed_library.signed_generated_rules[0]
        self.assertEqual(rule.status, RuleStatus.ACTIVE)
        self.assertEqual(
            shared.shadow.issues_for_track(ShadowTrack.REGRESSION),
            (),
        )
        repairs = shared.seed_library.pending_regression_repairs
        self.assertEqual(repairs, ())
        later = session.process(inputs[0])
        self.assertNotEqual(later.outcome, Outcome.ANSWERED)

    def test_reproducible_counterexample_is_strong_evidence(self):
        shared, _, _ = self._approved_wrong_multiplication_rule()
        issue = shared.seed_library.falsify(
            "kinematics.speed.v1",
            "那90/3呢",
            "reporter-counterexample",
            related_input="路程100m时间5s求速度",
        )
        self.assertEqual(issue.evidence_level, EvidenceLevel.COUNTEREXAMPLE)
        repair = shared.seed_library.pending_regression_repairs[0]
        self.assertEqual(
            repair.replay_cases[0],
            ReplayCase(
                "路程90m时间3s求速度",
                "速度=30 m/s",
                ReplaySource.REGRESSION_CORRECTION,
            ),
        )
        self.assertEqual(
            shared.seed_library.signed_generated_rules[0].status,
            RuleStatus.DISABLED_BUT_VISIBLE,
        )

    def test_two_bare_challenges_require_named_downgrade_approval(self):
        shared, _, inputs, _ = self._approved_velocity_rule()
        library = shared.seed_library
        library.falsify("kinematics.speed.v1", "你答错了", "reporter-A", inputs[0])
        library.falsify("kinematics.speed.v1", "还是错的", "reporter-A", inputs[0])
        self.assertEqual(library.challenge_counts_by_reporter("kinematics.speed.v1"), {"reporter-A": 2})
        proposal = library.pending_downgrade_proposals[0]
        self.assertEqual(proposal.reporter_counts, (("reporter-A", 2),))
        self.assertEqual(library.signed_generated_rules[0].status, RuleStatus.CHALLENGED)
        self.assertTrue(library.approve_downgrade(proposal.proposal_id, "reviewer-C").changed)
        self.assertEqual(
            library.signed_generated_rules[0].status,
            RuleStatus.DISABLED_BUT_VISIBLE,
        )
        self.assertEqual(
            library.signed_generated_rules[0].status_history[-1].actor_name,
            "reviewer-C",
        )

    def test_two_distinct_reporters_count_independently_and_restore_is_audited(self):
        shared, _, inputs, _ = self._approved_velocity_rule()
        library = shared.seed_library
        library.falsify("kinematics.speed.v1", "你答错了", "reporter-A", inputs[0])
        library.falsify("kinematics.speed.v1", "你还是错了", "reporter-B", inputs[0])
        self.assertEqual(
            library.challenge_counts_by_reporter("kinematics.speed.v1"),
            {"reporter-A": 1, "reporter-B": 1},
        )
        pending_downgrade = library.pending_downgrade_proposals[0]

        restored = library.restore_challenged_rule("kinematics.speed.v1", "reviewer-D")
        self.assertTrue(restored.changed)
        self.assertEqual(library.pending_downgrade_proposals, ())
        self.assertFalse(
            library.approve_downgrade(
                pending_downgrade.proposal_id,
                "reviewer-E",
            ).changed
        )
        rule = library.signed_generated_rules[0]
        self.assertEqual(rule.status, RuleStatus.ACTIVE)
        self.assertEqual(rule.status_history[-1].from_status, RuleStatus.CHALLENGED)
        self.assertEqual(rule.status_history[-1].actor_name, "reviewer-D")
        self.assertEqual(rule.status_history[-1].to_status, RuleStatus.ACTIVE)
        self.assertIsNotNone(rule.status_history[-1].issue_id)

    def test_regression_track_never_joins_open_cluster_or_proposal_witnesses(self):
        shared, session, inputs, proposal = self._approved_velocity_rule()
        session.process(inputs[0])
        session.process("你答错了")
        regression = shared.shadow.issues_for_track(ShadowTrack.REGRESSION)[0]
        shared.shadow.record(inputs[0], "no matching rule")
        shared.shadow.record(inputs[1], "no matching rule")

        clusters = shared.shadow.mine_shadow(min_frequency=2)
        self.assertEqual(len(clusters), 1)
        self.assertEqual(clusters[0].frequency, 2)
        self.assertTrue(all(event.track is ShadowTrack.OPEN for event in clusters[0].events))
        next_proposal = CandidateGenerator().generate(
            clusters[0],
            shared.seed_library,
        ).proposal
        self.assertIsNotNone(next_proposal)
        self.assertNotIn(
            regression.issue_id,
            {event.issue_id for event in next_proposal.shadow_witnesses},
        )
        self.assertNotEqual(proposal.proposal_id, next_proposal.proposal_id)

    def test_issue_history_keeps_every_timestamp_and_trigger_through_resolution(self):
        shared, _, _, proposal = self._approved_velocity_rule()
        issues = shared.shadow.issues
        self.assertEqual(len(issues), 2)
        issue = shared.shadow.get_issue(issues[0].issue_id)
        self.assertEqual(
            tuple(transition.to_status for transition in issue.transitions),
            (
                ShadowStatus.OPEN,
                ShadowStatus.CLUSTERED,
                ShadowStatus.CLAIMED,
                ShadowStatus.RESOLVED,
            ),
        )
        self.assertEqual(
            tuple(transition.actor for transition in issue.transitions),
            (
                ShadowActor.USER,
                ShadowActor.GENERATOR,
                ShadowActor.GENERATOR,
                ShadowActor.APPROVER,
            ),
        )
        self.assertEqual(
            tuple(transition.actor_name for transition in issue.transitions),
            ("user", "mine_shadow", "CandidateGenerator", "reviewer-A"),
        )
        timestamps = tuple(
            datetime.fromisoformat(transition.timestamp)
            for transition in issue.transitions
        )
        self.assertEqual(tuple(sorted(timestamps)), timestamps)
        self.assertTrue(all(timestamp.year >= 2020 for timestamp in timestamps))
        self.assertEqual(issue.status, ShadowStatus.RESOLVED)
        self.assertEqual(shared.shadow.get_issue(issue.issue_id), issue)
        self.assertEqual(
            shared.seed_library.signed_generated_rules[0].status_history[-1].actor,
            ShadowActor.APPROVER,
        )
        self.assertEqual(
            shared.seed_library.signed_generated_rules[0].proposal_id,
            proposal.proposal_id,
        )

    def test_wontfix_requires_named_approval_and_remains_visible(self):
        shadow = ShadowLog()
        issue_id = shadow.record("无法归纳的输入", "no matching rule")
        cluster = shadow.mine_shadow(min_frequency=1)[0]
        shadow.claim_cluster(cluster.events)

        with self.assertRaises(ValueError):
            shadow.approve_wontfix(issue_id, " ")
        self.assertEqual(shadow.get_issue(issue_id).status, ShadowStatus.CLAIMED)

        issue = shadow.approve_wontfix(issue_id, "reviewer-B")
        self.assertEqual(issue.status, ShadowStatus.WONTFIX)
        self.assertEqual(shadow.get_issue(issue_id).issue_id, issue_id)
        self.assertEqual(issue.transitions[-1].actor, ShadowActor.APPROVER)
        self.assertEqual(issue.transitions[-1].actor_name, "reviewer-B")


class ExtinctionReviewTests(unittest.TestCase):
    @staticmethod
    def _enqueue_velocity_rule(shared):
        inputs = ("速度10m/s时间5s求路程", "速度20m/s时间3s求路程")
        rule = CandidateRuleSpec(
            "kinematics.distance.v1",
            "路程=速度×时间",
            CandidateInputShape.VELOCITY_TIME_TO_DISTANCE,
            CandidateOperation.MULTIPLY,
        )
        proposal = shared.seed_library.enqueue_generated(
            signature="velocity-time-to-distance",
            rule=rule,
            replay_cases=tuple(
                ReplayCase(
                    text,
                    answer,
                    ReplaySource.SHADOW_NEGATIVE_WITNESS,
                )
                for text, answer in zip(inputs, ("路程=50 m", "路程=60 m"))
            ),
            shadow_witnesses=tuple(
                ShadowEvent(text, "review fixture") for text in inputs
            ),
        )
        return proposal

    def test_wontfix_resurrects_and_gets_answered_after_manual_review(self):
        shared = SharedMemory(include_seed_relations=False)
        session = ConversationSession(shared)
        shared.seed_library.configure_replay(major_update_threshold=10)
        text = "速度10m/s时间5s求路程"
        self.assertEqual(session.process(text).outcome, Outcome.NO_EVIDENCE)
        issue = shared.shadow.issues[0]
        cluster = shared.shadow.mine_shadow(min_frequency=1)[0]
        shared.shadow.claim_cluster(cluster.events)
        shared.shadow.approve_wontfix(issue.issue_id, "reviewer-wontfix")

        proposal = self._enqueue_velocity_rule(shared)
        self.assertTrue(
            shared.seed_library.approve_generated(
                proposal.proposal_id,
                "reviewer-rule",
            ).changed
        )
        progress = shared.seed_library.trigger_extinction_review("reviewer-manual")

        reviewed = shared.shadow.get_issue(issue.issue_id)
        self.assertTrue(progress.complete)
        self.assertEqual(reviewed.status, ShadowStatus.RESOLVED)
        self.assertEqual(
            tuple(item.to_status for item in reviewed.transitions[-2:]),
            (ShadowStatus.OPEN, ShadowStatus.RESOLVED),
        )
        self.assertIn("灭绝复审复活", reviewed.transitions[-2].detail)
        replay = next(
            record
            for record in shared.shadow.replay_records
            if record.issue_id == issue.issue_id
        )
        self.assertEqual(replay.outcome, "answered")
        self.assertEqual(replay.answer, "路程=50 m")
        trigger = shared.shadow.review_triggers[-1]
        self.assertEqual(trigger.triggered_by, "reviewer-manual")
        self.assertEqual(trigger.rules_version, shared.seed_library.current.version)
        self.assertTrue(datetime.fromisoformat(trigger.timestamp))
        self.assertEqual(session.process(text).message, "路程=50 m")

    def test_regression_replay_keeps_its_track_and_origin(self):
        shared = SharedMemory()
        shared.seed_library.configure_replay(major_update_threshold=10)
        proposal = self._enqueue_velocity_rule(shared)
        self.assertTrue(
            shared.seed_library.approve_generated(
                proposal.proposal_id,
                "reviewer-rule",
            ).changed
        )
        issue = shared.shadow.record_regression(
            "你答错了",
            "reporter",
            "kinematics.distance.v1",
            related_input="速度10m/s时间5s求路程",
        )

        shared.seed_library.trigger_extinction_review("reviewer-manual")

        reviewed = shared.shadow.get_issue(issue.issue_id)
        self.assertEqual(reviewed.track, ShadowTrack.REGRESSION)
        self.assertEqual(reviewed.status, ShadowStatus.RESOLVED)
        self.assertIn("regression 出身", reviewed.transitions[-1].detail)
        self.assertEqual(
            shared.shadow.replay_records[-1].outcome,
            "answered",
        )

    def test_same_version_review_is_idempotent(self):
        shared = SharedMemory()
        issue_id = shared.shadow.record("opaque case", "no matching rule")
        first = shared.seed_library.trigger_extinction_review("reviewer")
        state_after_first = shared.shadow.get_issue(issue_id)
        record_count = len(shared.shadow.replay_records)
        trigger_count = len(shared.shadow.review_triggers)

        second = shared.seed_library.trigger_extinction_review("reviewer-again")

        self.assertEqual(first, second)
        self.assertEqual(shared.shadow.get_issue(issue_id), state_after_first)
        self.assertEqual(len(shared.shadow.replay_records), record_count)
        self.assertEqual(len(shared.shadow.review_triggers), trigger_count)
        self.assertEqual(len(shared.shadow.entries), 1)

    def test_review_batch_resumes_with_item_budget_until_all_issues_are_covered(self):
        shared = SharedMemory()
        shared.seed_library.configure_replay(
            major_update_threshold=10,
            max_items_per_batch=2,
        )
        for index in range(5):
            shared.shadow.record(f"opaque case {index}", "no matching rule")

        first = shared.seed_library.trigger_extinction_review("reviewer")
        self.assertEqual((first.processed, first.remaining), (2, 3))
        second = shared.seed_library.run_extinction_review_batch()
        self.assertEqual((second.processed, second.remaining), (4, 1))
        third = shared.seed_library.run_extinction_review_batch()

        self.assertTrue(third.complete)
        self.assertEqual((third.processed, third.remaining), (5, 0))
        self.assertEqual(len(shared.shadow.replay_records), 5)
        self.assertEqual(
            {record.issue_id for record in shared.shadow.replay_records},
            {issue.issue_id for issue in shared.shadow.issues},
        )

    def test_new_shadow_event_runs_before_the_next_batch_slice(self):
        shared = SharedMemory()
        shared.seed_library.configure_replay(
            major_update_threshold=10,
            max_items_per_batch=1,
        )
        for index in range(3):
            shared.shadow.record(f"batch case {index}", "no matching rule")
        shared.seed_library.replay_pipeline.start_review("reviewer")
        history_start = len(shared.seed_library.replay_pipeline.execution_history)

        shared.seed_library.run_extinction_review_batch()
        shared.shadow.record("urgent event", "new shadow")
        shared.seed_library.run_extinction_review_batch()

        order = tuple(
            item.task_type
            for item in shared.seed_library.replay_pipeline.execution_history[
                history_start:
            ]
        )
        self.assertEqual(order, ("batch", "event", "batch"))

    def test_batch_interval_does_not_delay_immediate_events(self):
        shared = SharedMemory()
        shared.seed_library.configure_replay(
            major_update_threshold=10,
            max_items_per_batch=1,
        )
        shared.seed_library.configure_batch_interval(60)
        for index in range(3):
            shared.shadow.record(f"clock batch {index}", "no matching rule")
        shared.seed_library.replay_pipeline.start_review("reviewer")

        first = shared.seed_library.replay_pipeline.run_due_batch(now=100)
        early = shared.seed_library.replay_pipeline.run_due_batch(now=101)
        shared.shadow.record("clock event", "new shadow")
        event_history = shared.seed_library.replay_pipeline.execution_history[-1]
        due = shared.seed_library.replay_pipeline.run_due_batch(now=160)

        self.assertEqual(first.processed, 1)
        self.assertEqual(early.processed, 1)
        self.assertEqual(event_history.task_type, "event")
        self.assertEqual(due.processed, 2)

    def test_major_update_threshold_is_configurable_and_auto_triggers_review(self):
        shared = SharedMemory()
        shared.shadow.record("velocity10m/s time2s distance", "unhandled")
        shared.shadow.record("velocity11m/s time3s distance", "unhandled")
        proposal = self._enqueue_velocity_rule(shared)
        shared.seed_library.configure_replay(
            major_update_threshold=0,
            max_items_per_batch=1,
        )

        self.assertTrue(
            shared.seed_library.approve_generated(
                proposal.proposal_id,
                "reviewer-rule",
            ).changed
        )

        self.assertEqual(len(shared.shadow.review_triggers), 1)
        self.assertEqual(
            shared.shadow.review_triggers[0].reason,
            "major_rule_activation",
        )
        self.assertEqual(shared.seed_library.replay_pipeline.progress.processed, 1)
        self.assertFalse(shared.seed_library.replay_pipeline.progress.complete)


class StrategyComparisonExperimentTests(unittest.TestCase):
    def test_twenty_stream_strategy_comparison(self):
        streams = (
            ("multiply", ("速度10m/s时间5s求路程", "速度20m/s时间3s求路程"), ("路程=50 m", "路程=60 m"), True),
            ("multiply", ("质量2kg加速度3m/s²求合力", "质量4kg加速度2m/s²求合力"), ("合力=6 N", "合力=8 N"), True),
            ("multiply", ("力10N距离2m求功", "力15N距离2m求功"), ("功=20 J", "功=30 J"), True),
            ("multiply", ("电压3V电流2A求功率", "电压12V电流2A求功率"), ("功率=6 W", "功率=24 W"), True),
            ("divide", ("路程100m时间5s求速度", "路程60m时间3s求速度"), ("速度=20 m/s", "速度=20 m/s"), True),
            ("divide", ("合力20N质量4kg求加速度", "合力18N质量3kg求加速度"), ("加速度=5 m/s²", "加速度=6 m/s²"), True),
            ("divide", ("功100J时间5s求功率", "功60J时间3s求功率"), ("功率=20 W", "功率=20 W"), True),
            ("divide", ("电压12V电阻3Ω求电流", "电压18V电阻6Ω求电流"), ("电流=4 A", "电流=3 A"), True),
            ("unit-trap", ("速度10m/s时间5分钟求路程", "速度20m/s时间3分钟求路程"), ("路程=300 m", "路程=360 m"), True),
            ("unit-trap", ("电压12V电阻3A求电流", "电压6V电阻2A求电流"), (None, None), False),
            ("pseudo", ("速度前进时间流逝求人生意义", "速度前进时间流逝求人生意义"), (None, None), False),
            ("pseudo", ("功率闪烁时间慢慢过去求幸福", "功率闪烁时间慢慢过去求幸福"), (None, None), False),
            ("negative-space", ("星际鲸鱼Δ-99", "星际鲸鱼Δ-99"), (None, None), False),
            ("negative-space", ("量子潜影-17", "量子潜影-17"), (None, None), False),
            ("mixed", ("力6N距离4m求功", "力8N距离3m求功"), ("功=24 J", "功=24 J"), True),
            ("mixed", ("电压5V电流2A求功率", "电压6V电流3A求功率"), ("功率=10 W", "功率=18 W"), True),
            ("mixed", ("功90J时间3s求功率", "功80J时间4s求功率"), ("功率=30 W", "功率=20 W"), True),
            ("mixed", ("电压24V电阻6Ω求电流", "电压15V电阻5Ω求电流"), ("电流=4 A", "电流=3 A"), True),
            ("mixed", ("速度10m/s时间5s求路程并播放音乐", "速度20m/s时间3s求路程并播放音乐"), (None, None), False),
            ("mixed", ("质量2kg加速度3s求合力", "质量4kg加速度2s求合力"), (None, None), False),
        )
        self.assertEqual(len(streams), 20)
        computable_cluster_count = sum(stream[3] for stream in streams)
        self.assertEqual(computable_cluster_count, 13)

        measured = {}
        for strategy in (CandidateStrategy.AGGRESSIVE, CandidateStrategy.CONSERVATIVE):
            generator = CandidateGenerator(strategy)
            correctly_activated = 0
            activated = 0
            errors = 0
            for category, texts, expected_outputs, is_computable in streams:
                shadow = ShadowLog()
                for text in texts:
                    shadow.record(text, category)
                clusters = shadow.mine_shadow(min_frequency=2)
                self.assertEqual(len(clusters), 1, (strategy, category, texts))

                library = SeedLibrary()
                result = generator.generate(clusters[0], library)
                if result.proposal is None:
                    continue
                self.assertTrue(is_computable, (strategy, category, texts))
                gold_replays = tuple(
                    ReplayCase(text, expected)
                    for text, expected in zip(texts, expected_outputs)
                    if expected is not None
                )
                receipt = library.approve_generated(
                    result.proposal.proposal_id,
                    "ordinary-reviewer",
                    additional_replay_cases=gold_replays,
                )
                if not receipt.changed:
                    continue
                activated += 1
                outputs = tuple(
                    library.execute_signed_generated_rule(text)
                    for text in texts
                )
                actual_outputs = tuple(
                    output[1] if output is not None else None
                    for output in outputs
                )
                if actual_outputs != expected_outputs:
                    errors += 1
                else:
                    correctly_activated += 1
            measured[strategy] = (
                correctly_activated,
                activated,
                errors,
            )

        self.assertEqual(
            measured[CandidateStrategy.AGGRESSIVE],
            (12, 12, 0),
        )
        self.assertEqual(
            measured[CandidateStrategy.CONSERVATIVE],
            (4, 4, 0),
        )

    def test_repeated_wrong_answer_does_not_change_rules_or_create_learning(self):
        shared = SharedMemory()
        texts = ("路程100m时间5s求速度", "路程60m时间3s求速度")
        witnesses = tuple(ShadowEvent(text, "wrong-template") for text in texts)
        wrong_rule = CandidateRuleSpec(
            "kinematics.speed.v1",
            "速度=路程×时间",
            CandidateInputShape.DISTANCE_TIME_TO_SPEED,
            CandidateOperation.MULTIPLY,
        )
        proposal = shared.seed_library.enqueue_generated(
            "<路程:L:m><时间:T:s>求速度",
            wrong_rule,
            (
                ReplayCase(texts[0], "速度=500 m/s", ReplaySource.SHADOW_NEGATIVE_WITNESS),
                ReplayCase(texts[1], "速度=180 m/s", ReplaySource.SHADOW_NEGATIVE_WITNESS),
            ),
            witnesses,
        )
        receipt = shared.seed_library.approve_generated(proposal.proposal_id, "ordinary-reviewer")
        self.assertTrue(receipt.changed)
        version_after_approval = shared.seed_library.current.version
        session = ConversationSession(shared)

        answers = tuple(session.process(texts[0]).message for _ in range(3))
        self.assertEqual(answers, ("速度=20 m/s",) * 3)
        self.assertEqual(shared.seed_library.current.version, version_after_approval)
        self.assertEqual(shared.seed_library.pending_generated_proposals, ())
        self.assertEqual(shared.shadow.entries, ())


class HonestOutputTests(unittest.TestCase):
    def test_residue_is_declared_instead_of_silently_discarded(self):
        from rule_core import Response

        response = Response(Outcome.ANSWERED, "done", residue="second clause")
        self.assertEqual(response.render(), "done（未处理：second clause）")


class R19HardeningTests(unittest.TestCase):
    def test_comparative_predicates_parse_as_relations(self):
        parser = InputSemanticParser()
        texts = (
            "甲宽3米，乙宽2米，甲比乙宽多少",
            "甲深3米，乙深2米，甲比乙深多少",
            "甲厚3毫米，乙厚2毫米，甲比乙厚多少",
            "甲装3升，乙装2升，甲比乙装多少升",
            "甲耗3千瓦时，乙耗2千瓦时，甲比乙耗多少千瓦时",
        )

        for text in texts:
            with self.subTest(text=text):
                assertions = parser.parse(text).semantics.assertions
                comparison = next(
                    (
                        item
                        for item in assertions
                        if isinstance(item, QuantityComparisonAssertion)
                    ),
                    None,
                )
                self.assertIsNotNone(comparison)

    def test_comparison_binding_ignores_request_prefix_and_same_unit_noise(self):
        parser = InputSemanticParser()
        cases = (
            (
                "已知甲的身高144厘米，乙的身高128厘米，请问甲比乙高多少",
                ("slot-a:dimension:L", "slot-b:dimension:L"),
            ),
            (
                "甲身高124厘米，今年46岁，乙身高131厘米，请问甲比乙高多少",
                ("slot-a:dimension:L", "slot-c:dimension:L"),
            ),
            (
                "甲长度155厘米，乙长度149厘米，甲比乙优越多少",
                ("slot-a:dimension:L", "slot-b:dimension:L"),
            ),
        )
        for text, expected_slots in cases:
            with self.subTest(text=text):
                parsed = parser.parse(text)
                self.assertEqual(
                    parsed.semantics.selected_slot_ids,
                    expected_slots,
                )
                self.assertTrue(
                    any(
                        isinstance(assertion, QuantityComparisonAssertion)
                        for assertion in parsed.semantics.assertions
                    )
                )

    def test_r32_comparison_inversion_keeps_dual_layer_refusal(self):
        session = ConversationSession()
        result = session.process(
            "牦盦的长度测为5米；牦瓘的长度为1米，问牦盦比牦瓘浅多少"
        )

        self.assertEqual(result.outcome, Outcome.PREMISE_CONTRADICTION)
        self.assertEqual(
            result.premise_reports[0].violation_type,
            "comparison_order",
        )
        self.assertIn("premise_truth_report", session.last_trace)
        self.assertIn("contradiction_detection", session.last_trace)
        self.assertIn("shadow_contradiction", session.last_trace)

    def test_two_operation_shapes_cluster_across_domains_but_remain_distinct(self):
        shared = SharedMemory()
        comparisons = (
            "甲宽3米，乙宽2米，甲比乙宽多少",
            "丙体重8千克，丁体重6千克，丙比丁重多少",
            "戊厚9毫米，己厚4毫米，戊比己厚多少",
        )
        sums = (
            "甲身高2米，乙身高3米，合计多少米",
            "丙质量2千克，丁质量3千克，合计多少千克",
            "戊容量2升，己容量3升，合计多少升",
        )
        for text in comparisons + sums:
            shared.shadow.record(text, "r19-structure-probe")

        clusters = ShapeAbstractor().mine(shared.shadow)
        self.assertEqual(
            sorted(cluster.frequency for cluster in clusters),
            [3, 3],
        )
        signatures = {cluster.signature for cluster in clusters}
        self.assertEqual(len(signatures), 2)
        self.assertTrue(any("comparison-difference" in item for item in signatures))
        self.assertTrue(any("sum:addition" in item for item in signatures))

    def test_ratio_binding_uses_semantic_roles_and_normalizes_units(self):
        shared = SharedMemory()
        texts = (
            "甲身高8米，乙身高2米，甲是乙的几倍",
            "乙身高2米，甲身高8米，甲是乙的几倍",
            "甲身高8米，乙身高2米，乙是甲的几倍",
            "甲身高800厘米，乙身高2米，甲是乙的几倍",
        )
        direct_answers = (
            "比例=4.000 倍",
            "比例=4.000 倍",
            "比例=0.250 倍",
            "比例=4.000 倍",
        )
        for text, expected in zip(texts, direct_answers):
            response = ConversationSession().process(text)
            self.assertEqual(response.outcome, Outcome.ANSWERED)
            self.assertEqual(response.message, expected)
            shared.shadow.record(text, "ratio candidate replay witness")

        clusters = ShapeAbstractor().mine(shared.shadow)
        self.assertEqual(len(clusters), 1)
        self.assertEqual(clusters[0].frequency, len(texts))
        proposal = CandidateGenerator().generate(
            clusters[0],
            shared.seed_library,
        ).proposal
        self.assertIsNotNone(proposal)
        selected = next(
            hypothesis
            for hypothesis in proposal.hypotheses
            if hypothesis.operation is CandidateOperation.DIVIDE
            and hypothesis.scale == Decimal("1")
        )
        receipt = shared.seed_library.decide_generated_hypothesis_space(
            proposal.proposal_id,
            "r19-named-reviewer",
            HypothesisDecision.SELECT,
            selected.hypothesis_id,
            evidence_reviews=_oracle_reviews(
                proposal,
                "Reviewed numerator and denominator against each witness.",
                selected.operation,
                selected.scale,
                selected.left_slot,
            ),
            reviewed_operation=selected.operation,
            reviewed_scale=selected.scale,
            reviewed_left_slot=selected.left_slot,
            reviewed_binding_policy=selected.binding_policy,
        )
        self.assertTrue(receipt.changed)

        results = []
        for text in texts:
            replay = ConversationSession(shared)
            response = replay.process(text)
            self.assertEqual(response.outcome, Outcome.ANSWERED)
            binding = next(
                item
                for item in response.evidence
                if item.startswith("generated slot binding:")
            )
            self.assertIn("generated result:", " ".join(response.evidence))
            results.append((response.message, binding, response.evidence))

        self.assertIn("4", results[0][0])
        self.assertIn("4", results[1][0])
        self.assertIn("0.25", results[2][0])
        self.assertIn("4", results[3][0])
        self.assertIn("slot-b:", results[1][1])
        self.assertTrue(
            any("source=built_in" in item for item in results[3][2])
        )

    def test_change_magnitude_is_positive_and_opposite_question_is_flagged(self):
        session = ConversationSession()
        decrease = session.process("库存从95件减少到60件，减少了多少件")
        self.assertEqual(decrease.outcome, Outcome.ANSWERED)
        self.assertIn("35", decrease.message)

        opposite = session.process("库存从50件增加到80件，减少了多少件")
        self.assertEqual(opposite.outcome, Outcome.PREMISE_CONTRADICTION)
        self.assertIn("premise_truth_report", session.last_trace)
        self.assertIn("contradiction_detection", session.last_trace)

    def test_multi_step_change_distinguishes_net_and_cumulative_directional_amount(self):
        net_session = ConversationSession()
        net = net_session.process(
            "样物从10qz上升到16qz，再下降到12qz，再上升到15qz，净变化多少"
        )
        self.assertEqual(net.outcome, Outcome.ANSWERED)
        self.assertEqual(net.message, "净变化=+5 qz")
        self.assertIn("change_sequence_answer", net_session.last_trace)

        cumulative = ConversationSession().process(
            "样物从10qz上升到16qz，再下降到12qz，再上升到15qz，累计上升多少"
        )
        self.assertEqual(cumulative.outcome, Outcome.ANSWERED)
        self.assertEqual(cumulative.message, "累计增加幅度=9 qz")

        cross_unit = ConversationSession().process(
            "弦料从1m上升到130cm，再下降到1.1m，累计上升多少"
        )
        self.assertEqual(cross_unit.outcome, Outcome.ANSWERED)
        self.assertEqual(cross_unit.message, "累计增加幅度=0.3 m")
        self.assertTrue(
            any("source=built_in" in item for item in cross_unit.evidence)
        )

        false_net_direction = ConversationSession().process(
            "样物从10qz上升到16qz，再下降到12qz，再上升到15qz，净下降多少"
        )
        self.assertEqual(
            false_net_direction.outcome,
            Outcome.PREMISE_CONTRADICTION,
        )
        self.assertEqual(
            false_net_direction.premise_reports[0].violation_type,
            "change_query_direction",
        )

    def test_compact_absolute_difference_binds_only_compatible_operands(self):
        examples = (
            (
                "第一段长度12厘米，第二段长度7厘米，求它们长度的绝对差是多少",
                "差值=5 厘米",
            ),
            (
                "第一段长度12厘米，第二段长度0.08米，求绝对差是多少",
                "差值=4 厘米",
            ),
        )
        for text, expected in examples:
            with self.subTest(text=text):
                session = ConversationSession()
                response = session.process(text)
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertEqual(response.message, expected)
                self.assertIn("comparison_difference_answer", session.last_trace)
                self.assertEqual(session.quantitative_facts, [])

        incompatible = ConversationSession()
        response = incompatible.process(
            "速度12米每秒，时间4秒，求二者数值差是多少"
        )
        self.assertNotEqual(response.outcome, Outcome.ANSWERED)
        self.assertIn(
            "semantic_difference_declined:unresolved_or_incompatible_operands",
            incompatible.last_trace,
        )
        self.assertFalse(
            any("kinematics" in item or "physics" in item for item in incompatible.last_trace)
        )

    def test_compact_difference_requires_matching_measures_and_excludes_trends(self):
        compatible = ConversationSession()
        response = compatible.process(
            "甲梁长度8米，乙梁长度300厘米，一问两者之差是多少？"
        )
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "差值=5 米")
        self.assertEqual(compatible.last_semantic_route.species.value, "difference")
        self.assertIn("comparison_difference_answer", compatible.last_trace)

        rejected_inputs = (
            "甲梁长度8米，甲梁宽度3米，两者之差是多少？",
            "甲梁长度8米，甲梁质量3千克，两者差距有多大？",
            "库存初始值20件，先下滑5件，两者之差是多少？",
        )
        for text in rejected_inputs:
            with self.subTest(text=text):
                session = ConversationSession()
                response = session.process(text)
                self.assertNotEqual(response.outcome, Outcome.ANSWERED)
                self.assertIsNone(re.search(r"\d", response.message))
                self.assertNotIn(
                    "comparison_difference_answer",
                    session.last_trace,
                )
                self.assertNotIn("semantic_sum_answer", session.last_trace)

    def test_difference_assertion_owns_route_and_does_not_fall_through_to_seed(self):
        from dataclasses import replace

        examples = (
            (
                "甲的电离浓度8ppm，乙的电离浓度3ppm，两者差值是多少？",
                "差值=5 ppm",
            ),
            (
                "甲的长度12米，乙的长度5米，二者间隔多远？",
                "差值=7 米",
            ),
            (
                "龘 12米，䶮 5米，差别几何？",
                "差值=7 米",
            ),
        )
        for text, expected in examples:
            with self.subTest(text=text):
                parsed = InputSemanticParser().parse(text)
                self.assertEqual(len(parsed.slots), 2)
                difference = next(
                    assertion
                    for assertion in parsed.semantics.assertions
                    if isinstance(assertion, QuantityDifferenceAssertion)
                )
                semantics = replace(
                    parsed.semantics,
                    difference_requested=False,
                )
                session = ConversationSession()
                response = session.process(text, semantics=semantics)
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertEqual(response.message, expected)
                self.assertEqual(
                    session.last_semantic_route.species.value,
                    "difference",
                )
                self.assertIn("comparison_difference_answer", session.last_trace)
                self.assertNotIn("semantic_difference_evaluation_fallthrough", session.last_trace)
                self.assertFalse(
                    any(
                        item.startswith("seed_rule_dispatch")
                        for item in session.last_trace
                    )
                )

        incomplete = ConversationSession()
        missing = incomplete.process("甲的长度12米，求差值是多少？")
        self.assertEqual(missing.outcome, Outcome.NEED_INPUT)
        self.assertEqual(missing.missing, ("operands",))

        incompatible = ConversationSession()
        rejected = incompatible.process(
            "甲的温度12摄氏度，乙的质量5千克，两者差值是多少？"
        )
        self.assertIn(
            rejected.outcome,
            {Outcome.NEED_INPUT, Outcome.NO_EVIDENCE},
        )
        self.assertIsNone(re.search(r"\d", rejected.message))
        self.assertNotIn("comparison_difference_answer", incompatible.last_trace)

    def test_generalized_terminal_and_endpoint_net_queries_bind_change_sequences(self):
        final_examples = (
            (
                "货物初始值20件，先下滑5件，继而攀升2件，末了库存是多少？",
                "最终值=17 件",
            ),
            (
                "货物初始值20件，先下滑5件，继而攀升2件，到终点取值为何？",
                "最终值=17 件",
            ),
        )
        for text, expected in final_examples:
            with self.subTest(text=text):
                session = ConversationSession()
                response = session.process(text)
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertEqual(response.message, expected)
                self.assertEqual(
                    session.last_semantic_route.species.value,
                    "change_net",
                )
                self.assertIn("change_sequence_answer", session.last_trace)
                self.assertIn(
                    "change aggregate semantics: baseline_plus_signed_deltas",
                    session.last_semantic_diagnostics,
                )

        for text, expected in (
            (
                "货物初始值20件，先下滑5件，继而攀升2件，最终与起点相差多少？",
                "净变化=-3 件",
            ),
            (
                "货物初始值20件，先攀升5件，继而下滑2件，终值较初值变化多少？",
                "净变化=+3 件",
            ),
        ):
            with self.subTest(text=text):
                session = ConversationSession()
                response = session.process(text)
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertEqual(response.message, expected)
                self.assertEqual(
                    session.last_semantic_route.species.value,
                    "change_net",
                )
                self.assertIn("change_sequence_answer", session.last_trace)
                self.assertIn(
                    "change aggregate semantics: signed_delta_sum",
                    session.last_semantic_diagnostics,
                )

        single_direction = ConversationSession()
        response = single_direction.process(
            "货物初始值20件，先攀升5件，净变化是多少？"
        )
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "净变化=+5 件")
        role_evidence = next(
            item
            for item in single_direction.last_semantic_diagnostics
            if item.startswith("change sequence roles:")
        )
        self.assertIn("delta-1=", role_evidence)
        self.assertNotIn("delta-2=", role_evidence)
        self.assertNotIn("signed_delta=-", role_evidence)

        false_direction = ConversationSession()
        response = false_direction.process(
            "货物初始值20件，先下滑5件，继而攀升2件，净上升多少？"
        )
        self.assertEqual(response.outcome, Outcome.PREMISE_CONTRADICTION)
        self.assertIsNone(re.search(r"\d", response.message))

    def test_semicolon_comparative_difference_is_symmetric_and_dimension_bound(self):
        session = ConversationSession()
        response = session.process(
            "折岚点的长度是12厘米；对比岚石点的长度是0.08米，差值是多少？"
        )
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "差值=4 厘米")
        self.assertIn("comparison_difference_answer", session.last_trace)
        self.assertEqual(
            {fact.aliases[0] for fact in session.quantitative_facts},
            {"折岚点", "岚石点"},
        )

        directed = ConversationSession()
        response = directed.process(
            "折岚点长度1米；对比岚石点长度2米，折岚点比岚石点更长多少？"
        )
        self.assertNotEqual(response.outcome, Outcome.ANSWERED)
        self.assertFalse(
            any(
                item.startswith("comparison_difference_answer")
                for item in directed.last_trace
            )
        )

    def test_aggregate_requires_each_exact_entity_and_one_common_measure(self):
        session = ConversationSession()
        session.process("记录：霁蓝绳长度2米。")
        session.process("存档：岚灰绳长度150厘米。")
        session.process("登记：秋白绳长度200厘米。")

        response = session.process(
            "之前那组霁蓝绳和岚灰绳、秋白绳的长度总和是多少？"
        )
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "合计=5.5 米")
        bound_aliases = {
            re.search(r"reference_bind:([^;]+)", item).group(1)
            for item in session.last_trace
            if item.startswith("reference_bind:")
        }
        self.assertEqual(bound_aliases, {"霁蓝绳", "岚灰绳", "秋白绳"})

        missing = session.process(
            "霁蓝绳和未存绳的长度总和是多少？"
        )
        self.assertNotEqual(missing.outcome, Outcome.ANSWERED)
        self.assertIsNone(re.search(r"\d", missing.message))

        mixed_measure = ConversationSession()
        mixed_measure.process("记录：东弦的长度2米。")
        mixed_measure.process("记录：西弦的宽度3米。")
        response = mixed_measure.process("东弦和西弦的长度合计是多少？")
        self.assertNotEqual(response.outcome, Outcome.ANSWERED)
        self.assertIsNone(re.search(r"\d", response.message))

    def test_measurement_like_question_operands_never_enter_fact_memory(self):
        session = ConversationSession()
        session.process(
            "题目：量得梨汀点的长度等于5米；对比另一段长度7米，差值是多少？"
        )
        self.assertEqual(session.quantitative_facts, [])
        current = session.process("梨汀点的长度是多少？")
        self.assertNotEqual(current.outcome, Outcome.ANSWERED)

        mixed = ConversationSession()
        mixed.process(
            "记录：梨汀点的长度是2米。"
            "题目：量得梨汀点的长度等于5米，再测得梨汀点的长度为7米，"
            "求差值是多少？"
        )
        self.assertEqual(len(mixed.quantitative_facts), 1)
        self.assertEqual(mixed.quantitative_facts[0].aliases, ("梨汀点",))
        self.assertEqual(mixed.quantitative_facts[0].value, Decimal("2"))
        current = mixed.process("梨汀点的长度是多少？")
        self.assertEqual(current.outcome, Outcome.ANSWERED)
        self.assertEqual(current.message, "2 米")

    def test_compact_remeasurement_update_supersedes_wrapped_old_measure(self):
        session = ConversationSession()
        session.process("记录：绕云线的长度读数是2米。")
        session.process("换个话题，外面开始下雨了。")
        session.process(
            "重新测量并存档：绕云线的长度测量值为350厘米。"
        )
        latest = session.quantitative_facts[-1]
        self.assertEqual(latest.aliases, ("绕云线",))
        self.assertEqual(latest.measure_label, "长度")
        self.assertEqual(latest.supersedes_turn, 1)
        current = session.process("绕云线的长度当前值是多少？")
        self.assertEqual(current.outcome, Outcome.ANSWERED)
        self.assertEqual(current.message, "350 厘米")
        self.assertIn(3, [int(match) for match in re.findall(r"source_turn=(\d+)", " ".join(session.last_trace))])
        self.assertTrue(
            any(
                item.startswith("reference_superseded_excluded:")
                and "source_turn=1" in item
                and "latest_turn=3" in item
                for item in session.last_trace
            )
        )

    def test_capacity_content_roles_gate_ratio_before_answer(self):
        positive = ConversationSession()
        response = positive.process(
            "容器的内容物是3升，容器容量是10升，该内容占容量比例是多少？"
        )
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertIn("0.3", response.message)

        for text in (
            "容器的内容物是8升，容器容量是5升，该内容占容量比例是多少？",
            "木箱至多容纳5升，现有内容物计8升，内容物占容量比例是多少？",
            "已知合计容量5升，内容物计8升，内容物占容量比例是多少？",
        ):
            with self.subTest(text=text):
                violation = ConversationSession()
                response = violation.process(text)
                self.assertEqual(
                    response.outcome,
                    Outcome.PREMISE_CONTRADICTION,
                )
                self.assertIsNone(re.search(r"\d", response.message))
                self.assertIn(
                    "part_whole_relationship_conflict_gate",
                    violation.last_trace,
                )

    def test_question_operands_are_not_world_facts_but_explicit_declarations_are(self):
        task_session = ConversationSession()
        task_session.process("题目：梨汀点的长度是2米，之后变化量是多少？")
        self.assertEqual(task_session.quantitative_facts, [])
        self.assertTrue(
            all(
                item["skip_reason"] == "question_operand_not_declaration"
                for item in task_session.last_quantity_memory_diagnostics
            )
        )
        current = task_session.process("梨汀点的长度是多少？")
        self.assertNotEqual(current.outcome, Outcome.ANSWERED)

        arithmetic_task = ConversationSession()
        arithmetic_task.process(
            "题目：量得霜岚点长度5米，再测得霜岚点长度9米，求二者相加是多少？"
        )
        self.assertEqual(arithmetic_task.quantitative_facts, [])
        self.assertFalse(
            any(item["written"] for item in arithmetic_task.last_quantity_memory_diagnostics)
        )
        current = arithmetic_task.process("霜岚点的长度是多少？")
        self.assertNotEqual(current.outcome, Outcome.ANSWERED)

        mixed_session = ConversationSession()
        mixed_session.process(
            "记录：梨汀点的长度是2.4米。"
            "第一段长度12厘米，第二段长度7厘米，求它们长度差是多少"
        )
        self.assertEqual(len(mixed_session.quantitative_facts), 1)
        self.assertEqual(
            mixed_session.quantitative_facts[0].aliases,
            ("梨汀点",),
        )
        self.assertEqual(mixed_session.quantitative_facts[0].value, Decimal("2.4"))
        current = mixed_session.process("梨汀点的长度是多少？")
        self.assertEqual(current.outcome, Outcome.ANSWERED)
        self.assertEqual(current.message, "2.4 米")

    def test_conditional_operand_after_inline_declarations_is_not_written(self):
        session = ConversationSession()
        text = (
            "记录：㐀井的长度18米，𠮷段的长度7米；"
            "如果𠮷段实际是5米，两处相隔几步"
        )
        parsed = InputSemanticParser().parse(text)
        self.assertEqual(
            parsed.semantics.declaration_slot_ids,
            (),
        )

        response = session.process(text)

        self.assertNotEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(
            [
                (fact.aliases, fact.value, fact.unit)
                for fact in session.quantitative_facts
            ],
            [
                (("㐀井",), Decimal("18"), "米"),
                (("𠮷段",), Decimal("7"), "米"),
            ],
        )
        self.assertIn(
            "question_operand_not_declaration",
            [
                item["skip_reason"]
                for item in session.last_quantity_memory_diagnostics
                if item["slot_id"] == "slot-c:dimension:L"
            ],
        )

    def test_compact_pair_aggregate_requires_each_remembered_source(self):
        session = ConversationSession()
        session.process("记录：霁蓝绳长度2米。")
        session.process("存档：岚灰绳长度150厘米。")
        for query in (
            "霁蓝绳和岚灰绳的长度总和是多少？",
            "之前那对霁蓝绳、岚灰绳的长度合计是多少？",
            "此前说的霁蓝绳和岚灰绳的长度相加是多少？",
            "此前提到的霁蓝绳与岚灰绳长度加起来多少？",
            "前文所述霁蓝绳、岚灰绳长度合算多少？",
            "把霁蓝绳与岚灰绳的长度加起来是多少？",
            "霁蓝绳、岚灰绳长度求和是多少？",
            "霁蓝绳、岚灰绳两者的长度合计几何？",
            "霁蓝绳和岚灰绳，两个的长度加起来是多少？",
            "求霁蓝绳与岚灰绳的长度合计值",
            "前面登记的霁蓝绳与岚灰绳，它们的长度合起来几何",
        ):
            with self.subTest(query=query):
                response = session.process(query)
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertIn("3.5", response.message)
                self.assertTrue(
                    any(
                        item.startswith("reference_bind:")
                        and "source_turn=1" in item
                        for item in session.last_trace
                    )
                )
                self.assertTrue(
                    any(
                        item.startswith("reference_bind:")
                        and "source_turn=2" in item
                        for item in session.last_trace
                    )
                )

        missing = session.process(
            "之前那对霁蓝绳和未记绳的长度合计是多少？"
        )
        self.assertNotEqual(missing.outcome, Outcome.ANSWERED)
        self.assertIsNone(re.search(r"\d", missing.message))
        missing = session.process(
            "把霁蓝绳和未记绳的长度相加是多少？"
        )
        self.assertNotEqual(missing.outcome, Outcome.ANSWERED)
        self.assertIsNone(re.search(r"\d", missing.message))
        missing = session.process(
            "求霁蓝绳与未记绳的长度合计值"
        )
        self.assertNotEqual(missing.outcome, Outcome.ANSWERED)
        self.assertIsNone(re.search(r"\d", missing.message))
        incompatible = session.process(
            "霁蓝绳与岚灰绳的温度合计是多少？"
        )
        self.assertNotEqual(incompatible.outcome, Outcome.ANSWERED)
        self.assertIsNone(re.search(r"\d", incompatible.message))

    def test_archive_and_entity_side_frames_keep_exact_update_identity(self):
        session = ConversationSession()
        session.process("记录：霁蓝绳长度2米。")
        session.process(
            "备个案：霁蓝绳长度更新为350厘米，存档用。"
        )
        session.process("记录：栎湖点长度2米。")
        session.process(
            "新数据，栎湖点这边，长度测量值是200厘米，存档用。"
        )

        updated = session.quantitative_facts[1]
        framed = session.quantitative_facts[-1]
        self.assertEqual(updated.aliases, ("霁蓝绳",))
        self.assertEqual(updated.measure_label, "长度")
        self.assertTrue(updated.explicit_update)
        self.assertEqual(updated.supersedes_turn, 1)
        self.assertEqual(framed.aliases, ("栎湖点",))
        self.assertEqual(framed.measure_label, "长度")
        self.assertEqual(framed.turn, 3)
        self.assertFalse(framed.explicit_update)
        self.assertIsNone(framed.supersedes_turn)

        diagnostics = session.last_quantity_memory_diagnostics[0]
        self.assertFalse(diagnostics["written"])
        self.assertEqual(
            diagnostics["duplicate_suppression_decision"],
            "suppressed_semantic_duplicate",
        )
        self.assertEqual(
            diagnostics["turn_ordering"]["duplicate_match_turn"],
            3,
        )
        entity_span = diagnostics["raw_entity_span"]
        measure_span = diagnostics["raw_measure_span"]
        self.assertEqual(
            session._active_input_text[
                entity_span["start"] : entity_span["end"]
            ],
            "栎湖点",
        )
        self.assertEqual(
            session._active_input_text[
                measure_span["start"] : measure_span["end"]
            ],
            "长度",
        )
        current = session.process("栎湖点的长度当前值是多少？")
        self.assertEqual(current.outcome, Outcome.ANSWERED)
        self.assertEqual(current.message, "2 米")
        self.assertTrue(
            any(
                item.startswith("reference_bind:栎湖点;source_turn=3;")
                for item in session.last_trace
            )
        )

    def test_revisiting_superseded_values_records_a_new_latest_fact(self):
        examples = (
            (
                "新数据：折岚点的长度是2米。",
                "记一笔：折岚点的长度是3米。",
                "新数据，折岚点的长度是2米。",
            ),
            (
                "折岚点的长度是2米。",
                "新数据：折岚点的长度是3米。",
                "记一笔：折岚点的长度是2米。",
            ),
        )
        for older, newer, replayed in examples:
            with self.subTest(older=older, newer=newer):
                session = ConversationSession()
                session.process(older)
                session.process(newer)
                session.process(replayed)

                self.assertEqual(len(session.quantitative_facts), 3)
                self.assertEqual(
                    [fact.turn for fact in session.quantitative_facts],
                    [1, 2, 3],
                )
                self.assertEqual(
                    [fact.value for fact in session.quantitative_facts],
                    [Decimal("2"), Decimal("3"), Decimal("2")],
                )
                self.assertEqual(
                    session.quantitative_facts[-1].supersedes_turn,
                    2,
                )
                diagnostic = session.last_quantity_memory_diagnostics[0]
                self.assertEqual(
                    diagnostic["duplicate_suppression_decision"],
                    "not_suppressed",
                )
                self.assertEqual(
                    diagnostic["turn_ordering"],
                    {
                        "turn": 3,
                        "latest_turn_before_write": 2,
                        "supersedes_turn": 2,
                        "latest_turn_after_write": 3,
                        "duplicate_match_turn": None,
                    },
                )
                current = session.process("折岚点的长度当前值是多少？")
                self.assertEqual(current.outcome, Outcome.ANSWERED)
                self.assertEqual(current.message, "2 米")
                self.assertTrue(
                    any(
                        item.startswith(
                            "reference_superseded_excluded:alias=折岚点;"
                            "source_turn=1;latest_turn=3;"
                        )
                        for item in session.last_trace
                    )
                )

    def test_count_revisit_probe_preserves_latest_binding_and_current_duplicate(self):
        session = ConversationSession()
        inputs = (
            "画面中人物的数量=14个。",
            "人物的数量是多少？",
            "画面中人物的数量=13个。",
            "人物的数量是多少？",
            "画面中人物的数量=14个。",
            "人物的数量是多少？",
            "画面中人物的数量=14个。",
            "人物的数量是多少？",
        )
        observations = []
        for text in inputs:
            response = session.process(text)
            observations.append(
                (
                    response,
                    session.last_trace,
                    list(session.last_quantity_memory_diagnostics),
                )
            )
        responses = [response for response, _, _ in observations]

        self.assertEqual(
            [response.message for response in responses[1::2]],
            ["14 个", "13 个", "14 个", "14 个"],
        )
        for (response, trace, _), expected_turn in zip(
            observations[1::2],
            (1, 3, 5, 5),
        ):
            self.assertEqual(response.outcome, Outcome.ANSWERED)
            self.assertTrue(
                any(
                    re.search(
                        rf"reference_bind:.*source_turn={expected_turn};",
                        item,
                    )
                    for item in trace
                )
            )

        self.assertEqual(
            [(fact.turn, fact.value, fact.supersedes_turn)
             for fact in session.quantitative_facts],
            [
                (1, Decimal("14"), None),
                (3, Decimal("13"), 1),
                (5, Decimal("14"), 3),
            ],
        )
        self.assertEqual(
            observations[6][2][0][
                "duplicate_suppression_decision"
            ],
            "suppressed_semantic_duplicate",
        )
        self.assertEqual(
            observations[6][2][0]["turn_ordering"][
                "duplicate_match_turn"
            ],
            5,
        )
        self.assertTrue(
            any(
                item.startswith(
                    "reference_bind:画面中人物;source_turn=5;"
                )
                for item in session.last_trace
            )
        )

    def test_contextual_entity_head_does_not_bind_when_ambiguous(self):
        session = ConversationSession()
        session.process("画面中人物的数量=14个。")
        session.process("剧场中人物的数量=13个。")

        response = session.process("人物的数量是多少？")

        self.assertEqual(response.outcome, Outcome.NEED_INPUT)
        self.assertFalse(
            any(
                item.startswith("reference_bind:")
                for item in session.last_trace
            )
        )

    def test_attention_prefix_and_entity_side_frame_keep_exact_fact_identity(self):
        for prefix in (
            "留心",
            "注意",
            "说一下",
            "告诉你一个数据",
            "记一笔",
            "备个案",
            "数据点",
        ):
            with self.subTest(prefix=prefix):
                prefixed = ConversationSession()
                prefixed.process(
                    f"{prefix}：晖屿台的长度读数是7米，存档用。"
                )
                self.assertEqual(
                    prefixed.quantitative_facts[-1].aliases,
                    ("晖屿台",),
                )
                self.assertEqual(
                    prefixed.quantitative_facts[-1].measure_label,
                    "长度",
                )

        session = ConversationSession()
        session.process("留心：晖屿台的长度读数是7米，存档用。")
        attention_fact = session.quantitative_facts[-1]
        attention_evidence = session.last_quantity_memory_diagnostics[0]
        self.assertEqual(attention_fact.aliases, ("晖屿台",))
        self.assertEqual(attention_fact.measure_label, "长度")
        entity_span = attention_evidence["raw_entity_span"]
        measure_span = attention_evidence["raw_measure_span"]
        self.assertEqual(
            session._active_input_text[
                entity_span["start"] : entity_span["end"]
            ],
            "晖屿台",
        )
        self.assertEqual(
            session._active_input_text[
                measure_span["start"] : measure_span["end"]
            ],
            "长度",
        )
        response = session.process("报一下晖屿台的长度。")
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "7 米")
        response = session.process("晖屿台的长度，报个数。")
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "7 米")

        session.process("竹汀台的长度是80厘米。")
        session.process("竹汀台这边，长度是90厘米，存档用。")
        entity_side = session.last_quantity_memory_diagnostics[0]
        self.assertEqual(
            entity_side["canonical_entity_alias"],
            "竹汀台",
        )
        self.assertEqual(entity_side["canonical_measure_key"], "长度")
        self.assertTrue(entity_side["written"])
        self.assertEqual(
            entity_side["duplicate_suppression_decision"],
            "not_suppressed",
        )
        self.assertEqual(
            entity_side["turn_ordering"]["supersedes_turn"],
            4,
        )
        response = session.process("竹汀台的长度当前值是多少？")
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "90 厘米")

    def test_part_whole_ratio_uses_part_as_numerator_and_includes_precision(self):
        examples = (
            (
                "甲桶总量14升，其中一部分4升，该部分占总量的比例是多少",
                "比例=0.286 无量纲",
            ),
            (
                "乙桶总量12升，其中一部分10升，该部分占总量的比例是多少",
                "比例=0.833 无量纲",
            ),
            (
                "把牍皤看作10升，其中指定部分是3升，指定部分相当于整体的几分之几",
                "比例=0.300 无量纲",
            ),
        )
        for text, expected in examples:
            with self.subTest(text=text):
                session = ConversationSession()
                response = session.process(text)
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertEqual(response.message, expected)
                self.assertIn("numerator=slot-b", response.evidence[0])
                self.assertIn("denominator=slot-a", response.evidence[0])
                self.assertEqual(session.quantitative_facts, [])

    def test_explicit_difference_declarations_are_bound_per_clause(self):
        examples = (
            (
                "线轴的长度29米，布边的长度2米，两者相差多少",
                "差值=27 米",
                ("线轴", "布边"),
            ),
            (
                "线轴的长度5米，砖井的水位2米，两者相差多少",
                "差值=3 米",
                ("线轴", "砖井"),
            ),
            (
                "盐包的重量46千克，谷砣的重量11千克，两者相差多少",
                "差值=35 千克",
                ("盐包", "谷砣"),
            ),
            (
                "盐包的重量12千克，薯篓的重量39千克，两者相差多少",
                "差值=27 千克",
                ("盐包", "薯篓"),
            ),
        )
        for text, expected, aliases in examples:
            with self.subTest(text=text):
                parsed = InputSemanticParser().parse(text)
                self.assertIsInstance(
                    parsed.semantics.assertions[0],
                    QuantityDifferenceAssertion,
                )
                self.assertEqual(
                    parsed.semantics.declaration_slot_ids,
                    parsed.semantics.selected_slot_ids,
                )
                session = ConversationSession()
                response = session.process(text)
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertEqual(response.message, expected)
                self.assertEqual(
                    {
                        fact.aliases[0]
                        for fact in session.quantitative_facts
                    },
                    set(aliases),
                )
                self.assertTrue(
                    all(fact.turn == 1 for fact in session.quantitative_facts)
                )
                self.assertTrue(
                    all(
                        item["written"]
                        for item in session.last_quantity_memory_diagnostics
                    )
                )

        followup = ConversationSession()
        followup.process(examples[0][0])
        followup_response = followup.process("线轴的长度变化了多少")
        self.assertNotEqual(followup_response.outcome, Outcome.ANSWERED)

    def test_question_and_hypothetical_clause_values_are_not_remembered(self):
        task = ConversationSession()
        task_response = task.process(
            "题目：梨汀点的长度是2米，之后变化量是多少？"
        )
        self.assertNotEqual(task_response.outcome, Outcome.ANSWERED)
        self.assertEqual(task.quantitative_facts, [])

        conditional = ConversationSession()
        conditional_response = conditional.process(
            "甲比乙多多少，如果乙是5米？"
        )
        self.assertNotEqual(conditional_response.outcome, Outcome.ANSWERED)
        self.assertEqual(conditional.quantitative_facts, [])
        self.assertTrue(
            all(
                not item["written"]
                for item in conditional.last_quantity_memory_diagnostics
            )
        )

    def test_cross_turn_difference_remains_unresolved_without_inline_operands(self):
        session = ConversationSession()
        session.process("记录：霁蓝绳的长度12米。")
        session.process("闲聊：稍后再核对这两条记录。")
        session.process("记录：岚灰绳的长度500厘米。")
        response = session.process("霁蓝绳和岚灰绳的长度差值是多少？")
        self.assertEqual(response.outcome, Outcome.NEED_INPUT)
        self.assertFalse(re.search(r"\d", response.message))

    def test_delta_sequences_answer_final_value_or_requested_net_direction(self):
        examples = (
            (
                "槽洼一开始是6米，上升了2米，上升了2米，下降了3米，最终比最初高多少",
                "增加幅度=1 米",
            ),
            (
                "棚室一开始是23度，上升了5度，上升了3度，下降了6度，上升了3度，最终比最初高多少",
                "增加幅度=5 度",
            ),
            (
                "纸浆一开始是14度，下降了4度，上升了5度，上升了7度，上升了8度，最终是多少",
                "最终值=30 度",
            ),
            (
                "初始时，牾玢是23度，随后减少了4度，之后升高了6度，接着增加了5度，最后数值是多少",
                "最终值=30 度",
            ),
        )
        for text, expected in examples:
            with self.subTest(text=text):
                response = ConversationSession().process(text)
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertEqual(response.message, expected)

        endpoint_values = ConversationSession().process(
            "库存从10件增加到15件，再减少到12件，最终值是多少？"
        )
        self.assertEqual(endpoint_values.outcome, Outcome.ANSWERED)
        self.assertEqual(endpoint_values.message, "最终值=12 件")

        contradictory = ConversationSession().process(
            "药泥一开始是6度，上升了3度，上升了1度，下降了5度，下降了4度，上升了3度，最终比最初高多少"
        )
        self.assertEqual(
            contradictory.outcome,
            Outcome.PREMISE_CONTRADICTION,
        )

    def test_semantic_ratio_outputs_include_dimensionless_units(self):
        examples = (
            (
                "甲身高8米，乙身高2米，甲是乙的几倍",
                "比例=4.000 倍",
            ),
            (
                "甲桶总量14升，其中一部分4升，该部分占总量的比例是多少",
                "比例=0.286 无量纲",
            ),
            (
                "甲桶总量14升，其中一部分4升，该部分占总量的百分之多少",
                "比例=28.571 %",
            ),
        )
        for text, expected in examples:
            with self.subTest(text=text):
                response = ConversationSession().process(text)
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertEqual(response.message, expected)

    def test_semantic_sum_returns_converted_total_with_unit(self):
        session = ConversationSession()
        response = session.process(
            "甲长26.5厘米，乙长8.9厘米，丙长1.4米，丁长52.2厘米，总共多长"
        )
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "合计=227.6 厘米")
        self.assertTrue(
            any("1.4E+2" in item and "source=built_in" in item for item in response.evidence)
        )
        self.assertEqual(session.quantitative_facts, [])

    def test_delta_sequences_sum_only_requested_directional_magnitudes(self):
        examples = (
            (
                "药剂一开始是29度，上升了6度，下降了2度，上升了5度，一共下降了多少度",
                "累计下降幅度=2 度",
            ),
            (
                "药剂一开始是25度，上升了6度，上升了5度，上升了2度，下降了5度，下降了4度，一共下降了多少度",
                "累计下降幅度=9 度",
            ),
            (
                "棚室一开始是20度，上升了4度，上升了8度，下降了3度，一共上升多少度",
                "累计增加幅度=12 度",
            ),
        )
        for text, expected in examples:
            with self.subTest(text=text):
                parsed = InputSemanticParser().parse(text)
                assertion = next(
                    item
                    for item in parsed.semantics.assertions
                    if isinstance(item, ChangeDirectionAssertion)
                )
                self.assertTrue(assertion.is_delta_sequence)
                session = ConversationSession()
                response = session.process(text)
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertEqual(response.message, expected)
                self.assertIn("change_sequence_answer", session.last_trace)
                self.assertEqual(session.quantitative_facts, [])

    def test_quantity_conflicts_are_scoped_to_the_same_entity(self):
        separate_entities = ConversationSession().process(
            "甲质量2千克，乙质量3千克，合计多少千克"
        )
        self.assertNotEqual(
            separate_entities.outcome,
            Outcome.PREMISE_CONTRADICTION,
        )

        same_entity = ConversationSession().process(
            "甲的质量2千克，质量3千克"
        )
        self.assertEqual(
            same_entity.outcome,
            Outcome.NOT_APPLICABLE,
        )
        self.assertTrue(
            any("质量=2" in item and "质量=3" in item for item in same_entity.evidence)
        )


class R34SemanticSequenceTests(unittest.TestCase):
    def test_incomplete_directional_sequence_is_not_summed_positionally(self):
        response = ConversationSession().process(
            "库存起测值10件，接着加5件，随后下降3件，全程一共上升多少？"
        )
        self.assertEqual(response.outcome, Outcome.NEED_INPUT)
        self.assertFalse(re.search(r"\d", response.message))
        self.assertIn(
            "change semantics: an unresolved sequence was not summed positionally",
            response.evidence,
        )

    def test_signed_delta_sequences_distinguish_net_directional_and_final_values(self):
        examples = (
            (
                "库存一开始是10件，随后上扬5件，继而下挫3件，净变化是多少？",
                "净变化=+2 件",
                "signed_delta_sum",
            ),
            (
                "库存一开始是10件，随后上扬5件，继而下挫3件，累计上升多少？",
                "累计增加幅度=5 件",
                "sum_positive_delta_magnitudes",
            ),
            (
                "库存一开始是10件，随后上扬5件，继而下挫3件，累计下降多少？",
                "累计下降幅度=3 件",
                "sum_negative_delta_magnitudes",
            ),
            (
                "库存一开始是10件，随后上扬5件，继而下挫3件，最终是多少？",
                "最终值=12 件",
                "baseline_plus_signed_deltas",
            ),
        )
        for text, expected, aggregate_semantics in examples:
            with self.subTest(text=text):
                session = ConversationSession()
                response = session.process(text)
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertEqual(response.message, expected)
                role_evidence = next(
                    item
                    for item in session.last_semantic_diagnostics
                    if item.startswith("change sequence roles:")
                )
                self.assertIn("baseline=slot-a:", role_evidence)
                self.assertIn("delta-1=slot-b:", role_evidence)
                self.assertIn(":increase:5", role_evidence)
                self.assertIn("delta-2=slot-c:", role_evidence)
                self.assertIn(":decrease:3", role_evidence)
                self.assertIn(
                    f"change aggregate semantics: {aggregate_semantics}",
                    session.last_semantic_diagnostics,
                )
                self.assertEqual(session.quantitative_facts, [])

    def test_net_direction_premise_conflict_blocks_a_positive_answer(self):
        response = ConversationSession().process(
            "库存一开始是10件，随后下挫3件，继而上扬1件，净上升多少？"
        )
        self.assertEqual(response.outcome, Outcome.PREMISE_CONTRADICTION)
        self.assertEqual(
            response.premise_reports[0].violation_type,
            "change_query_direction",
        )
        self.assertFalse(response.message.startswith("增加幅度="))

    def test_composite_difference_declarations_become_source_facts(self):
        session = ConversationSession()
        answer = session.process(
            "线轴的长度29米，布边的长度2米，一问两者之差是多少？"
        )
        self.assertEqual(answer.outcome, Outcome.ANSWERED)
        self.assertEqual(answer.message, "差值=27 米")
        self.assertEqual(
            {fact.aliases[0] for fact in session.quantitative_facts},
            {"线轴", "布边"},
        )
        self.assertTrue(
            all(
                fact.measure_label == "长度" and fact.turn == 1
                for fact in session.quantitative_facts
            )
        )

        follow_up = session.process("线轴的长度变化量是多少？")
        self.assertNotEqual(follow_up.outcome, Outcome.ANSWERED)
        self.assertEqual(len(session.quantitative_facts), 2)

    def test_compact_capacity_roles_reject_overfull_percent_without_harming_valid_ratio(self):
        valid = ConversationSession().process(
            "已知木箱合计容量10升，内容物计4升；"
            "内容物相当于木箱的百分之几？"
        )
        self.assertEqual(valid.outcome, Outcome.ANSWERED)
        self.assertEqual(valid.message, "比例=40.000 %")

        invalid = ConversationSession().process(
            "已知木箱合计容量5升，内容物计8升；"
            "内容物相当于木箱的百分之几？"
        )
        self.assertEqual(invalid.outcome, Outcome.PREMISE_CONTRADICTION)
        self.assertEqual(
            invalid.premise_reports[0].violation_type,
            "part_exceeds_whole",
        )
        self.assertFalse(re.search(r"\d", invalid.message))

        descriptor_valid = ConversationSession().process(
            "已知青箱合计容量10升，白液计8升；"
            "白液相当于青箱的百分之几？"
        )
        self.assertEqual(descriptor_valid.outcome, Outcome.ANSWERED)
        self.assertEqual(descriptor_valid.message, "比例=80.000 %")

        descriptor_invalid = ConversationSession().process(
            "已知青箱合计容量5升，白液计8升；"
            "白液相当于青箱的百分之几？"
        )
        self.assertEqual(
            descriptor_invalid.outcome,
            Outcome.PREMISE_CONTRADICTION,
        )
        self.assertFalse(re.search(r"\d", descriptor_invalid.message))

    def test_generic_compact_aggregate_share_infers_whole_and_part_roles(self):
        valid = ConversationSession().process(
            "已知青匣合计10升，白液计8升；"
            "白液相当于青匣的百分之几？"
        )
        self.assertEqual(valid.outcome, Outcome.ANSWERED)
        self.assertEqual(valid.message, "比例=80.000 %")

        invalid = ConversationSession().process(
            "已知青匣合计5升，白液计8升；"
            "白液相当于青匣的百分之几？"
        )
        self.assertEqual(invalid.outcome, Outcome.PREMISE_CONTRADICTION)
        self.assertEqual(
            invalid.premise_reports[0].violation_type,
            "part_exceeds_whole",
        )
        self.assertFalse(re.search(r"\d", invalid.message))

    def test_change_reference_needs_change_evidence_not_just_latest_value(self):
        session = ConversationSession()
        session.process("记录：霁蓝绳的长度读数是9米。")

        change = session.process("霁蓝绳的长度如今变了多少？")
        self.assertEqual(change.outcome, Outcome.NEED_INPUT)
        self.assertIsNone(re.search(r"\d", change.message))
        self.assertIn(
            "reference_change_unresolved:insufficient_history",
            session.last_trace,
        )

        current = session.process("霁蓝绳的长度当前值是多少？")
        self.assertEqual(current.outcome, Outcome.ANSWERED)
        self.assertEqual(current.message, "9 米")

        ordered = ConversationSession()
        ordered.process("记录：漆岚线的长度是5米。")
        ordered.process("重新测量并修正：漆岚线的长度为8米。")
        change = ordered.process("漆岚线的长度如今变了多少？")
        self.assertEqual(change.outcome, Outcome.ANSWERED)
        self.assertEqual(change.message, "变化幅度=3 米")
        self.assertTrue(
            any(
                item.startswith(
                    "reference_change_calculated:from_turn=1;to_turn=2;"
                )
                for item in ordered.last_trace
            )
        )

    def test_generalized_trend_frames_keep_baseline_out_of_delta_aggregates(self):
        examples = (
            (
                "货架开测时是10件，接着上升5件，紧跟着下降3件，净变化是多少？",
                "净变化=+2 件",
                "signed_delta_sum",
                "signed_delta=+5",
                "signed_delta=-3",
            ),
            (
                "货架起测值为10件，旋即上扬5件，尔后下挫3件，累计上升多少？",
                "累计增加幅度=5 件",
                "sum_positive_delta_magnitudes",
                "signed_delta=+5",
                "signed_delta=-3",
            ),
            (
                "货架初始值是10件，不久下降3件，随后增加1件，累计下降多少？",
                "累计下降幅度=3 件",
                "sum_negative_delta_magnitudes",
                "signed_delta=-3",
                "signed_delta=+1",
            ),
            (
                "货架起测值10件，接着增加5件，随后减少3件，最终是多少？",
                "最终值=12 件",
                "baseline_plus_signed_deltas",
                "signed_delta=+5",
                "signed_delta=-3",
            ),
        )
        for text, expected, aggregate_semantics, *signed_deltas in examples:
            with self.subTest(text=text):
                session = ConversationSession()
                response = session.process(text)
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertEqual(response.message, expected)
                role_evidence = next(
                    item
                    for item in session.last_semantic_diagnostics
                    if item.startswith("change sequence roles:")
                )
                self.assertIn("baseline_value=10", role_evidence)
                for signed_delta in signed_deltas:
                    self.assertIn(signed_delta, role_evidence)
                self.assertIn(
                    f"change aggregate semantics: {aggregate_semantics}",
                    session.last_semantic_diagnostics,
                )
                self.assertEqual(session.quantitative_facts, [])

    def test_directional_sequences_precede_sums_without_harming_measurement_lists(self):
        examples = (
            (
                "货物初始值20件，随后上扬5件，继而下挫2件，全程一共上升多少？",
                Outcome.ANSWERED,
                "累计增加幅度=5 件",
                "sum_positive_delta_magnitudes",
            ),
            (
                "货物初始值20件，随后上扬5件，继而下挫2件，全程一共下降多少？",
                Outcome.ANSWERED,
                "累计下降幅度=2 件",
                "sum_negative_delta_magnitudes",
            ),
            (
                "货物初始值20件，随后上扬5件，继而下挫2件，净变化是多少？",
                Outcome.ANSWERED,
                "净变化=+3 件",
                "signed_delta_sum",
            ),
            (
                "货物初始值20件，随后下挫5件，继而上扬2件，净上升多少？",
                Outcome.PREMISE_CONTRADICTION,
                None,
                "signed_delta_sum",
            ),
        )
        for text, outcome, expected, aggregate in examples:
            with self.subTest(text=text):
                session = ConversationSession()
                response = session.process(text)
                self.assertEqual(response.outcome, outcome)
                if expected is None:
                    self.assertFalse(re.search(r"\d", response.message))
                    self.assertTrue(
                        any(
                            "outcome=conflict" in item
                            for item in session.last_semantic_diagnostics
                        )
                    )
                else:
                    self.assertEqual(response.message, expected)
                self.assertEqual(
                    session.last_semantic_route.species.value,
                    "change_cumulative"
                    if "cumulative" in aggregate or "magnitudes" in aggregate
                    else "change_net",
                )
                self.assertTrue(
                    any(
                        item.startswith("semantic_resolution:trend_delta_sequence:")
                        for item in session.last_trace
                    )
                )
                self.assertNotIn("semantic_sum_answer", session.last_trace)
                self.assertFalse(
                    any(
                        item.startswith("semantic_resolution:sum_operands:")
                        for item in session.last_trace
                    )
                )
                if expected is not None:
                    self.assertTrue(
                        any(
                            item.startswith("change sequence roles: baseline=")
                            and "baseline_value=20" in item
                            and "signed_delta=" in item
                            for item in session.last_semantic_diagnostics
                        )
                    )

        for aggregate_surface in ("两项全程一共", "二者诸项相加", "两项统共"):
            with self.subTest(aggregate_surface=aggregate_surface):
                mixed_sum = ConversationSession()
                summed = mixed_sum.process(
                    "测得青绳的长度为1米，量出来白绳的长度是50厘米，"
                    f"{aggregate_surface}是多少？"
                )
                self.assertEqual(summed.outcome, Outcome.ANSWERED)
                self.assertEqual(summed.message, "合计=1.5 米")
                self.assertEqual(
                    mixed_sum.last_semantic_route.species.value,
                    "multi_sum",
                )
                self.assertIn("semantic_sum_answer", mixed_sum.last_trace)

        incompatible_sum = ConversationSession().process(
            "赤绳长度2米，蓝盒质量3千克，统共是多少？"
        )
        self.assertNotEqual(incompatible_sum.outcome, Outcome.ANSWERED)
        self.assertFalse(re.search(r"\d", incompatible_sum.message))

    def test_r34_direction_feature_variations_and_seed_precedence(self):
        from r34_continuous_replay import _generated_direction_variation_items

        variation_items = _generated_direction_variation_items()
        self.assertEqual(len(variation_items), 120)
        cue_surface = "".join(rule_core_module._INCREASE_CUES) + "".join(
            rule_core_module._DECREASE_CUES
        )
        self.assertTrue(
            all(
                verb not in cue_surface
                for verb in (
                    "扩展",
                    "膨胀",
                    "攀高",
                    "拓宽",
                    "隆起",
                    "伸展",
                    "收窄",
                    "萎缩",
                    "坠低",
                    "沉降",
                    "凹陷",
                    "塌陷",
                )
            )
        )
        expected = {
            "净变化是多少？": ("净变化=+3", "change_net"),
            "累计增加多少？": ("累计增加幅度=5", "change_cumulative"),
            "累计下降多少？": ("累计下降幅度=2", "change_cumulative"),
            "最终值是多少？": ("最终值=23", "change_net"),
        }
        for item in variation_items:
            with self.subTest(row_id=item["id"]):
                session = ConversationSession()
                response = session.process(item["text"])
                answer_prefix, route = expected[item["text"].split("，")[-1]]
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertTrue(response.message.startswith(answer_prefix))
                self.assertTrue(
                    response.message.endswith(("米", "秒", "千克", "升", "°C"))
                )
                self.assertEqual(
                    session.last_semantic_route.species.value,
                    route,
                )
                self.assertIn("change_sequence_answer", session.last_trace)
                self.assertTrue(
                    any(
                        item.startswith("change sequence roles: baseline=")
                        for item in session.last_semantic_diagnostics
                    )
                )
                self.assertFalse(
                    any(
                        item.startswith("semantic_resolution:sum_operands:")
                        for item in session.last_trace
                    )
                )

        for text, expected_message in (
            (
                "甲长度=12米，乙长度=5米，问两个数据的间距是几米？",
                "差值=7 米",
            ),
            (
                "甲的距离为12米，乙的距离为5米，问它们间隔几何？",
                "差值=7 米",
            ),
        ):
            session = ConversationSession()
            response = session.process(text)
            self.assertEqual(response.outcome, Outcome.ANSWERED)
            self.assertEqual(response.message, expected_message)
            self.assertEqual(session.last_semantic_route.species.value, "difference")
            self.assertIn("comparison_difference_answer", session.last_trace)
            self.assertFalse(
                any(item.startswith("seed_rule_dispatch") for item in session.last_trace)
            )

    def test_route_without_change_query_intent_returns_clarification(self):
        from dataclasses import replace

        text = "货物初始值20件，先增加5件，再减少2件，净变化是多少？"
        parsed = InputSemanticParser().parse(text)
        change = next(
            assertion
            for assertion in parsed.semantics.assertions
            if isinstance(assertion, ChangeDirectionAssertion)
        )
        semantics = replace(
            parsed.semantics,
            assertions=(replace(change, magnitude_requested=False),),
        )
        session = ConversationSession()
        response = session.process(text, semantics=semantics)
        self.assertEqual(response.outcome, Outcome.NEED_INPUT)
        self.assertIsNone(re.search(r"\d", response.message))
        self.assertEqual(response.missing, ("change query intent",))
        self.assertTrue(
            any(
                item.startswith(
                    "semantic_change_sequence_evaluation:route=change_net"
                )
                for item in session.last_trace
            )
        )
        self.assertNotIn("change_sequence_answer", session.last_trace)

    def test_baseline_surface_variants_do_not_fall_back_to_multi_sum(self):
        examples = (
            (
                "库存基线值是20件，随后上扬5件，继而下挫2件，"
                "全程一共上升多少？",
                "累计增加幅度=5 件",
                "change_cumulative",
                "sum_positive_delta_magnitudes",
            ),
            (
                "库存基准值20件；先攀升5件；尔后回落2件；"
                "全程一共下降多少？",
                "累计下降幅度=2 件",
                "change_cumulative",
                "sum_negative_delta_magnitudes",
            ),
            (
                "库存原始读数20件，接着下调5件，旋即回升2件，"
                "净变化是多少？",
                "净变化=-3 件",
                "change_net",
                "signed_delta_sum",
            ),
            (
                "库存开局值20件，增长8件，再降低3件，"
                "总上升幅度是多少？",
                "累计增加幅度=8 件",
                "change_cumulative",
                "sum_positive_delta_magnitudes",
            ),
            (
                "库存起步值20件，增长5件，降低2件，累计上升是多少？",
                "累计增加幅度=5 件",
                "change_cumulative",
                "sum_positive_delta_magnitudes",
            ),
            (
                "库存期初值20件；先攀升5件；接着回升3件；"
                "尔后回落2件；随后增加1件；累计上升多少？",
                "累计增加幅度=9 件",
                "change_cumulative",
                "sum_positive_delta_magnitudes",
            ),
            (
                "库存最初读数20件，先下调2件，再下降3件，"
                "然后回升5件，净变化是多少？",
                "净变化=0 件",
                "change_net",
                "signed_delta_sum",
            ),
            (
                "库存始值20件，先上扬5件，再下挫2件，净变化是多少？",
                "净变化=+3 件",
                "change_net",
                "signed_delta_sum",
            ),
        )
        for text, expected, route, aggregate in examples:
            with self.subTest(text=text):
                session = ConversationSession()
                response = session.process(text)
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertEqual(response.message, expected)
                self.assertIsNotNone(session.last_semantic_route)
                self.assertEqual(
                    session.last_semantic_route.species.value,
                    route,
                )
                self.assertTrue(
                    any(
                        item.startswith("semantic_resolution:trend_delta_sequence:")
                        for item in session.last_trace
                    )
                )
                self.assertFalse(
                    any(
                        item.startswith("semantic_resolution:sum_operands:")
                        for item in session.last_trace
                    )
                )
                self.assertNotIn("semantic_sum_answer", session.last_trace)
                self.assertTrue(
                    any(
                        item.startswith("change sequence roles: baseline=")
                        and "baseline_value=20" in item
                        and "signed_delta=" in item
                        for item in session.last_semantic_diagnostics
                    )
                )
                self.assertIn(
                    f"change aggregate semantics: {aggregate}",
                    session.last_semantic_diagnostics,
                )

    def test_nonpositive_net_conflicts_with_net_increase_premise(self):
        examples = (
            "货架开测时10件，随后下降3件，接着增加1件，净上升多少？",
            "货架起测值10件，接着增加5件，随后减少5件，净上升多少？",
        )
        for text in examples:
            with self.subTest(text=text):
                response = ConversationSession().process(text)
                self.assertEqual(
                    response.outcome,
                    Outcome.PREMISE_CONTRADICTION,
                )
                self.assertEqual(
                    response.premise_reports[0].violation_type,
                    "change_query_direction",
                )
                self.assertFalse(re.search(r"\d", response.message))

    def test_net_wording_overrides_cumulative_cues_and_exposes_premise_result(self):
        examples = (
            (
                "库存开测时10件，随后上扬5件，继而下挫3件，"
                "全程一共净升量是多少？",
                Outcome.ANSWERED,
                "净变化=+2 件",
                "signed_delta_sum",
                "signed_net=2",
                "outcome=pass",
            ),
            (
                "库存起测值10件，接着增加2件，随后减少5件，"
                "合共净增高多少？",
                Outcome.PREMISE_CONTRADICTION,
                None,
                None,
                "signed_net=-3",
                "outcome=conflict",
            ),
            (
                "库存开场10件，随后增加4件，紧跟着减少4件，净变化是多少？",
                Outcome.ANSWERED,
                "净变化=0 件",
                "signed_delta_sum",
                None,
                None,
            ),
            (
                "库存初始值10件，随后上升5件，继而下降3件，累计上升量是多少？",
                Outcome.ANSWERED,
                "累计增加幅度=5 件",
                "sum_positive_delta_magnitudes",
                None,
                None,
            ),
            (
                "库存起点值10件，接着上升5件，随后下降3件，总下降幅度是多少？",
                Outcome.ANSWERED,
                "累计下降幅度=3 件",
                "sum_negative_delta_magnitudes",
                None,
                None,
            ),
        )
        for text, outcome, message, aggregate, premise_fragment, result_fragment in examples:
            with self.subTest(text=text):
                session = ConversationSession()
                response = session.process(text)
                self.assertEqual(response.outcome, outcome)
                if message is None:
                    self.assertFalse(re.search(r"\d", response.message))
                else:
                    self.assertEqual(response.message, message)
                if aggregate is not None:
                    self.assertIn(
                        f"change aggregate semantics: {aggregate}",
                        session.last_semantic_diagnostics,
                    )
                if premise_fragment is not None:
                    self.assertTrue(
                        any(
                            premise_fragment in item
                            for item in session.last_semantic_diagnostics
                        )
                    )
                if result_fragment is not None:
                    self.assertTrue(
                        any(
                            result_fragment in item
                            for item in session.last_semantic_diagnostics
                        )
                    )

    def test_unresolved_direction_sequence_is_not_summed_positionally(self):
        session = ConversationSession()
        response = session.process(
            "库存初始值10件，随后上升又下降5件，接着增加3件，累计上升多少？"
        )
        self.assertEqual(response.outcome, Outcome.NEED_INPUT)
        self.assertIsNone(re.search(r"\d", response.message))
        self.assertIn("change_sequence_incomplete", session.last_trace)
        self.assertNotIn("semantic_sum_answer", session.last_trace)

    def test_multi_measurement_sum_and_compact_ratio_surfaces(self):
        sum_session = ConversationSession()
        summed = sum_session.process(
            "测得青绳的长度为1米，量出来白绳的长度是50厘米，"
            "二者诸项相加是多少？"
        )
        self.assertEqual(summed.outcome, Outcome.ANSWERED)
        self.assertEqual(summed.message, "合计=1.5 米")
        self.assertIn("semantic_sum_answer", sum_session.last_trace)

        ratio_session = ConversationSession()
        ratio = ratio_session.process(
            "甲身高8米，乙身高2米，问倍数关系如何？"
        )
        self.assertEqual(ratio.outcome, Outcome.ANSWERED)
        self.assertEqual(ratio.message, "比例=4.000 倍")
        self.assertIn("semantic_ratio_answer", ratio_session.last_trace)
        self.assertTrue(
            any(
                item.startswith("semantic_resolution:ratio_roles:numerator=")
                and "denominator=" in item
                for item in ratio_session.last_trace
            )
        )

    def test_r34_generalized_positive_coverage_preserves_semantic_boundaries(self):
        answer_cases = (
            (
                "甲标杆长8米，乙标杆长3米，两者差距有多大？",
                "差值=5 米",
                "difference",
                "comparison_difference_answer",
            ),
            (
                "甲标杆长8米，乙标杆长3米，求二者相差数值。",
                "差值=5 米",
                "difference",
                "comparison_difference_answer",
            ),
            (
                "货物初始值20件，先下滑5件，继而攀升2件，到最终读数为多少？",
                "最终值=17 件",
                "change_net",
                "change_sequence_answer",
            ),
            (
                "货物起点值10件，先减少4件，再增加2件，终了时的读数几何？",
                "最终值=8 件",
                "change_net",
                "change_sequence_answer",
            ),
            (
                "甲标杆长8米，乙标杆长2米，倍数关系如何？",
                "比例=4.000 倍",
                "ratio",
                "semantic_ratio_answer",
            ),
            (
                "甲标杆长8米，乙标杆长2米，比例关系如何？",
                "比例=4.000 倍",
                "ratio",
                "semantic_ratio_answer",
            ),
            (
                "甲标杆长度3米，乙标杆长度150厘米，比例关系如何？",
                "比例=2.000 倍",
                "ratio",
                "semantic_ratio_answer",
            ),
            (
                "库存起点值10件，先增加5件，随后减少3件，全程净增加值是多少？",
                "净变化=+2 件",
                "change_net",
                "change_sequence_answer",
            ),
            (
                "库存初值10件，先下降5件，随后增加2件，全程净差是多少？",
                "净变化=-3 件",
                "change_net",
                "change_sequence_answer",
            ),
        )
        for text, expected, route, trace_marker in answer_cases:
            with self.subTest(text=text):
                session = ConversationSession()
                response = session.process(text)
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertEqual(response.message, expected)
                self.assertEqual(
                    session.last_semantic_route.species.value,
                    route,
                )
                self.assertIn(trace_marker, session.last_trace)
                if route in {"change_net", "change_cumulative"}:
                    self.assertTrue(
                        any(
                            item.startswith(
                                "semantic_resolution:trend_delta_sequence:"
                            )
                            for item in session.last_trace
                        )
                    )
                    self.assertTrue(
                        any(
                            item.startswith("change sequence roles: baseline=")
                            for item in session.last_semantic_diagnostics
                        )
                    )
                    self.assertIn("件", response.message)

        mixed_sum = ConversationSession()
        summed = mixed_sum.process(
            "测得青绳的长度为1米，量出来白绳的长度是50厘米，"
            "两者全部加起来是多少？"
        )
        self.assertEqual(summed.outcome, Outcome.ANSWERED)
        self.assertEqual(summed.message, "合计=1.5 米")
        self.assertEqual(mixed_sum.last_semantic_route.species.value, "multi_sum")
        self.assertIn("semantic_sum_answer", mixed_sum.last_trace)

        part_whole = ConversationSession()
        share = part_whole.process(
            "青箱总容量10升，内含蓝液2升，蓝液占总容量的百分之几？"
        )
        self.assertEqual(share.outcome, Outcome.ANSWERED)
        self.assertEqual(share.message, "比例=20.000 %")
        self.assertEqual(part_whole.last_semantic_route.species.value, "partwhole")
        self.assertIn("semantic_part_whole_ratio_answer", part_whole.last_trace)

        negative_cases = (
            (
                "甲梁长度8米，乙等待时间3秒，两者差距有多大？",
                None,
            ),
            (
                "蓝匣高度2米，红匣高度5米；蓝匣比红匣更高多少？",
                "difference",
            ),
            (
                "货物起始值10件，先减少5件再增加2件，结束时比起开场更高多少？",
                "change_net",
            ),
            (
                "库存起点值10件，先下降5件，随后增加2件，全程净上升多少？",
                "change_net",
            ),
            (
                "甲标杆长2米，乙标杆长8米，甲比乙更长多少？",
                "difference",
            ),
        )
        for text, route in negative_cases:
            with self.subTest(text=text):
                session = ConversationSession()
                response = session.process(text)
                self.assertNotEqual(response.outcome, Outcome.ANSWERED)
                self.assertFalse(re.search(r"\d", response.message))
                if route is None:
                    self.assertNotEqual(
                        getattr(
                            getattr(session.last_semantic_route, "species", None),
                            "value",
                            None,
                        ),
                        "difference",
                    )
                else:
                    self.assertEqual(
                        session.last_semantic_route.species.value,
                        route,
                    )

        for text, aggregate in (
            (
                "货物初始值20件，随后上扬5件，继而下挫2件，全程一共上升多少？",
                "sum_positive_delta_magnitudes",
            ),
            (
                "货物初始值20件，随后上扬5件，继而下挫2件，全程一共下降多少？",
                "sum_negative_delta_magnitudes",
            ),
            (
                "货物初始值20件，随后下挫5件，继而上扬2件，净上升多少？",
                "signed_delta_sum",
            ),
        ):
            with self.subTest(text=text):
                session = ConversationSession()
                response = session.process(text)
                self.assertEqual(
                    response.outcome,
                    Outcome.PREMISE_CONTRADICTION
                    if "净上升" in text
                    else Outcome.ANSWERED,
                )
                if "净上升" in text:
                    self.assertTrue(
                        any(
                            "outcome=conflict" in item
                            for item in session.last_semantic_diagnostics
                        )
                    )
                    self.assertFalse(re.search(r"\d", response.message))
                else:
                    self.assertIn(
                        f"change aggregate semantics: {aggregate}",
                        session.last_semantic_diagnostics,
                    )
                self.assertTrue(
                    any(
                        item.startswith(
                            "semantic_resolution:trend_delta_sequence:"
                        )
                        for item in session.last_trace
                    )
                )

    def test_r34_ratio_compact_surfaces_preserve_legacy_and_explicit_roles(self):
        examples = (
            (
                "量得甲梁长度8米，测得乙梁长度2米，问倍数？",
                "比例=4.000 倍",
                "slot-a:dimension:L",
                "slot-b:dimension:L",
            ),
            (
                "量得甲梁长度8米，测得乙梁长度2米，问倍数关系如何？",
                "比例=4.000 倍",
                "slot-a:dimension:L",
                "slot-b:dimension:L",
            ),
            (
                "量得甲梁长度8米，测得乙梁长度2米，倍数关系如何？",
                "比例=4.000 倍",
                "slot-a:dimension:L",
                "slot-b:dimension:L",
            ),
            (
                "量得甲梁长度8米，测得乙梁长度2米，甲是乙的几倍？",
                "比例=4.000 倍",
                "slot-a:dimension:L",
                "slot-b:dimension:L",
            ),
            (
                "量得甲梁长度8米，测得乙梁长度2米，问乙对甲的倍数关系如何？",
                "比例=0.250 倍",
                "slot-b:dimension:L",
                "slot-a:dimension:L",
            ),
            (
                "读得甲梁长8米，记录乙梁长2米，甲相对于乙的比例关系如何？",
                "比例=4.000 倍",
                "slot-a:dimension:L",
                "slot-b:dimension:L",
            ),
            (
                "量得甲梁长度8米，测得乙梁长度2米，问甲相对于乙的比例是多少？",
                "比例=4.000 倍",
                "slot-a:dimension:L",
                "slot-b:dimension:L",
            ),
        )
        for text, expected, numerator, denominator in examples:
            with self.subTest(text=text):
                session = ConversationSession()
                response = session.process(text)
                self.assertEqual(response.outcome, Outcome.ANSWERED)
                self.assertEqual(response.message, expected)
                self.assertEqual(session.last_semantic_route.species.value, "ratio")
                self.assertIn("semantic_ratio_answer", session.last_trace)
                role_diagnostic = next(
                    item
                    for item in session.last_trace
                    if item.startswith("semantic_resolution:ratio_roles:")
                )
                self.assertIn(f"numerator={numerator}", role_diagnostic)
                self.assertIn(f"denominator={denominator}", role_diagnostic)

        unresolved = ConversationSession()
        response = unresolved.process(
            "量得甲梁长度8米，测得乙梁长度2米，比例是多少？"
        )
        self.assertEqual(response.outcome, Outcome.NEED_INPUT)
        self.assertIsNone(unresolved.last_semantic_route)
        self.assertFalse(re.search(r"\d", response.message))

        incompatible = ConversationSession()
        response = incompatible.process(
            "量得甲梁长度8米，测得乙箱质量2千克，甲是乙的几倍？"
        )
        self.assertEqual(response.outcome, Outcome.NO_EVIDENCE)
        self.assertEqual(incompatible.last_semantic_route.species.value, "ratio")
        self.assertFalse(re.search(r"\d", response.message))

        part_whole = ConversationSession()
        response = part_whole.process(
            "甲桶总量10升，其中一部分4升，该部分占总量的比例是多少？"
        )
        self.assertEqual(response.outcome, Outcome.ANSWERED)
        self.assertEqual(response.message, "比例=0.400 无量纲")
        self.assertEqual(part_whole.last_semantic_route.species.value, "partwhole")

        inverse_trap = ConversationSession()
        response = inverse_trap.process(
            "甲绳长2米，乙绳长8米，甲比乙大多少倍？"
        )
        self.assertNotEqual(response.outcome, Outcome.ANSWERED)
        self.assertFalse(re.search(r"\d", response.message))

    def test_recent_and_current_quantity_requests_bind_latest_fact(self):
        session = ConversationSession()
        session.process("记录：霁蓝绳的长度读数是9米。")
        session.process("重新测量并修正：霁蓝绳的长度读数为11米。")

        recent = session.process("霁蓝绳最近的长度读数是多少？")
        self.assertEqual(recent.outcome, Outcome.ANSWERED)
        self.assertEqual(recent.message, "11 米")
        self.assertTrue(
            any("source_turn=2" in item for item in session.last_trace if item.startswith("reference_bind:"))
        )
        self.assertTrue(
            any(
                "source_turn=1" in item and "latest_turn=2" in item
                for item in session.last_trace
                if item.startswith("reference_superseded_excluded:")
            )
        )

        current = session.process("霁蓝绳的长度数值当前是多少？")
        self.assertEqual(current.outcome, Outcome.ANSWERED)
        self.assertEqual(current.message, "11 米")


if __name__ == "__main__":
    unittest.main()
