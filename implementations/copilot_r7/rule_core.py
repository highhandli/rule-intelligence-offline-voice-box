"""A small, auditable rule-intelligence core reconstructed from the permitted sources."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from hashlib import sha256
import json
import re
import time
import unicodedata
from typing import Callable, Iterable, Mapping


class Outcome(str, Enum):
    ANSWERED = "answered"
    NEED_INPUT = "need_input"
    NO_EVIDENCE = "no_evidence"
    NOT_APPLICABLE = "not_applicable"
    PREMISE_CONTRADICTION = "premise_contradiction"


class ComparisonRelation(str, Enum):
    GREATER_THAN = "greater_than"
    GREATER_OR_EQUAL = "greater_or_equal"
    LESS_THAN = "less_than"
    LESS_OR_EQUAL = "less_or_equal"
    EQUAL = "equal"
    NOT_EQUAL = "not_equal"


class QuantityOrder(str, Enum):
    LESS_THAN = "less_than"
    EQUAL = "equal"
    GREATER_THAN = "greater_than"


class ChangeDirection(str, Enum):
    INCREASE = "increase"
    DECREASE = "decrease"


class ChangeMeasure(str, Enum):
    NET = "net"
    CUMULATIVE_DIRECTIONAL = "cumulative_directional"


APPROVAL_GUARD_PREDECESSOR = "r19.semantic-role-gate.v1"
APPROVAL_GUARD_VERSION = "r20.semantic-role-gate.v2"
_CJK_CODEPOINT_RANGES = (
    r"\u3400-\u4dbf\u4e00-\u9fff"
    r"\U00020000-\U0002ee5f\U0002f800-\U0002fa1f"
    r"\U00030000-\U000323af"
)


def _is_cjk_character(character: str) -> bool:
    codepoint = ord(character)
    return (
        0x3400 <= codepoint <= 0x4DBF
        or 0x4E00 <= codepoint <= 0x9FFF
        or 0x20000 <= codepoint <= 0x2EE5F
        or 0x2F800 <= codepoint <= 0x2FA1F
        or 0x30000 <= codepoint <= 0x323AF
    )


class SemanticAssertion:
    """Marker base for assertions produced by an input semantic parser."""


@dataclass(frozen=True)
class QuantityComparisonAssertion(SemanticAssertion):
    left_slot: str
    relation: ComparisonRelation
    right_slot: str


@dataclass(frozen=True)
class QuantityDifferenceAssertion(SemanticAssertion):
    left_slot: str
    right_slot: str


@dataclass(frozen=True)
class PartWholeAssertion(SemanticAssertion):
    part_slot: str
    whole_slot: str


@dataclass(frozen=True)
class QuantitySumAssertion(SemanticAssertion):
    addend_slots: tuple[str, ...]
    whole_slot: str | None = None


@dataclass(frozen=True)
class QuantityRatioAssertion(SemanticAssertion):
    numerator_slot: str
    denominator_slot: str


@dataclass(frozen=True)
class ChangeDirectionAssertion(SemanticAssertion):
    before_slot: str
    after_slot: str
    direction: ChangeDirection
    requested_direction: ChangeDirection | None = None
    magnitude_requested: bool = False
    waypoint_slots: tuple[str, ...] = ()
    leg_directions: tuple[ChangeDirection, ...] = ()
    measure: ChangeMeasure = ChangeMeasure.NET
    is_delta_sequence: bool = False
    final_value_requested: bool = False


@dataclass(frozen=True)
class InputSemantics:
    assertions: tuple[SemanticAssertion, ...] = ()
    selected_slot_ids: tuple[str, ...] = ()
    excluded_slot_ids: tuple[str, ...] = ()
    difference_requested: bool = False
    resolution_evidence: tuple[str, ...] = ()
    premise_assertions: tuple[SemanticAssertion, ...] = ()
    role_binding_state: str = "unknown"
    declaration_slot_ids: tuple[str, ...] = ()


class SemanticSpecies(str, Enum):
    MULTI_SUM = "multi_sum"
    CHANGE_NET = "change_net"
    CHANGE_CUMULATIVE = "change_cumulative"
    PART_WHOLE = "partwhole"
    RATIO = "ratio"
    DIFFERENCE = "difference"


@dataclass(frozen=True)
class SemanticRoute:
    species: SemanticSpecies
    path: tuple[str, ...]


class SemanticDispatchTree:
    """Routes semantic species by ownership, not by handler registration order."""

    _HANDLERS = {
        SemanticSpecies.MULTI_SUM: "builtin.multi_sum",
        SemanticSpecies.CHANGE_NET: "builtin.change_net",
        SemanticSpecies.CHANGE_CUMULATIVE: "builtin.change_cumulative",
        SemanticSpecies.PART_WHOLE: "builtin.partwhole",
        SemanticSpecies.RATIO: "builtin.ratio",
        SemanticSpecies.DIFFERENCE: "builtin.difference",
    }

    def route(self, semantics: InputSemantics) -> SemanticRoute | None:
        if len(semantics.assertions) != 1:
            return None
        assertion = semantics.assertions[0]
        if isinstance(assertion, QuantitySumAssertion):
            species = SemanticSpecies.MULTI_SUM
        elif isinstance(assertion, ChangeDirectionAssertion):
            species = (
                SemanticSpecies.CHANGE_CUMULATIVE
                if assertion.measure is ChangeMeasure.CUMULATIVE_DIRECTIONAL
                else SemanticSpecies.CHANGE_NET
            )
        elif isinstance(assertion, PartWholeAssertion):
            species = SemanticSpecies.PART_WHOLE
        elif isinstance(assertion, QuantityRatioAssertion):
            species = SemanticSpecies.RATIO
        elif isinstance(assertion, QuantityDifferenceAssertion) or (
            isinstance(assertion, QuantityComparisonAssertion)
            and semantics.difference_requested
        ):
            species = SemanticSpecies.DIFFERENCE
        else:
            return None
        return SemanticRoute(
            species,
            ("root", "numeric", species.value, self._HANDLERS[species]),
        )

    def topology_audit(self) -> dict[str, object]:
        children = {
            "root": ("numeric_species", "fallback"),
            "numeric_species": tuple(species.value for species in self._HANDLERS),
            **{
                species.value: ("approved_expansion", handler)
                for species, handler in self._HANDLERS.items()
            },
        }
        return {
            "root_branches": ("numeric_species", "fallback"),
            "numeric_species": tuple(species.value for species in self._HANDLERS),
            "species_handler_branches": {
                species.value: ("approved_expansion", handler)
                for species, handler in self._HANDLERS.items()
            },
            "max_branching_factor": max(len(branches) for branches in children.values()),
            "degraded_to_single_successor_chain": self.is_single_successor_chain(
                children
            ),
        }

    @staticmethod
    def is_single_successor_chain(
        children: Mapping[str, tuple[str, ...]],
    ) -> bool:
        internal_nodes = tuple(branches for branches in children.values() if branches)
        return bool(internal_nodes) and all(
            len(branches) == 1 for branches in internal_nodes
        )


SEMANTIC_DISPATCH_TREE = SemanticDispatchTree()


@dataclass(frozen=True)
class UnitConversionDeclaration:
    source_unit: str
    target_unit: str
    factor: Decimal | None
    status: str
    evidence: str
    start: int
    end: int


@dataclass(frozen=True)
class UnitNormalizationAudit:
    slot_id: str
    source_value: Decimal
    source_unit: str
    normalized_value: Decimal
    target_unit: str
    factor: Decimal
    source: str
    evidence: str


@dataclass(frozen=True)
class ComparisonOrderEvidence:
    left_slot: str
    asserted_relation: ComparisonRelation
    right_slot: str
    left_value: Decimal
    observed_order: QuantityOrder
    right_value: Decimal
    unit: str
    right_normalized_value: Decimal | None = None
    normalization: UnitNormalizationAudit | None = None


@dataclass(frozen=True)
class PremiseTruthReport:
    violation_type: str
    assertion: SemanticAssertion
    evidence: tuple[str, ...]
    comparison_order: ComparisonOrderEvidence | None = None

    def describe(self) -> str:
        if self.comparison_order is None:
            return "; ".join(self.evidence)
        comparison = self.comparison_order
        right_value = (
            comparison.right_value
            if comparison.right_normalized_value is None
            else comparison.right_normalized_value
        )
        description = (
            f"{comparison.left_slot} asserted "
            f"{comparison.asserted_relation.value} {comparison.right_slot}; "
            f"observed {comparison.left_value} {comparison.unit} "
            f"{comparison.observed_order.value} {right_value} {comparison.unit}"
        )
        if comparison.normalization is not None:
            description += f"; {comparison.normalization.evidence}"
        return description


class CaseState(str, Enum):
    OPEN = "open"
    CLOSED = "closed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class Response:
    outcome: Outcome
    message: str
    evidence: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    residue: str | None = None
    premise_reports: tuple[PremiseTruthReport, ...] = ()

    def render(self) -> str:
        if self.residue:
            return f"{self.message}（未处理：{self.residue}）"
        return self.message


@dataclass(frozen=True)
class InputConsistencyObservation:
    input_identity: str
    phase: str
    status: str
    value: str | None
    unit: str | None
    direction: str | None
    behavior: str
    message: str
    legitimately_updated: bool


@dataclass(frozen=True)
class Reference:
    entity: str
    turn: int
    domain: str


@dataclass(frozen=True)
class QuantitativeFact:
    aliases: tuple[str, ...]
    slot_id: str
    value: Decimal
    unit: str
    feature: str
    turn: int
    source_text: str
    unit_conversions: tuple[UnitConversionDeclaration, ...] = ()
    supersedes_turn: int | None = None
    measure_label: str | None = None
    timepoint_rank: int | None = None
    explicit_update: bool = False


@dataclass(frozen=True)
class QuantityTopicContext:
    entity: str
    measure_label: str
    feature: str
    unit: str
    source_turn: int
    unit_conversions: tuple[UnitConversionDeclaration, ...] = ()


@dataclass(frozen=True)
class PendingQuantityClarification:
    question: str
    measure_key: str
    candidates: tuple[str, ...]
    created_turn: int


@dataclass(frozen=True)
class PendingQuantityClarificationClosure:
    question: str
    measure_key: str
    candidates: tuple[str, ...]
    created_turn: int
    closed_turn: int
    reason: str


@dataclass
class Pending:
    topic: str
    question: str
    bound: dict[str, str] = field(default_factory=dict)
    missing: tuple[str, ...] = ()


@dataclass(frozen=True)
class BoundFact:
    value: str
    explicit: bool
    source: str


@dataclass(frozen=True)
class DeadEdge:
    value: str
    first_turn: int


@dataclass
class CaseCard:
    case_id: str
    original_question: str
    bound_slots: dict[str, BoundFact]
    missing_slots: list[str]
    tried: tuple[str, ...]
    state: CaseState = CaseState.OPEN
    dead_edges: list[DeadEdge] = field(default_factory=list)
    result: str | None = None


@dataclass(frozen=True)
class Receipt:
    changed: bool
    message: str


class CaseStore:
    """Stores only explicitly promoted, unresolved cases across sessions."""

    def __init__(self) -> None:
        self.cards: dict[str, CaseCard] = {}

    def promote(
        self,
        case_id: str,
        original_question: str | None,
        bound_slots: Mapping[str, BoundFact],
        missing_slots: Iterable[str],
        tried: Iterable[str] | None,
    ) -> CaseCard:
        missing = list(missing_slots)
        if not original_question or not original_question.strip():
            raise ValueError("case promotion requires the original question")
        if not missing:
            raise ValueError("case promotion requires at least one missing slot")
        if tried is None:
            raise ValueError("case promotion requires an honest tried-path record")
        if case_id in self.cards:
            raise ValueError(f"case already exists: {case_id}")
        if any(not fact.explicit for fact in bound_slots.values()):
            raise ValueError("inferred or contextual facts cannot be attached to a case")
        card = CaseCard(
            case_id=case_id,
            original_question=original_question,
            bound_slots=dict(bound_slots),
            missing_slots=missing,
            tried=tuple(tried),
        )
        self.cards[case_id] = card
        return card

    def attach_fact(self, case_id: str, slot: str, fact: BoundFact) -> CaseCard:
        card = self._open_case(case_id)
        if not fact.explicit:
            raise ValueError("only user-named facts may be attached")
        if slot not in card.missing_slots:
            raise ValueError(f"slot is not missing: {slot}")
        if any(edge.value == fact.value for edge in card.dead_edges):
            raise ValueError("a rejected value is a dead edge and cannot be attached")
        card.bound_slots[slot] = fact
        card.missing_slots.remove(slot)
        return card

    def record_dead_edge(self, case_id: str, value: str, turn: int) -> DeadEdge:
        card = self._open_case(case_id)
        existing = next((edge for edge in card.dead_edges if edge.value == value), None)
        if existing:
            return existing
        edge = DeadEdge(value, turn)
        card.dead_edges.append(edge)
        return edge

    def resurrect(
        self, case_id: str, explicitly_requested: bool, active_pending: bool = False
    ) -> CaseCard:
        card = self.cards[case_id]
        if not explicitly_requested:
            raise ValueError("case resurrection requires an explicit user request")
        if card.state is not CaseState.OPEN:
            raise ValueError(f"case is {card.state.value} and cannot be resurrected")
        if active_pending:
            raise ValueError("resurrection conflicts with an active pending item")
        return card

    def close(self, case_id: str, result: str | None) -> Receipt:
        card = self.cards[case_id]
        if card.state is not CaseState.OPEN:
            return Receipt(False, f"state unchanged: case is {card.state.value}")
        if card.missing_slots:
            return Receipt(False, f"cannot close; missing slots: {', '.join(card.missing_slots)}")
        if not result:
            return Receipt(False, "cannot close; result is missing")
        card.state = CaseState.CLOSED
        card.result = result
        return Receipt(True, f"closed {case_id}; result recorded: {result}")

    def cancel(self, case_id: str) -> Receipt:
        card = self.cards[case_id]
        if card.state is not CaseState.OPEN:
            return Receipt(False, f"state unchanged: case is {card.state.value}")
        card.state = CaseState.CANCELLED
        return Receipt(True, f"cancelled {case_id}")

    def _open_case(self, case_id: str) -> CaseCard:
        card = self.cards[case_id]
        if card.state is not CaseState.OPEN:
            raise ValueError(f"case is {card.state.value}")
        return card


class SharedMemory:
    """Cross-session state: confirmed facts, review proposals, and open case cards."""

    def __init__(self, include_seed_relations: bool = True) -> None:
        self.preferences: dict[str, str] = {}
        self.confirmed_conventions: dict[str, str] = {}
        self.pending_conventions: dict[str, str] = {}
        self.pending_preferences: list[tuple[str, str]] = []
        self.cases = CaseStore()
        self.shadow = ShadowLog()
        self.input_consistency_observations: list[
            InputConsistencyObservation
        ] = []
        self.seed_library = SeedLibrary(
            shadow_log=self.shadow,
            include_seed_relations=include_seed_relations,
        )

    def input_consistency_self_audit(self) -> dict[str, object]:
        grouped: dict[str, list[InputConsistencyObservation]] = {}
        for observation in self.input_consistency_observations:
            grouped.setdefault(observation.input_identity, []).append(observation)
        duplicate_groups = {
            identity: records
            for identity, records in grouped.items()
            if len(records) > 1
        }
        same_phase_groups = sum(
            any(
                sum(record.phase == phase for record in records) > 1
                for phase in {record.phase for record in records}
            )
            for records in duplicate_groups.values()
        )
        cross_phase_groups = sum(
            len({record.phase for record in records}) > 1
            for records in duplicate_groups.values()
        )
        consistent: list[dict[str, object]] = []
        inconsistent: list[dict[str, object]] = []
        for identity, records in duplicate_groups.items():
            comparable_records = [
                record for record in records if not record.legitimately_updated
            ]
            if len(comparable_records) < 2:
                continue
            fields = {
                "value": {record.value for record in comparable_records},
                "unit": {record.unit for record in comparable_records},
                "direction": {record.direction for record in comparable_records},
                "status": {record.status for record in comparable_records},
                "behavior": {record.behavior for record in comparable_records},
            }
            mismatch_reasons = tuple(
                name for name, values in fields.items() if len(values) > 1
            )
            ledger = consistent if not mismatch_reasons else inconsistent
            ledger.append(
                {
                    "input_identity": identity,
                    "observation_count": len(comparable_records),
                    "phase_counts": {
                        phase: sum(
                            record.phase == phase for record in comparable_records
                        )
                        for phase in sorted(
                            {record.phase for record in comparable_records}
                        )
                    },
                    "field_variant_counts": {
                        name: len(values) for name, values in fields.items()
                    },
                    "field_values": {
                        name: tuple(
                            sorted(
                                values,
                                key=lambda value: (
                                    value is not None,
                                    value or "",
                                ),
                            )
                        )
                        for name, values in fields.items()
                    },
                    "structural_mismatch_reasons": mismatch_reasons,
                }
            )
        updated_groups: dict[tuple[str, str], list[InputConsistencyObservation]] = {}
        for observation in self.input_consistency_observations:
            if observation.legitimately_updated:
                updated_groups.setdefault(
                    (observation.input_identity, observation.phase), []
                ).append(observation)
        updated = tuple(
            {
                "input_identity": identity,
                "phase": phase,
                "observation_count": len(records),
                "status_variant_count": len({record.status for record in records}),
                "field_values": {
                    name: tuple(
                        sorted(
                            {getattr(record, name) for record in records},
                            key=lambda value: (value is not None, value or ""),
                        )
                    )
                    for name in (
                        "value",
                        "unit",
                        "direction",
                        "status",
                        "behavior",
                    )
                },
            }
            for (identity, phase), records in sorted(updated_groups.items())
        )
        return {
            "identity_method": (
                "NFKC + casefold + whitespace/punctuation removal, "
                "then SHA-256; identity is for duplicate grouping only"
            ),
            "observation_count": len(self.input_consistency_observations),
            "same_phase_duplicate_group_count": same_phase_groups,
            "cross_phase_duplicate_group_count": cross_phase_groups,
            "consistent": tuple(consistent),
            "inconsistent": tuple(inconsistent),
            "legitimately_updated": updated,
        }

    def propose_preference(self, name: str, value: str) -> str:
        self.pending_preferences.append((name, value))
        return f"Confirm saving preference {name}={value}?"

    def confirm_preference(self, reply: str) -> Response:
        if len(self.pending_preferences) != 1:
            return Response(
                Outcome.NEED_INPUT,
                "A preference cannot be confirmed without exactly one pending question.",
                missing=("preference choice",),
            )
        if reply.strip().lower() not in {"yes", "y", "嗯", "好", "是", "确认"}:
            return Response(Outcome.NO_EVIDENCE, "Preference was not confirmed.")
        name, value = self.pending_preferences.pop()
        self.preferences[name] = value
        return Response(Outcome.ANSWERED, f"Confirmed preference {name}={value}.")

    def propose_convention(self, name: str, value: str) -> None:
        self.pending_conventions[name] = value

    def use_convention(self, name: str) -> Response:
        if (
            name in self.confirmed_conventions
            and name in self.pending_conventions
            and self.confirmed_conventions[name] != self.pending_conventions[name]
        ):
            return Response(
                Outcome.NEED_INPUT,
                f"Convention conflict for {name}: confirmed="
                f"{self.confirmed_conventions[name]}, pending={self.pending_conventions[name]}.",
                missing=("explicit conflict resolution",),
            )
        if name in self.confirmed_conventions:
            return Response(
                Outcome.ANSWERED,
                f"{name}={self.confirmed_conventions[name]}",
                evidence=("confirmed convention",),
            )
        if name in self.pending_conventions:
            return Response(
                Outcome.NEED_INPUT,
                f"{name} is an unreviewed convention; confirm before use.",
                missing=("explicit confirmation",),
            )
        return Response(Outcome.NO_EVIDENCE, f"No convention recorded for {name}.")

    def approve_convention(self, name: str, reviewer: str) -> Receipt:
        if not reviewer.strip():
            raise ValueError("approval requires a named reviewer")
        if name not in self.pending_conventions:
            return Receipt(False, f"no pending convention: {name}")
        if (
            name in self.confirmed_conventions
            and self.confirmed_conventions[name] != self.pending_conventions[name]
        ):
            raise ValueError("conflicting conventions require explicit adjudication")
        value = self.pending_conventions.pop(name)
        self.confirmed_conventions[name] = value
        return Receipt(True, f"{reviewer} approved {name}={value}")

    def resolve_convention_conflict(self, name: str, keep: str) -> Receipt:
        if keep not in {"confirmed", "pending"}:
            raise ValueError("choose either the confirmed or pending value explicitly")
        if name not in self.confirmed_conventions or name not in self.pending_conventions:
            return Receipt(False, f"no convention conflict for {name}")
        if self.confirmed_conventions[name] == self.pending_conventions[name]:
            return Receipt(False, f"state unchanged: {name} values already agree")
        if keep == "confirmed":
            self.pending_conventions.pop(name)
            return Receipt(True, f"kept confirmed {name}={self.confirmed_conventions[name]}")
        value = self.pending_conventions.pop(name)
        self.confirmed_conventions[name] = value
        return Receipt(True, f"explicitly replaced {name} with {value}")


@dataclass(frozen=True)
class ReplaySource(str, Enum):
    FROZEN = "frozen"
    SHADOW_NEGATIVE_WITNESS = "shadow_negative_witness"
    REGRESSION_CORRECTION = "regression_correction"


@dataclass(frozen=True)
class ReplayCase:
    input: str
    expected: str
    source: ReplaySource = ReplaySource.FROZEN


@dataclass(frozen=True)
class DatasetVersion:
    version: int
    rules: tuple[str, ...]
    parent_version: int | None
    fingerprint: str

    @classmethod
    def create(
        cls, version: int, rules: Iterable[str], parent_version: int | None
    ) -> DatasetVersion:
        frozen_rules = tuple(rules)
        serialized = json.dumps(frozen_rules, ensure_ascii=False, separators=(",", ":"))
        fingerprint = sha256(serialized.encode("utf-8")).hexdigest()
        return cls(version, frozen_rules, parent_version, fingerprint)


@dataclass(frozen=True)
class RuleProposal:
    proposal_id: int
    rule: str
    replay_cases: tuple[ReplayCase, ...]
    source: str


class ShadowStatus(str, Enum):
    OPEN = "open"
    CLUSTERED = "clustered"
    CLAIMED = "claimed"
    RESOLVED = "resolved"
    WONTFIX = "wontfix"


class ShadowTrack(str, Enum):
    OPEN = "open"
    REGRESSION = "regression"
    CONTRADICTION = "contradiction"


class EvidenceLevel(str, Enum):
    BARE_CHALLENGE = "bare_challenge"
    CORRECT_VALUE = "correct_value"
    COUNTEREXAMPLE = "counterexample"
    INPUT_CONTRADICTION = "input_contradiction"
    INTERNAL_INCONSISTENCY = "internal_inconsistency"
    CROSS_REVISION_CONFLICT = "cross_revision_conflict"


class ShadowActor(str, Enum):
    USER = "user"
    GENERATOR = "generator"
    APPROVER = "approver"
    FALSIFICATION = "falsification"
    AUTOMATION = "automation"


class RuleStatus(str, Enum):
    ACTIVE = "active"
    CHALLENGED = "challenged"
    DISABLED_BUT_VISIBLE = "disabled_but_visible"


class RuleLifecycleStatus(str, Enum):
    CANDIDATE = "candidate"
    APPROVED = "approved"
    PROVISIONALLY_APPROVED = "provisionally_approved"
    UNDER_REVIEW = "under_review"
    REVISED = "revised"
    REVOKED = "revoked"
    QUARANTINED = "quarantined"
    SUPERSEDED = "superseded"


@dataclass(frozen=True)
class RuleLifecycleEvent:
    event_id: int
    timestamp: str
    proposal_id: int
    rule_id: str
    from_status: RuleLifecycleStatus | None
    to_status: RuleLifecycleStatus
    trigger_witness_ids: tuple[int, ...]
    review_scope: str
    matrix_evidence: tuple[str, ...]
    decision_reason: str
    effective_at: str
    reviewer: str
    affected_answer_ids: tuple[int, ...] = ()
    boundary_diff: str | None = None


@dataclass(frozen=True)
class ShadowTransition:
    timestamp: str
    actor: ShadowActor
    actor_name: str
    from_status: ShadowStatus | None
    to_status: ShadowStatus
    detail: str


@dataclass(frozen=True)
class ShadowReviewTrigger:
    review_id: int
    timestamp: str
    triggered_by: str
    rules_version: int
    reason: str


@dataclass(frozen=True)
class ShadowReplayRecord:
    review_id: int
    issue_id: int
    rules_version: int
    timestamp: str
    track: ShadowTrack
    outcome: str
    answer: str | None
    detail: str


@dataclass(frozen=True)
class ShadowReviewProgress:
    review_id: int
    rules_version: int
    triggered_by: str
    total: int
    processed: int
    complete: bool

    @property
    def remaining(self) -> int:
        return self.total - self.processed


@dataclass(frozen=True)
class PipelineExecutionRecord:
    timestamp: str
    task_type: str
    issue_id: int


@dataclass(frozen=True)
class ShadowIssue:
    issue_id: int
    original_text: str
    failure_point: str
    track: ShadowTrack
    status: ShadowStatus
    transitions: tuple[ShadowTransition, ...]
    related_rule: str | None = None
    rebuttal_text: str | None = None
    reporter_signature: str | None = None
    evidence_level: EvidenceLevel | None = None
    detection_source: str | None = None
    evidence_detail: str | None = None


@dataclass(frozen=True)
class RuleStatusTransition:
    timestamp: str
    actor: ShadowActor
    actor_name: str
    from_status: RuleStatus | None
    to_status: RuleStatus
    issue_id: int | None = None


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class ShadowEvent:
    original_text: str
    failure_point: str
    issue_id: int | None = None
    track: ShadowTrack = ShadowTrack.OPEN


def _candidate_attachment_address(
    signature: str,
    witnesses: tuple[ShadowEvent, ...],
) -> str:
    witness_ids = tuple(
        str(event.issue_id)
        if event.issue_id is not None
        else sha256(event.original_text.encode("utf-8")).hexdigest()
        for event in witnesses
    )
    payload = "\0".join((signature, *witness_ids))
    return f"shadow-candidate:{sha256(payload.encode('utf-8')).hexdigest()}"


@dataclass(frozen=True)
class ShadowCluster:
    signature: str
    events: tuple[ShadowEvent, ...]
    shape_class: str
    eligible_for_proposal: bool
    source_log: ShadowLog | None = field(default=None, compare=False, repr=False)
    template_signature: str | None = None

    @property
    def frequency(self) -> int:
        return len(self.events)

    @property
    def candidate_address(self) -> str:
        return _candidate_attachment_address(self.signature, self.events)


class ProposalLineage(str, Enum):
    GENERATED_NOT_SIGNED = "generated_not_signed"
    NAMED_APPROVAL = "named_approval"


class CandidateInputShape(str, Enum):
    VELOCITY_TIME_TO_DISTANCE = "velocity_time_to_distance"
    DISTANCE_TIME_TO_SPEED = "distance_time_to_speed"
    MASS_ACCELERATION_TO_FORCE = "mass_acceleration_to_force"
    FORCE_DISTANCE_TO_WORK = "force_distance_to_work"
    VOLTAGE_CURRENT_TO_POWER = "voltage_current_to_power"
    FORCE_MASS_TO_ACCELERATION = "force_mass_to_acceleration"
    WORK_TIME_TO_POWER = "work_time_to_power"
    VOLTAGE_RESISTANCE_TO_CURRENT = "voltage_resistance_to_current"
    ABSTRACT_RELATION = "abstract_relation"


class CandidateOperation(str, Enum):
    MULTIPLY = "multiply"
    DIVIDE = "divide"
    ADD = "add"
    SUBTRACT = "subtract"
    ABSOLUTE_DIFFERENCE = "absolute_difference"


class OperandBindingPolicy(str, Enum):
    ORDERED = "ordered"
    UNORDERED = "unordered"


ABSTRACT_ARITHMETIC_OPERATIONS = (
    CandidateOperation.MULTIPLY,
    CandidateOperation.DIVIDE,
    CandidateOperation.ADD,
    CandidateOperation.SUBTRACT,
    CandidateOperation.ABSOLUTE_DIFFERENCE,
)
ABSTRACT_OPERATOR_SCALE_POLICY = "enumerate_all_operator_scale_pairs"
ABSTRACT_OPERATOR_SCALE_REASONING = (
    "Every configured arithmetic operator is paired with every configured scale. "
    "Compatibility is not inferred from shape alone, so every pair remains an "
    "unresolved hypothesis for explicit oracle review. Absolute difference is "
    "symmetric and therefore uses one canonical unordered operand binding rather "
    "than duplicating the swapped binding; this removes semantic duplicates, not "
    "the binding review itself."
)


class CandidateStrategy(str, Enum):
    AGGRESSIVE = "aggressive"
    CONSERVATIVE = "conservative"


@dataclass(frozen=True)
class CandidateTemplate:
    signature: str
    rule_id: str
    formula: str
    input_shape: CandidateInputShape
    operation: CandidateOperation
    input_pattern: re.Pattern[str]
    left_field: str
    right_field: str
    output_label: str
    output_unit: str


@dataclass(frozen=True)
class HypothesisReplay:
    input: str
    predicted_output: str | None
    uncertainty: str = "unverified"


class HypothesisUncertainty(str, Enum):
    UNRESOLVED = "unresolved"
    ORACLE_SELECTED_UNVERIFIED = "oracle_selected_unverified"


class OracleEvidenceAssessment(str, Enum):
    SUPPORTS = "supports"
    NOT_SELECTED = "not_selected"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True)
class OracleEvidenceReview:
    hypothesis_id: str
    witness_issue_id: int
    witness_text: str
    matrix_row_id: str
    text_cues: tuple[str, ...]
    reviewed_dimensions: tuple[str, ...]
    surface_role_order: tuple[str, ...]
    assessment: OracleEvidenceAssessment
    rationale: str
    binding_policy: OperandBindingPolicy = OperandBindingPolicy.ORDERED


@dataclass(frozen=True)
class ArithmeticHypothesis:
    hypothesis_id: str
    signature: str
    left_slot: str
    right_slot: str
    operation: CandidateOperation
    scale: Decimal
    formula: str
    uncertainty: HypothesisUncertainty
    evidence: tuple[str, ...]
    replay_examples: tuple[HypothesisReplay, ...] = ()
    left_role_markers: tuple[str, ...] = ()
    right_role_markers: tuple[str, ...] = ()
    binding_policy: OperandBindingPolicy = OperandBindingPolicy.ORDERED
    operand_slots: tuple[str, ...] = ()


@dataclass(frozen=True)
class CandidateRuleSpec:
    rule_id: str
    formula: str
    input_shape: CandidateInputShape = CandidateInputShape.VELOCITY_TIME_TO_DISTANCE
    operation: CandidateOperation = CandidateOperation.MULTIPLY
    hypothesis: ArithmeticHypothesis | None = None

    def evaluate(self, text: str) -> str | None:
        if self.hypothesis is not None:
            return _evaluate_arithmetic_hypothesis(self.hypothesis, text)
        template = CANDIDATE_TEMPLATES_BY_SHAPE.get(self.input_shape)
        if template is None:
            return None
        match = template.input_pattern.fullmatch(text.strip())
        if match is None:
            return None
        left = Decimal(match.group(template.left_field))
        right = Decimal(match.group(template.right_field))
        if self.operation is CandidateOperation.MULTIPLY:
            value = left * right
        elif right == 0:
            return None
        else:
            value = left / right
        rendered = "0" if not value else format(value.normalize(), "f")
        return f"{template.output_label}={rendered} {template.output_unit}"

    def evaluate_with_evidence(
        self, text: str
    ) -> tuple[str | None, tuple[str, ...]]:
        if self.hypothesis is None:
            template = CANDIDATE_TEMPLATES_BY_SHAPE.get(self.input_shape)
            if template is None:
                return None, ()
            match = template.input_pattern.fullmatch(text.strip())
            if match is None:
                return None, ()
            answer = self.evaluate(text)
            if answer is None:
                return None, ()
            return answer, (
                "source_binding: current-input typed-template; "
                f"signature={template.signature}; "
                f"{template.left_field}={match.group(template.left_field)}; "
                f"{template.right_field}={match.group(template.right_field)}",
            )
        evidence: list[str] = []
        answer = _evaluate_arithmetic_hypothesis(
            self.hypothesis,
            text,
            evidence_sink=evidence,
        )
        return answer, tuple(evidence)


@dataclass(frozen=True)
class SeedRelationRule:
    canonical_id: str
    output_slot: str
    left_slot: str
    right_slot: str
    operation: CandidateOperation
    formula: str

    @property
    def slots(self) -> tuple[str, str, str]:
        return (self.output_slot, self.left_slot, self.right_slot)

    def solve(
        self, target_slot: str, values: Mapping[str, Decimal]
    ) -> Decimal | None:
        if target_slot == self.output_slot:
            left = values.get(self.left_slot)
            right = values.get(self.right_slot)
            if left is None or right is None:
                return None
            if self.operation is CandidateOperation.MULTIPLY:
                return left * right
            return None if not right else left / right

        output = values.get(self.output_slot)
        if output is None:
            return None
        if target_slot == self.left_slot:
            other = values.get(self.right_slot)
            if other is None:
                return None
            if self.operation is CandidateOperation.MULTIPLY:
                return None if not other else output / other
            return output * other
        if target_slot == self.right_slot:
            other = values.get(self.left_slot)
            if other is None:
                return None
            if self.operation is CandidateOperation.MULTIPLY:
                return None if not other else output / other
            return None if not output else other / output
        return None


_SEED_SLOT_LABELS = {
    "speed": ("速度", "m/s"),
    "distance": ("路程", "m"),
    "time": ("时间", "s"),
    "force": ("合力", "N"),
    "mass": ("质量", "kg"),
    "acceleration": ("加速度", "m/s²"),
    "work": ("功", "J"),
    "power": ("功率", "W"),
    "density": ("密度", "kg/m³"),
    "volume": ("体积", "m³"),
    "pressure": ("压强", "Pa"),
    "pressure_force": ("压力", "N"),
    "area": ("受力面积", "m²"),
    "voltage": ("电压", "V"),
    "current": ("电流", "A"),
    "resistance": ("电阻", "Ω"),
    "electric_power": ("电功率", "W"),
    "charge": ("电荷量", "C"),
    "torque": ("力矩", "N·m"),
    "lever_arm": ("力臂", "m"),
    "weight": ("重力", "N"),
    "gravity_acceleration": ("重力加速度", "m/s²"),
}

SEED_RELATION_RULES = (
    SeedRelationRule(
        "kinematics.speed", "speed", "distance", "time",
        CandidateOperation.DIVIDE, "v=s/t",
    ),
    SeedRelationRule(
        "kinematics.distance", "distance", "speed", "time",
        CandidateOperation.MULTIPLY, "s=v*t",
    ),
    SeedRelationRule(
        "dynamics.force", "force", "mass", "acceleration",
        CandidateOperation.MULTIPLY, "F=m*a",
    ),
    SeedRelationRule(
        "dynamics.acceleration", "acceleration", "force", "mass",
        CandidateOperation.DIVIDE, "a=F/m",
    ),
    SeedRelationRule(
        "mechanics.work", "work", "force", "distance",
        CandidateOperation.MULTIPLY, "W=F*d",
    ),
    SeedRelationRule(
        "mechanics.power", "power", "work", "time",
        CandidateOperation.DIVIDE, "P=W/t",
    ),
    SeedRelationRule(
        "density", "density", "mass", "volume",
        CandidateOperation.DIVIDE, "rho=m/V",
    ),
    SeedRelationRule(
        "pressure", "pressure", "pressure_force", "area",
        CandidateOperation.DIVIDE, "p=F/S",
    ),
    SeedRelationRule(
        "circuits.voltage", "voltage", "current", "resistance",
        CandidateOperation.MULTIPLY, "U=I*R",
    ),
    SeedRelationRule(
        "circuits.power", "electric_power", "voltage", "current",
        CandidateOperation.MULTIPLY, "P=U*I",
    ),
    SeedRelationRule(
        "circuits.current", "current", "charge", "time",
        CandidateOperation.DIVIDE, "I=Q/t",
    ),
    SeedRelationRule(
        "mechanics.torque", "torque", "force", "lever_arm",
        CandidateOperation.MULTIPLY, "M=F*L",
    ),
    SeedRelationRule(
        "gravity.weight", "weight", "mass", "gravity_acceleration",
        CandidateOperation.MULTIPLY, "G=m*g",
    ),
)


@dataclass(frozen=True)
class GeneratedNotSignedProposal:
    proposal_id: int
    signature: str
    rule: CandidateRuleSpec
    replay_cases: tuple[ReplayCase, ...]
    shadow_witnesses: tuple[ShadowEvent, ...]
    source_log: ShadowLog | None = field(default=None, compare=False, repr=False)
    lineage: ProposalLineage = ProposalLineage.GENERATED_NOT_SIGNED

    @property
    def candidate_address(self) -> str:
        return _candidate_attachment_address(self.signature, self.shadow_witnesses)


class HypothesisDecision(str, Enum):
    SELECT = "select"
    REJECT_ALL = "reject_all"
    REQUEST_EVIDENCE = "request_evidence"


@dataclass(frozen=True)
class GeneratedHypothesisSpaceProposal:
    proposal_id: int
    signature: str
    hypotheses: tuple[ArithmeticHypothesis, ...]
    shadow_witnesses: tuple[ShadowEvent, ...]
    source_log: ShadowLog | None = field(default=None, compare=False, repr=False)
    lineage: ProposalLineage = ProposalLineage.GENERATED_NOT_SIGNED
    enumerated_operations: tuple[CandidateOperation, ...] = ()
    enumerated_scales: tuple[Decimal, ...] = ()
    enumerated_binding_policies: tuple[OperandBindingPolicy, ...] = ()
    operator_scale_policy: str = ABSTRACT_OPERATOR_SCALE_POLICY
    operator_scale_reasoning: str = ABSTRACT_OPERATOR_SCALE_REASONING

    @property
    def candidate_address(self) -> str:
        return _candidate_attachment_address(self.signature, self.shadow_witnesses)


@dataclass(frozen=True)
class HypothesisDecisionAudit:
    proposal_id: int
    space_size: int
    decision: HypothesisDecision
    selected_hypothesis_id: str | None
    rejected_hypothesis_count: int
    reviewer: str
    evidence_request: str | None = None
    evidence_reviews: tuple[OracleEvidenceReview, ...] = ()
    reviewed_matrix_row_ids: tuple[str, ...] = ()
    left_role_markers: tuple[str, ...] = ()
    right_role_markers: tuple[str, ...] = ()
    reviewed_operation: CandidateOperation | None = None
    reviewed_scale: Decimal | None = None
    reviewed_left_slot: str | None = None
    reviewed_binding_policy: OperandBindingPolicy | None = None
    enumerated_operations: tuple[CandidateOperation, ...] = ()
    enumerated_scales: tuple[Decimal, ...] = ()
    enumerated_binding_policies: tuple[OperandBindingPolicy, ...] = ()
    operator_scale_policy: str = ABSTRACT_OPERATOR_SCALE_POLICY
    operator_scale_reasoning: str = ABSTRACT_OPERATOR_SCALE_REASONING
    approval_guard_version: str = APPROVAL_GUARD_VERSION
    approval_guard_predecessor: str = APPROVAL_GUARD_PREDECESSOR


@dataclass(frozen=True)
class RegressionRepairProposal:
    proposal_id: int
    rule_id: str
    issue_id: int
    replay_cases: tuple[ReplayCase, ...]
    reporter_signature: str
    created_at: str


@dataclass(frozen=True)
class DowngradeProposal:
    proposal_id: int
    rule_id: str
    issue_ids: tuple[int, ...]
    reporter_counts: tuple[tuple[str, int], ...]
    created_at: str


@dataclass(frozen=True)
class SignedRule:
    proposal_id: int
    rule: CandidateRuleSpec
    reviewer: str
    lineage: ProposalLineage = ProposalLineage.NAMED_APPROVAL
    origin_lineage: ProposalLineage = ProposalLineage.GENERATED_NOT_SIGNED
    status: RuleStatus = RuleStatus.ACTIVE
    status_history: tuple[RuleStatusTransition, ...] = ()


@dataclass(frozen=True)
class RuleRevisionRecord:
    timestamp: str
    reviewer: str
    input_shape: CandidateInputShape
    previous_proposal_id: int
    new_proposal_id: int
    previous_rule_id: str
    new_rule_id: str
    previous_formula: str
    new_formula: str


@dataclass(frozen=True)
class GeneratedAnswerRecord:
    answer_id: int
    original_text: str
    question_key: str
    answer: str
    rule: CandidateRuleSpec
    proposal_id: int
    answered_at: str
    provenance: tuple[str, ...] = ()


@dataclass(frozen=True)
class CandidateGenerationResult:
    proposal: GeneratedNotSignedProposal | GeneratedHypothesisSpaceProposal | None
    reason: str | None


_SHADOW_QUANTITIES = {
    "加速度": "L/T^2",
    "重力加速度": "L/T^2",
    "速度": "L/T",
    "时间": "T",
    "路程": "L",
    "距离": "L",
    "长度": "L",
    "质量": "M",
    "合力": "M*L/T^2",
    "力": "M*L/T^2",
    "压力": "M*L/T^2",
    "重力": "M*L/T^2",
    "力矩": "M*L^2/T^2",
    "温度": "temperature",
    "电流": "current",
    "电压": "voltage",
    "功率": "power",
    "电功率": "power",
    "功": "energy",
    "电阻": "resistance",
    "频率": "1/T",
    "面积": "L^2",
    "受力面积": "L^2",
    "体积": "L^3",
    "密度": "M/L^3",
    "压强": "pressure",
    "电荷量": "charge",
    "力臂": "L",
}
_SHADOW_UNITS = {
    "m/s^2": ("m/s²", "L/T^2"),
    "m/s²": ("m/s²", "L/T^2"),
    "m/s": ("m/s", "L/T"),
    "米每二次方秒": ("m/s²", "L/T^2"),
    "米每秒": ("m/s", "L/T"),
    "kg": ("kg", "M"),
    "千克": ("kg", "M"),
    "公斤": ("kg", "M"),
    "°C": ("°C", "temperature"),
    "℃": ("°C", "temperature"),
    "摄氏度": ("°C", "temperature"),
    "N": ("N", "M*L/T^2"),
    "牛": ("N", "M*L/T^2"),
    "Hz": ("Hz", "1/T"),
    "V": ("V", "voltage"),
    "伏": ("V", "voltage"),
    "W": ("W", "power"),
    "瓦": ("W", "power"),
    "J": ("J", "energy"),
    "焦耳": ("J", "energy"),
    "Ω": ("Ω", "resistance"),
    "欧姆": ("Ω", "resistance"),
    "A": ("A", "current"),
    "安培": ("A", "current"),
    "C": ("C", "charge"),
    "库仑": ("C", "charge"),
    "Pa": ("Pa", "pressure"),
    "m": ("m", "L"),
    "米": ("m", "L"),
    "s": ("s", "T"),
    "秒": ("s", "T"),
    "m²": ("m²", "L^2"),
    "m^2": ("m²", "L^2"),
    "平方米": ("m²", "L^2"),
    "m³": ("m³", "L^3"),
    "m^3": ("m³", "L^3"),
    "立方米": ("m³", "L^3"),
    "N·m": ("N·m", "M*L^2/T^2"),
}

_UNIT_SCALE_TO_BASE = {
    "m": ("L", "m", Decimal("1")),
    "米": ("L", "m", Decimal("1")),
    "cm": ("L", "m", Decimal("0.01")),
    "厘米": ("L", "m", Decimal("0.01")),
    "公分": ("L", "m", Decimal("0.01")),
    "mm": ("L", "m", Decimal("0.001")),
    "毫米": ("L", "m", Decimal("0.001")),
    "km": ("L", "m", Decimal("1000")),
    "千米": ("L", "m", Decimal("1000")),
    "公里": ("L", "m", Decimal("1000")),
    "kg": ("M", "kg", Decimal("1")),
    "千克": ("M", "kg", Decimal("1")),
    "公斤": ("M", "kg", Decimal("1")),
    "g": ("M", "kg", Decimal("0.001")),
    "克": ("M", "kg", Decimal("0.001")),
    "mg": ("M", "kg", Decimal("0.000001")),
    "毫克": ("M", "kg", Decimal("0.000001")),
    "吨": ("M", "kg", Decimal("1000")),
    "m³": ("L^3", "m³", Decimal("1")),
    "m^3": ("L^3", "m³", Decimal("1")),
    "立方米": ("L^3", "m³", Decimal("1")),
    "L": ("L^3", "m³", Decimal("0.001")),
    "l": ("L^3", "m³", Decimal("0.001")),
    "升": ("L^3", "m³", Decimal("0.001")),
    "mL": ("L^3", "m³", Decimal("0.000001")),
    "ml": ("L^3", "m³", Decimal("0.000001")),
    "毫升": ("L^3", "m³", Decimal("0.000001")),
    "s": ("T", "s", Decimal("1")),
    "秒": ("T", "s", Decimal("1")),
    "min": ("T", "s", Decimal("60")),
    "分钟": ("T", "s", Decimal("60")),
    "分": ("T", "s", Decimal("60")),
    "h": ("T", "s", Decimal("3600")),
    "小时": ("T", "s", Decimal("3600")),
}


def _unit_dimension(unit: str) -> str | None:
    definition = _UNIT_SCALE_TO_BASE.get(unit)
    if definition is not None:
        return definition[0]
    shadow_unit = _SHADOW_UNITS.get(unit)
    return shadow_unit[1] if shadow_unit is not None else None


def _builtin_conversion_factor(source_unit: str, target_unit: str) -> Decimal | None:
    source = _UNIT_SCALE_TO_BASE.get(source_unit)
    target = _UNIT_SCALE_TO_BASE.get(target_unit)
    if source is None or target is None or source[0] != target[0]:
        return None
    return source[2] / target[2]


_SHADOW_NUMBER = r"[+-]?\d+(?:\.\d+)?"
_TEXT_CONVERSION_UNIT_FORMS = tuple(
    sorted(_UNIT_SCALE_TO_BASE, key=len, reverse=True)
)
_TEXT_CONVERSION_UNIT_PATTERN = "|".join(
    re.escape(unit) for unit in _TEXT_CONVERSION_UNIT_FORMS
)
_TEXT_CONVERSION_PATTERN = re.compile(
    rf"(?P<left_value>{_SHADOW_NUMBER})\s*"
    rf"(?P<left_unit>{_TEXT_CONVERSION_UNIT_PATTERN})\s*"
    rf"(?:=|等于|相当于|折合|换算为|换算成)\s*"
    rf"(?P<right_value>{_SHADOW_NUMBER})\s*"
    rf"(?P<right_unit>{_TEXT_CONVERSION_UNIT_PATTERN})"
)


def _extract_text_unit_conversions(
    text: str,
) -> tuple[UnitConversionDeclaration, ...]:
    declarations = []
    for match in _TEXT_CONVERSION_PATTERN.finditer(text):
        source_unit = match.group("left_unit")
        target_unit = match.group("right_unit")
        source_value = Decimal(match.group("left_value"))
        target_value = Decimal(match.group("right_value"))
        evidence = match.group(0)
        factor = (
            target_value / source_value
            if source_value != 0
            else None
        )
        status = "valid"
        if factor is None or factor <= 0:
            status = "invalid_rate"
        elif _unit_dimension(source_unit) != _unit_dimension(target_unit):
            status = "incompatible_dimensions"
        else:
            builtin_factor = _builtin_conversion_factor(
                source_unit,
                target_unit,
            )
            if builtin_factor is not None and factor != builtin_factor:
                status = "conflicts_with_builtin"
        declarations.append(
            UnitConversionDeclaration(
                source_unit=source_unit,
                target_unit=target_unit,
                factor=factor,
                status=status,
                evidence=evidence,
                start=match.start(),
                end=match.end(),
            )
        )
    return tuple(declarations)


def _conversion_resolution(
    source_unit: str,
    target_unit: str,
    declarations: tuple[UnitConversionDeclaration, ...] = (),
) -> tuple[Decimal | None, str, str | None, str | None]:
    if source_unit == target_unit:
        return Decimal("1"), "identity", None, "no conversion required"

    matching = tuple(
        declaration
        for declaration in declarations
        if {
            declaration.source_unit,
            declaration.target_unit,
        }
        == {source_unit, target_unit}
    )
    if matching:
        if any(declaration.status != "valid" for declaration in matching):
            return (
                None,
                "text",
                "explicit conversion is invalid or conflicts with the unit library",
                "; ".join(declaration.evidence for declaration in matching),
            )
        factors = {
            declaration.factor
            if declaration.source_unit == source_unit
            else Decimal("1") / declaration.factor
            for declaration in matching
            if declaration.factor is not None
        }
        if len(factors) != 1:
            return (
                None,
                "text",
                "explicit conversion statements conflict",
                "; ".join(declaration.evidence for declaration in matching),
            )
        factor = next(iter(factors))
        return (
            factor,
            "text",
            None,
            (
                f"text conversion {source_unit}->{target_unit} "
                f"factor={factor}; "
                + "; ".join(declaration.evidence for declaration in matching)
            ),
        )

    builtin_factor = _builtin_conversion_factor(source_unit, target_unit)
    if builtin_factor is not None:
        return (
            builtin_factor,
            "built_in",
            None,
            f"built-in unit registry {source_unit}->{target_unit} factor={builtin_factor}",
        )
    if _unit_dimension(source_unit) != _unit_dimension(target_unit):
        return (
            None,
            "none",
            "units have incompatible or unknown dimensions",
            None,
        )
    return (
        None,
        "none",
        "no conversion rate is available for this unit pair",
        None,
    )


def _assertion_unit_pairs(
    assertion: SemanticAssertion,
) -> tuple[tuple[str, str], ...]:
    if isinstance(assertion, QuantityComparisonAssertion):
        return ((assertion.right_slot, assertion.left_slot),)
    if isinstance(assertion, QuantityDifferenceAssertion):
        return ((assertion.right_slot, assertion.left_slot),)
    if isinstance(assertion, PartWholeAssertion):
        return ((assertion.part_slot, assertion.whole_slot),)
    if isinstance(assertion, ChangeDirectionAssertion):
        path = assertion.waypoint_slots or (
            assertion.before_slot,
            assertion.after_slot,
        )
        return tuple(
            (after_slot, before_slot)
            for before_slot, after_slot in zip(path, path[1:])
        )
    if isinstance(assertion, QuantityRatioAssertion):
        return ((assertion.numerator_slot, assertion.denominator_slot),)
    if isinstance(assertion, QuantitySumAssertion):
        pairs = []
        if len(assertion.addend_slots) > 1:
            first = assertion.addend_slots[0]
            pairs.extend(
                (slot_id, first)
                for slot_id in assertion.addend_slots[1:]
            )
        if assertion.whole_slot is not None:
            pairs.extend(
                (slot_id, assertion.whole_slot)
                for slot_id in assertion.addend_slots
            )
        return tuple(pairs)
    return ()


def _unit_normalization_audits(
    semantics: InputSemantics,
    slots: tuple[AbstractNumericSlot, ...],
    declarations: tuple[UnitConversionDeclaration, ...],
) -> tuple[tuple[UnitNormalizationAudit, ...], tuple[str, ...]]:
    slots_by_id = {slot.slot_id: slot for slot in slots}
    audits = []
    issues = []
    assertions = list(semantics.premise_assertions)
    assertions.extend(
        assertion
        for assertion in semantics.assertions
        if assertion not in assertions
    )
    for assertion in assertions:
        for source_slot_id, target_slot_id in _assertion_unit_pairs(assertion):
            source_slot = slots_by_id.get(source_slot_id)
            target_slot = slots_by_id.get(target_slot_id)
            if source_slot is None or target_slot is None:
                raise ValueError(
                    "semantic assertion references missing slot: "
                    f"{source_slot_id if source_slot is None else target_slot_id}"
                )
            factor, source, error, evidence = _conversion_resolution(
                source_slot.unit,
                target_slot.unit,
                declarations,
            )
            if error is not None or factor is None:
                issues.append(
                    f"unit_incompatibility:{source_slot.unit}->"
                    f"{target_slot.unit}:{error}"
                )
                continue
            if source != "identity":
                audits.append(
                    UnitNormalizationAudit(
                        slot_id=source_slot.slot_id,
                        source_value=source_slot.value,
                        source_unit=source_slot.unit,
                        normalized_value=source_slot.value * factor,
                        target_unit=target_slot.unit,
                        factor=factor,
                        source=source,
                        evidence=evidence or "",
                    )
                )
    return tuple(audits), tuple(issues)


def _masked_conversion_text(
    text: str,
    declarations: tuple[UnitConversionDeclaration, ...],
) -> str:
    characters = list(text)
    for declaration in declarations:
        characters[declaration.start : declaration.end] = (
            " " * (declaration.end - declaration.start)
        )
    return "".join(characters)


_SHADOW_UNIT_PATTERN = "|".join(
    re.escape(unit) for unit in sorted(_SHADOW_UNITS, key=len, reverse=True)
)
_CORRECTION_VALUE = re.compile(
    rf"(?:应该是|应为|正确答案(?:是|为)?|正确值(?:是|为)?)\s*"
    rf"(?P<value>{_SHADOW_NUMBER})\s*(?P<unit>m/s²|m/s|kg|m|N|J|W|A|V)"
)
_RESULT_VALUE = re.compile(
    rf"=(?P<value>{_SHADOW_NUMBER})\s*(?P<unit>m/s²|m/s|kg|m|N|J|W|A|V)"
)
_COUNTEREXAMPLE_RATIO = re.compile(
    rf"(?:那|例如|比如)\s*(?P<distance>{_SHADOW_NUMBER})\s*/\s*"
    rf"(?P<time>{_SHADOW_NUMBER})\s*(?:呢)?"
)


def _candidate_input_pattern(
    left_label: str,
    left_field: str,
    left_unit: str,
    right_label: str,
    right_field: str,
    right_unit: str,
    output_label: str,
) -> re.Pattern[str]:
    separator = r"\s*[,，、]?\s*"
    return re.compile(
        rf"\s*{re.escape(left_label)}\s*(?P<{left_field}>{_SHADOW_NUMBER})"
        rf"\s*{re.escape(left_unit)}{separator}"
        rf"{re.escape(right_label)}\s*(?P<{right_field}>{_SHADOW_NUMBER})"
        rf"\s*{re.escape(right_unit)}{separator}"
        rf"求{re.escape(output_label)}[。.!！]?\s*"
    )


CANDIDATE_TEMPLATES = (
    CandidateTemplate(
        "<速度:L/T:m/s><时间:T:s>求路程",
        "kinematics.distance.v1",
        "路程=速度×时间",
        CandidateInputShape.VELOCITY_TIME_TO_DISTANCE,
        CandidateOperation.MULTIPLY,
        _candidate_input_pattern("速度", "speed", "m/s", "时间", "time", "s", "路程"),
        "speed",
        "time",
        "路程",
        "m",
    ),
    CandidateTemplate(
        "<路程:L:m><时间:T:s>求速度",
        "kinematics.speed.v1",
        "速度=路程÷时间",
        CandidateInputShape.DISTANCE_TIME_TO_SPEED,
        CandidateOperation.DIVIDE,
        _candidate_input_pattern("路程", "distance", "m", "时间", "time", "s", "速度"),
        "distance",
        "time",
        "速度",
        "m/s",
    ),
    CandidateTemplate(
        "<质量:M:kg><加速度:L/T^2:m/s²>求合力",
        "dynamics.force.v1",
        "合力=质量×加速度",
        CandidateInputShape.MASS_ACCELERATION_TO_FORCE,
        CandidateOperation.MULTIPLY,
        _candidate_input_pattern("质量", "mass", "kg", "加速度", "acceleration", "m/s²", "合力"),
        "mass",
        "acceleration",
        "合力",
        "N",
    ),
    CandidateTemplate(
        "<力:M*L/T^2:N><距离:L:m>求功",
        "mechanics.work.v1",
        "功=力×距离",
        CandidateInputShape.FORCE_DISTANCE_TO_WORK,
        CandidateOperation.MULTIPLY,
        _candidate_input_pattern("力", "force", "N", "距离", "distance", "m", "功"),
        "force",
        "distance",
        "功",
        "J",
    ),
    CandidateTemplate(
        "<电压:voltage:V><电流:current:A>求功率",
        "circuits.power.v1",
        "功率=电压×电流",
        CandidateInputShape.VOLTAGE_CURRENT_TO_POWER,
        CandidateOperation.MULTIPLY,
        _candidate_input_pattern("电压", "voltage", "V", "电流", "current", "A", "功率"),
        "voltage",
        "current",
        "功率",
        "W",
    ),
    CandidateTemplate(
        "<合力:M*L/T^2:N><质量:M:kg>求加速度",
        "dynamics.acceleration.v1",
        "加速度=合力÷质量",
        CandidateInputShape.FORCE_MASS_TO_ACCELERATION,
        CandidateOperation.DIVIDE,
        _candidate_input_pattern("合力", "force", "N", "质量", "mass", "kg", "加速度"),
        "force",
        "mass",
        "加速度",
        "m/s²",
    ),
    CandidateTemplate(
        "<功:energy:J><时间:T:s>求功率",
        "mechanics.power.v1",
        "功率=功÷时间",
        CandidateInputShape.WORK_TIME_TO_POWER,
        CandidateOperation.DIVIDE,
        _candidate_input_pattern("功", "work", "J", "时间", "time", "s", "功率"),
        "work",
        "time",
        "功率",
        "W",
    ),
    CandidateTemplate(
        "<电压:voltage:V><电阻:resistance:Ω>求电流",
        "circuits.current.v1",
        "电流=电压÷电阻",
        CandidateInputShape.VOLTAGE_RESISTANCE_TO_CURRENT,
        CandidateOperation.DIVIDE,
        _candidate_input_pattern("电压", "voltage", "V", "电阻", "resistance", "Ω", "电流"),
        "voltage",
        "resistance",
        "电流",
        "A",
    ),
)
CANDIDATE_TEMPLATES_BY_SHAPE = {
    template.input_shape: template for template in CANDIDATE_TEMPLATES
}
CANDIDATE_TEMPLATES_BY_SIGNATURE = {
    template.signature: template for template in CANDIDATE_TEMPLATES
}
ABSTRACT_OPERATOR_SCALES = (
    Decimal("1"),
    Decimal("0.1"),
    Decimal("0.01"),
    Decimal("10"),
    Decimal("100"),
)
_SHADOW_LABELED_MEASURE = re.compile(
    rf"(?P<label>{'|'.join(map(re.escape, sorted(_SHADOW_QUANTITIES, key=len, reverse=True)))})"
    rf"\s*(?:是|为|=|:|：)?\s*(?P<number>{_SHADOW_NUMBER})"
    rf"\s*(?P<unit>{_SHADOW_UNIT_PATTERN})"
)
_SHADOW_MEASURE = re.compile(
    rf"(?P<number>{_SHADOW_NUMBER})\s*(?P<unit>{_SHADOW_UNIT_PATTERN})"
)
_SHADOW_NUMBER_OR_PLACEHOLDER = re.compile(r"<[^>]+>|" + _SHADOW_NUMBER)
_SHADOW_QUANTITY_GROUPS = {
    "路程": "distance",
    "距离": "distance",
    "长度": "distance",
    "合力": "force",
    "力": "force",
    "压力": "force",
    "加速度": "acceleration",
    "重力加速度": "acceleration",
    "时间": "time",
    "功": "work",
    "功率": "power",
    "电功率": "power",
    "体积": "volume",
    "受力面积": "area",
    "面积": "area",
    "电流": "current",
    "电压": "voltage",
    "电阻": "resistance",
    "电荷量": "charge",
    "质量": "mass",
    "力臂": "lever_arm",
}


def _contradictory_quantity_details(text: str) -> tuple[str, ...]:
    observed: dict[tuple[str, str], tuple[Decimal, str, str, str]] = {}
    active_owner_by_group: dict[str, str] = {}
    contradictions: list[str] = []
    for match in _SHADOW_LABELED_MEASURE.finditer(text):
        label = match.group("label")
        canonical_unit, dimension = _SHADOW_UNITS[match.group("unit")]
        quantity_group = _SHADOW_QUANTITY_GROUPS.get(
            label,
            f"quantity:{label}",
        )
        prefix = text[: match.start()]
        prior_measurements = tuple(_SHADOW_MEASURE.finditer(prefix))
        if prior_measurements:
            prefix = prefix[prior_measurements[-1].end() :]
        prefix = prefix.strip(" \t,，、;；。:：=—-")
        if prefix.endswith("的"):
            prefix = prefix[:-1].rstrip()
        owner_match = re.search(
            rf"(?P<owner>[A-Za-z][A-Za-z0-9_-]*|[{_CJK_CODEPOINT_RANGES}]{{1,8}})$",
            prefix,
        )
        owner = owner_match.group("owner") if owner_match is not None else ""
        if owner:
            active_owner_by_group[quantity_group] = owner
        else:
            owner = active_owner_by_group.get(quantity_group, "")
        group = (quantity_group, owner)
        current = (
            Decimal(match.group("number")),
            canonical_unit,
            dimension,
            label,
        )
        previous = observed.get(group)
        if previous is None:
            observed[group] = current
            continue
        if current[:3] != previous[:3]:
            contradictions.append(
                f"{previous[3]}={previous[0]} {previous[1]} conflicts with "
                f"{label}={current[0]} {current[1]}"
            )
    return tuple(contradictions)


def _labelled_value_pattern(
    labels: Iterable[str], units: Iterable[str]
) -> re.Pattern[str]:
    label_pattern = "|".join(
        map(re.escape, sorted(labels, key=len, reverse=True))
    )
    unit_pattern = "|".join(
        map(re.escape, sorted(units, key=len, reverse=True))
    )
    return re.compile(
        rf"(?:{label_pattern})\s*(?:是|为|=|:|：)?\s*"
        rf"(?P<value>{_SHADOW_NUMBER})\s*(?:{unit_pattern})"
    )


_SEED_SLOT_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "speed": (
        _labelled_value_pattern(("速度",), ("m/s", "米每秒")),
        re.compile(rf"以\s*(?P<value>{_SHADOW_NUMBER})\s*(?:m/s|米每秒)"),
    ),
    "distance": (
        _labelled_value_pattern(("路程", "距离", "长度"), ("m", "米")),
        re.compile(
            rf"(?:走了|走|行驶|运动)\s*(?P<value>{_SHADOW_NUMBER})"
            rf"\s*(?:m(?![/^²³])|米(?!每|平方|立方))"
        ),
        re.compile(
            rf"(?P<value>{_SHADOW_NUMBER})\s*(?:m(?![/^²³])|米(?!每|平方|立方))"
        ),
    ),
    "time": (
        _labelled_value_pattern(("时间", "用时"), ("s", "秒")),
        re.compile(
            rf"(?:用了|用时)\s*(?P<value>{_SHADOW_NUMBER})\s*(?:s|秒)"
        ),
        re.compile(
            rf"(?P<value>{_SHADOW_NUMBER})\s*(?:s|秒)"
            rf"(?=(?:内|中|通过|做功|走|运动|的路程|的速度|，|,|。|$))"
        ),
    ),
    "mass": (
        _labelled_value_pattern(("质量",), ("kg", "千克", "公斤")),
        re.compile(
            rf"(?P<value>{_SHADOW_NUMBER})\s*(?:kg|千克|公斤)"
            rf"(?=(?:的)?(?:物体|物质))"
        ),
    ),
    "acceleration": (
        _labelled_value_pattern(
            ("加速度",),
            ("m/s²", "m/s^2", "米每二次方秒"),
        ),
        re.compile(
            rf"(?P<value>{_SHADOW_NUMBER})\s*"
            rf"(?:m/s²|m/s\^2|米每二次方秒)(?=加速|，|,|。|$)"
        ),
    ),
    "gravity_acceleration": (
        _labelled_value_pattern(
            ("重力加速度",),
            ("m/s²", "m/s^2", "米每二次方秒"),
        ),
        re.compile(
            rf"重力加速度\s*(?P<value>{_SHADOW_NUMBER})"
            rf"(?:m/s²|m/s\^2|米每二次方秒|(?=下|时))"
        ),
    ),
    "force": (
        _labelled_value_pattern(("合力", "力"), ("N", "牛")),
        re.compile(
            rf"(?P<value>{_SHADOW_NUMBER})\s*(?:N|牛)"
            rf"(?=(?:的力|作用|推|，|,|。|$))"
        ),
    ),
    "pressure_force": (
        _labelled_value_pattern(("压力",), ("N", "牛")),
        re.compile(
            rf"(?P<value>{_SHADOW_NUMBER})\s*(?:N|牛)(?=压在)"
        ),
    ),
    "work": (
        _labelled_value_pattern(("功", "做功"), ("J", "焦耳")),
    ),
    "volume": (
        _labelled_value_pattern(("体积",), ("m³", "m^3", "立方米")),
    ),
    "area": (
        _labelled_value_pattern(
            ("受力面积", "面积"), ("m²", "m^2", "平方米")
        ),
        re.compile(
            rf"(?P<value>{_SHADOW_NUMBER})\s*(?:m²|m\^2|平方米)"
        ),
    ),
    "voltage": (
        _labelled_value_pattern(("电压",), ("V", "伏")),
        re.compile(rf"(?P<value>{_SHADOW_NUMBER})\s*伏(?=电压)"),
    ),
    "current": (
        _labelled_value_pattern(("电流",), ("A", "安培")),
        re.compile(rf"(?P<value>{_SHADOW_NUMBER})\s*安培"),
    ),
    "resistance": (
        _labelled_value_pattern(("电阻",), ("Ω", "欧姆")),
        re.compile(rf"(?P<value>{_SHADOW_NUMBER})\s*欧姆(?=电阻)"),
    ),
    "charge": (
        _labelled_value_pattern(("电荷量",), ("C", "库仑")),
        re.compile(rf"(?P<value>{_SHADOW_NUMBER})\s*(?:C|库仑)"),
    ),
    "lever_arm": (
        _labelled_value_pattern(("力臂",), ("m", "米")),
        re.compile(
            rf"(?P<value>{_SHADOW_NUMBER})\s*(?:m(?![/^²³])|米)(?=力臂)"
        ),
    ),
}

_SEED_TARGET_ALIASES = {
    "重力加速度": "gravity_acceleration",
    "电功率": "electric_power",
    "加速度": "acceleration",
    "力矩": "torque",
    "重力": "weight",
    "电荷量": "charge",
    "受力面积": "area",
    "压强": "pressure",
    "密度": "density",
    "电压": "voltage",
    "电流": "current",
    "电阻": "resistance",
    "力臂": "lever_arm",
    "路程": "distance",
    "距离": "distance",
    "多远": "distance",
    "长度": "distance",
    "速度": "speed",
    "时间": "time",
    "质量": "mass",
    "合力": "force",
    "压力": "pressure_force",
    "功率": "power",
    "功": "work",
    "体积": "volume",
    "力": "force",
}
_SEED_TARGET_PATTERN = re.compile(
    "|".join(
        map(
            re.escape,
            sorted(_SEED_TARGET_ALIASES, key=len, reverse=True),
        )
    )
)


def _extract_seed_values(text: str) -> dict[str, Decimal]:
    values: dict[str, Decimal] = {}
    for slot, patterns in _SEED_SLOT_PATTERNS.items():
        matches = [
            match
            for pattern in patterns
            for match in pattern.finditer(text)
        ]
        if matches:
            values[slot] = Decimal(max(matches, key=lambda match: match.start()).group("value"))
    return values


def _effective_revision_text(text: str) -> str:
    for separator in ("，", ",", "；", ";"):
        prefix, found, replacement = text.partition(separator)
        if not found or not prefix.strip() or not replacement.strip():
            continue
        if not any(marker in prefix for marker in _NEGATION_WORDS):
            continue
        replacement = replacement.lstrip("，,；;：: ").strip()
        if (
            not _extract_abstract_slots(prefix)
            and _extract_abstract_slots(replacement)
            and not ConversationSession._contains_unsupported_negation(
                replacement
            )
        ):
            return replacement
    return text


def _is_structured_quantity_correction(text: str) -> bool:
    return _effective_revision_text(text) != text


def _is_cancellation_utterance(text: str) -> bool:
    normalized = re.sub(r"[\s。.!！?？]+", "", text)
    return bool(
        re.fullmatch(
            r"(?:"
            r"(?:请|麻烦)?(?:取消|撤销|终止|放弃)(?:.+)?"
            r"|(?:不再|先不|暂不)(?:继续|查询|提问|处理)(?:了)?"
            r"|算[了啦]"
            r")",
            normalized,
        )
    )


def _has_quantitative_signal(text: str) -> bool:
    return bool(
        re.search(
            rf"(?<![\d.+*/-]){_SHADOW_NUMBER}\s*(?:{_ABSTRACT_UNIT_PATTERN})",
            text,
        )
    )


def _abstract_shadow_shape(text: str) -> tuple[str, str, bool]:
    typed = _SHADOW_LABELED_MEASURE.sub(
        lambda match: (
            f"<{match.group('label')}:"
            f"{_SHADOW_QUANTITIES[match.group('label')]}:"
            f"{_SHADOW_UNITS[match.group('unit')][0]}>"
        ),
        text,
    )
    has_typed_quantity = typed != text

    def replace_unlabeled_measure(match: re.Match[str]) -> str:
        unit = match.group("unit")
        canonical_unit, dimension = _SHADOW_UNITS[unit]
        return f"<quantity:{dimension}:{canonical_unit}>"

    typed = _SHADOW_MEASURE.sub(replace_unlabeled_measure, typed)
    signature = _SHADOW_NUMBER_OR_PLACEHOLDER.sub(
        lambda match: (
            match.group(0) if match.group(0).startswith("<") else "<number>"
        ),
        typed,
    )
    signature = re.sub(r">\s*[,，、]?\s*(?=<|求)", ">", signature)
    if has_typed_quantity:
        return signature, "typed", True
    if signature != text:
        return signature, "opaque", False
    return signature, "exact", False


@dataclass(frozen=True)
class AbstractNumericSlot:
    slot_id: str
    feature: str
    value: Decimal
    unit: str
    text_context: str
    text_start: int
    text_end: int


@dataclass(frozen=True)
class InputInterpretation:
    normalized_text: str
    slots: tuple[AbstractNumericSlot, ...]
    semantics: InputSemantics
    unit_conversions: tuple[UnitConversionDeclaration, ...] = ()


_ABSTRACT_UNIT_FEATURES = {
    "%": "percent",
    "％": "percent",
    "折": "fold",
    "元": "currency",
    "人": "person-count",
    "个人": "person-count",
    "人次": "person-count",
    "吨": "mass",
    "千克": "mass",
    "公斤": "mass",
    "克": "mass",
    "kg": "mass",
    "g": "mass",
}
_ABSTRACT_EXTRA_UNITS = (
    "个人",
    "人次",
    "cm",
    "mm",
    "km",
    "mg",
    "ml",
    "mL",
    "min",
    "h",
    "公分",
    "毫米",
    "千米",
    "公里",
    "毫克",
    "克",
    "分",
    "千克",
    "公斤",
    "平方公里",
    "平方米",
    "立方米",
    "毫米",
    "厘米",
    "公里",
    "千米",
    "毫升",
    "分钟",
    "小时",
    "元",
    "折",
    "人",
    "吨",
    "克",
    "度",
    "摄氏度",
    "华氏度",
    "秒",
    "天",
    "年",
    "升",
    "个",
    "本",
    "台",
    "件",
    "箱",
    "瓶",
    "只",
    "亩",
    "%",
    "％",
)
_ABSTRACT_UNITS = tuple(
    sorted(
        set(_SHADOW_UNITS)
        | set(_ABSTRACT_EXTRA_UNITS)
        | set(_UNIT_SCALE_TO_BASE),
        key=len,
        reverse=True,
    )
)
_ABSTRACT_UNIT_PATTERN = "|".join(
    re.escape(unit) for unit in _ABSTRACT_UNITS
) + (
    r"|[A-Za-zµμ°℃Ω]+(?:[/·^][A-Za-z0-9µμ°℃Ω]+)*"
    rf"|[{_CJK_CODEPOINT_RANGES}]"
)
_ABSTRACT_QUANTITY_PATTERN = re.compile(
    rf"(?P<value>{_SHADOW_NUMBER})\s*(?P<unit>{_ABSTRACT_UNIT_PATTERN})"
)


def _slot_label(index: int) -> str:
    if index < 0:
        raise ValueError("slot index must be non-negative")
    label = ""
    value = index + 1
    while value:
        value, remainder = divmod(value - 1, 26)
        label = chr(ord("a") + remainder) + label
    return label


def _slot_index(label: str) -> int | None:
    if not label or not re.fullmatch(r"[a-z]+", label):
        return None
    value = 0
    for character in label:
        value = value * 26 + ord(character) - ord("a") + 1
    return value - 1


def _abstract_unit_feature(unit: str) -> str:
    dimension = _unit_dimension(unit)
    if dimension is not None:
        return f"dimension:{dimension}"
    feature = _ABSTRACT_UNIT_FEATURES.get(unit)
    if feature is not None:
        return feature
    shadow_unit = _SHADOW_UNITS.get(unit)
    if shadow_unit is not None:
        return f"dimension:{shadow_unit[1]}"
    return f"unit:{unit}"


def _extract_abstract_slots(text: str) -> tuple[AbstractNumericSlot, ...] | None:
    matches = tuple(_ABSTRACT_QUANTITY_PATTERN.finditer(text))
    if len(matches) != len(re.findall(_SHADOW_NUMBER, text)):
        return None
    measured = sorted(
        (
            (
                _abstract_unit_feature(match.group("unit")),
                match.start(),
                Decimal(match.group("value")),
                match.group("unit"),
                text[max(0, match.start() - 6) : min(len(text), match.end() + 6)],
                match.start(),
                match.end(),
            )
            for match in matches
        ),
        key=lambda item: item[1],
    )
    return tuple(
        AbstractNumericSlot(
            slot_id=f"slot-{_slot_label(index - 1)}:{feature}",
            feature=feature,
            value=value,
            unit=unit,
            text_context=text_context,
            text_start=text_start,
            text_end=text_end,
        )
        for index, (
            feature,
            _,
            value,
            unit,
            text_context,
            text_start,
            text_end,
        ) in enumerate(
            measured, start=1
        )
    )


PremiseValidator = Callable[
    [SemanticAssertion, Mapping[str, AbstractNumericSlot]],
    PremiseTruthReport | None,
]


class PremiseTruthReporter:
    """Checks abstract assertions against extracted quantities before dispatch."""

    def __init__(self) -> None:
        self._validators: list[PremiseValidator] = []

    def register_validator(self, validator: PremiseValidator) -> None:
        if not callable(validator):
            raise TypeError("premise validator must be callable")
        self._validators.append(validator)

    def inspect(
        self,
        semantics: InputSemantics,
        slots: tuple[AbstractNumericSlot, ...],
        unit_conversions: tuple[UnitConversionDeclaration, ...] = (),
    ) -> tuple[PremiseTruthReport, ...]:
        slot_map = {slot.slot_id: slot for slot in slots}
        reports = []
        built_in_validators = (
            self._comparison_order_violation,
            self._part_whole_violation,
            self._part_sum_exceeds_whole,
            self._change_direction_violation,
            self._change_question_direction_violation,
        )
        assertions = list(semantics.premise_assertions)
        assertions.extend(
            assertion
            for assertion in semantics.assertions
            if assertion not in assertions
        )
        for assertion in assertions:
            if not isinstance(assertion, SemanticAssertion):
                raise TypeError("input assertions must derive from SemanticAssertion")
            for validator in built_in_validators:
                report = validator(assertion, slot_map, unit_conversions)
                if report is not None:
                    reports.append(report)
            for validator in self._validators:
                report = validator(assertion, slot_map)
                if report is not None:
                    reports.append(report)
        return tuple(reports)

    @staticmethod
    def _comparison_order_violation(
        assertion: SemanticAssertion,
        slots: Mapping[str, AbstractNumericSlot],
        unit_conversions: tuple[UnitConversionDeclaration, ...] = (),
    ) -> PremiseTruthReport | None:
        if isinstance(assertion, QuantityComparisonAssertion):
            return PremiseTruthReporter._check_order(
                assertion,
                assertion.left_slot,
                assertion.relation,
                assertion.right_slot,
                "comparison_order",
                slots,
                unit_conversions,
            )
        return None

    @staticmethod
    def _part_sum_exceeds_whole(
        assertion: SemanticAssertion,
        slots: Mapping[str, AbstractNumericSlot],
        unit_conversions: tuple[UnitConversionDeclaration, ...] = (),
    ) -> PremiseTruthReport | None:
        if not isinstance(assertion, QuantitySumAssertion):
            return None
        if assertion.whole_slot is None:
            return None
        whole = slots[assertion.whole_slot]
        total = Decimal("0")
        for slot_id in assertion.addend_slots:
            part = slots[slot_id]
            normalized = _normalize_arithmetic_slot(
                part,
                whole.unit,
                unit_conversions,
            )
            if normalized is None:
                return None
            total += normalized[0]
        if total <= whole.value:
            return None
        return PremiseTruthReport(
            violation_type="part_sum_exceeds_whole",
            assertion=assertion,
            evidence=(
                f"selected parts total {format(total.normalize(), 'f')} "
                f"{whole.unit} exceeds whole "
                f"{format(whole.value.normalize(), 'f')} {whole.unit}",
            ),
        )

    @staticmethod
    def _part_whole_violation(
        assertion: SemanticAssertion,
        slots: Mapping[str, AbstractNumericSlot],
        unit_conversions: tuple[UnitConversionDeclaration, ...] = (),
    ) -> PremiseTruthReport | None:
        if isinstance(assertion, PartWholeAssertion):
            return PremiseTruthReporter._check_order(
                assertion,
                assertion.part_slot,
                ComparisonRelation.LESS_OR_EQUAL,
                assertion.whole_slot,
                "part_exceeds_whole",
                slots,
                unit_conversions,
            )
        return None

    @staticmethod
    def _change_direction_violation(
        assertion: SemanticAssertion,
        slots: Mapping[str, AbstractNumericSlot],
        unit_conversions: tuple[UnitConversionDeclaration, ...] = (),
    ) -> PremiseTruthReport | None:
        if (
            isinstance(assertion, ChangeDirectionAssertion)
            and assertion.is_delta_sequence
        ):
            return None
        if isinstance(assertion, ChangeDirectionAssertion):
            path = assertion.waypoint_slots or (
                assertion.before_slot,
                assertion.after_slot,
            )
            directions = assertion.leg_directions or (assertion.direction,)
            for index, (before_slot, after_slot) in enumerate(
                zip(path, path[1:])
            ):
                direction = directions[min(index, len(directions) - 1)]
                expected_relation = (
                    ComparisonRelation.GREATER_THAN
                    if direction is ChangeDirection.INCREASE
                    else ComparisonRelation.LESS_THAN
                )
                report = PremiseTruthReporter._check_order(
                    assertion,
                    after_slot,
                    expected_relation,
                    before_slot,
                    "change_direction",
                    slots,
                    unit_conversions,
                )
                if report is not None:
                    return report
        return None

    @staticmethod
    def _change_question_direction_violation(
        assertion: SemanticAssertion,
        slots: Mapping[str, AbstractNumericSlot],
        unit_conversions: tuple[UnitConversionDeclaration, ...] = (),
    ) -> PremiseTruthReport | None:
        if not (
            isinstance(assertion, ChangeDirectionAssertion)
            and assertion.requested_direction is not None
        ):
            return None
        if assertion.measure is ChangeMeasure.CUMULATIVE_DIRECTIONAL:
            return None
        path = assertion.waypoint_slots or (
            assertion.before_slot,
            assertion.after_slot,
        )
        if assertion.is_delta_sequence:
            if len(path) < 2:
                return None
            baseline = slots[path[0]]
            directions = assertion.leg_directions
            if len(directions) != len(path) - 1:
                return None
            net_change = Decimal("0")
            for slot_id, direction in zip(path[1:], directions):
                normalized = _normalize_arithmetic_slot(
                    slots[slot_id],
                    baseline.unit,
                    unit_conversions,
                )
                if normalized is None:
                    return None
                amount = normalized[0]
                net_change += (
                    amount
                    if direction is ChangeDirection.INCREASE
                    else -amount
                )
            directional_change = (
                net_change
                if assertion.requested_direction is ChangeDirection.INCREASE
                else -net_change
            )
            if directional_change > 0:
                return None
            requested = assertion.requested_direction.value
            return PremiseTruthReport(
                violation_type="change_query_direction",
                assertion=assertion,
                evidence=(
                    f"requested net direction {requested} conflicts with "
                    f"net change {format(net_change.normalize(), 'f')} "
                    f"{baseline.unit}",
                ),
            )

        before_slot, after_slot = path[0], path[-1]
        expected_relation = (
            ComparisonRelation.GREATER_THAN
            if assertion.requested_direction is ChangeDirection.INCREASE
            else ComparisonRelation.LESS_THAN
        )
        report = PremiseTruthReporter._check_order(
            assertion,
            after_slot,
            expected_relation,
            before_slot,
            "change_query_direction",
            slots,
            unit_conversions,
        )
        if report is not None:
            return report
        return None

    @staticmethod
    def _check_order(
        assertion: SemanticAssertion,
        left_slot_id: str,
        relation: ComparisonRelation,
        right_slot_id: str,
        violation_type: str,
        slots: Mapping[str, AbstractNumericSlot],
        unit_conversions: tuple[UnitConversionDeclaration, ...] = (),
    ) -> PremiseTruthReport | None:
        if left_slot_id == right_slot_id:
            raise ValueError("an order assertion must reference two distinct slots")
        try:
            left = slots[left_slot_id]
            right = slots[right_slot_id]
        except KeyError as error:
            raise ValueError(
                f"semantic assertion references missing slot: {error.args[0]}"
            ) from error
        if left.feature != right.feature:
            return None

        factor, source, error, conversion_evidence = _conversion_resolution(
            right.unit,
            left.unit,
            unit_conversions,
        )
        if error is not None or factor is None:
            return None
        normalized_right = right.value * factor

        observed_order = (
            QuantityOrder.GREATER_THAN
            if left.value > normalized_right
            else QuantityOrder.LESS_THAN
            if left.value < normalized_right
            else QuantityOrder.EQUAL
        )
        relation_holds = {
            ComparisonRelation.GREATER_THAN: (
                observed_order is QuantityOrder.GREATER_THAN
            ),
            ComparisonRelation.GREATER_OR_EQUAL: (
                observed_order is not QuantityOrder.LESS_THAN
            ),
            ComparisonRelation.LESS_THAN: (
                observed_order is QuantityOrder.LESS_THAN
            ),
            ComparisonRelation.LESS_OR_EQUAL: (
                observed_order is not QuantityOrder.GREATER_THAN
            ),
            ComparisonRelation.EQUAL: observed_order is QuantityOrder.EQUAL,
            ComparisonRelation.NOT_EQUAL: observed_order is not QuantityOrder.EQUAL,
        }.get(relation)
        if relation_holds is None:
            raise ValueError("semantic assertion has an unsupported relation")
        if relation_holds:
            return None
        return PremiseTruthReport(
            violation_type=violation_type,
            assertion=assertion,
            evidence=(
                f"observed {left.value} {left.unit} "
                f"{observed_order.value} {normalized_right} {left.unit}",
                *(
                    (conversion_evidence,)
                    if conversion_evidence is not None
                    else ()
                ),
            ),
            comparison_order=ComparisonOrderEvidence(
                left_slot=left_slot_id,
                asserted_relation=relation,
                right_slot=right_slot_id,
                left_value=left.value,
                observed_order=observed_order,
                right_value=right.value,
                unit=left.unit,
                right_normalized_value=normalized_right,
                normalization=(
                    None
                    if source == "identity"
                    else UnitNormalizationAudit(
                        slot_id=right.slot_id,
                        source_value=right.value,
                        source_unit=right.unit,
                        normalized_value=normalized_right,
                        target_unit=left.unit,
                        factor=factor,
                        source=source,
                        evidence=conversion_evidence or "",
                    )
                ),
            ),
        )


_ENTITY_COMPARISON_PATTERN = re.compile(
    rf"(?P<left>(?:[A-Za-z][A-Za-z0-9_-]*|[{_CJK_CODEPOINT_RANGES}]{{1,8}}?))\s*比\s*"
    rf"(?P<right>(?:[A-Za-z][A-Za-z0-9_-]*|[{_CJK_CODEPOINT_RANGES}]{{1,8}}?))"
    r"(?=[^，,。！？!?]{0,24}(?:多少|几|相差|[，,。！？!?]|$))"
)
_LOWER_COMPARATIVE_CUES = (
    "低", "少", "小", "轻", "短", "矮", "慢", "弱", "窄", "浅", "薄",
)
_INCREASE_CUES = (
    "增加", "上升", "提高", "增长", "变多", "增", "攀升", "抬高", "提升",
    "抬升", "回升", "补回", "补充", "添加", "上调", "上扬", "上涨", "升高",
    "高出", "净增", "净升", "净增高",
)
_DECREASE_CUES = (
    "减少", "下降", "降低", "变少", "减", "回落", "下滑", "削减", "缩减",
    "下调", "下跌", "扣除", "扣掉",
    "用掉", "损失", "流失", "回撤",
    "降幅",
)
_CHANGE_MAGNITUDE_CUES = ("多少", "几", "幅度", "变化量", "增量", "减量")
_FINAL_VALUE_QUERY_CUES = (
    "最终是多少",
    "最后是多少",
    "最终为多少",
    "最后为多少",
    "最终值是多少",
    "最后值是多少",
    "最终数值是多少",
    "末值",
    "到末尾取值",
    "结束时是多少",
    "收束时取值",
    "当前值",
    "最终读数",
    "终了读数",
    "结束时读数",
    "收尾时读数",
    "期末读数",
    "当前读数",
)


def _is_final_value_query(text: str) -> bool:
    return any(cue in text for cue in _FINAL_VALUE_QUERY_CUES) or bool(
        re.search(
            r"(?:最终|最后|终值|末尾|收尾|结尾)\s*(?:的\s*)?"
            r"(?:数值|值|数量)?\s*(?:是|为)?\s*(?:多少|几|几何|多大)",
            text,
        )
            or re.search(
                r"(?:末值|终了值|结束值|收尾值|当前值)"
                r"(?:是多少|为多少|是几|为几)?",
                text,
            )
            or re.search(
                r"(?:到末尾|结束时|终了时|收束时|当前)"
                r"(?:的)?(?:取值|数值|值|数量)?(?:是|为)?"
                r"(?:多少|几|几何|多大)",
                text,
            )
            or re.search(
                r"(?:到)?(?:最后|末尾|末了|终点|最终|终了|结束|收尾|收束|当前|期末)"
                r"(?:时点|时|阶段)?(?:的)?"
                r"(?:读数|读值|取值|数值|数目|数据|值|数量|余量|存量|库存|余额|剩余)"
                r"(?:是|为)?(?:多少|几|几何|多大|为何|呢)?"
                r"(?:[？?。！!]|$)",
                text,
            )
    )


def _is_reference_request_shape(text: str) -> bool:
    return (
        "?" in text
        or "？" in text
        or any(cue in text for cue in _REFERENCE_REQUEST_CUES)
        or _has_reference_aggregate_cue(text)
    )


def _is_quantitative_reference_request(
    text: str,
    known_measure_labels: tuple[str, ...] = (),
) -> bool:
    return _is_reference_request_shape(text) and (
        any(
            label in text
            for label in _quantity_measure_labels(text, known_measure_labels)
        )
        or any(cue in text for cue in _REFERENCE_MEASURE_CUES)
    )


_TREND_START_MARKERS = (
    "基线读数",
    "基线值",
    "基线",
    "基准读数",
    "基准值",
    "基准",
    "原始读数",
    "原始值",
    "初测读数",
    "初测值",
    "测量初值",
    "起始读数",
    "起始测值",
    "起始量",
    "开始读数",
    "最初读数",
    "最初值",
    "最初",
    "期初值",
    "期初",
    "原先读数",
    "原先值",
    "原先",
    "始值",
    "开局值",
    "开局量",
    "开局时",
    "开端值",
    "起步值",
    "起步量",
    "开测时",
    "开场",
    "开测值",
    "起测值",
    "起测时",
    "初始值",
    "初始读数",
    "初始时",
    "起始值",
    "开头值",
    "起点值",
    "一开始", "初始", "起初", "起始", "开始", "起点", "初值", "原值",
    "开测", "起测", "从", "由", "自",
)
_TREND_END_MARKERS = (
    "到",
    "至",
    "变为",
    "成为",
    "达到",
    "回到",
    "改为",
    "改成",
    "更正为",
    "修订为",
    "调整为",
)
_CHANGE_MORPHEMES = {
    "回升": ChangeDirection.INCREASE,
    "补回": ChangeDirection.INCREASE,
    "上调": ChangeDirection.INCREASE,
    "上扬": ChangeDirection.INCREASE,
    "抬升": ChangeDirection.INCREASE,
    "下调": ChangeDirection.DECREASE,
    "下挫": ChangeDirection.DECREASE,
    "滑落": ChangeDirection.DECREASE,
    "走低": ChangeDirection.DECREASE,
    "跌落": ChangeDirection.DECREASE,
    "扣除": ChangeDirection.DECREASE,
    "扣掉": ChangeDirection.DECREASE,
    "用掉": ChangeDirection.DECREASE,
    "损失": ChangeDirection.DECREASE,
    "流失": ChangeDirection.DECREASE,
    "回撤": ChangeDirection.DECREASE,
    "升": ChangeDirection.INCREASE,
    "涨": ChangeDirection.INCREASE,
    "增": ChangeDirection.INCREASE,
    "降": ChangeDirection.DECREASE,
    "减": ChangeDirection.DECREASE,
    "跌": ChangeDirection.DECREASE,
    "落": ChangeDirection.DECREASE,
}
_INCREASE_DIRECTION_FEATURES = frozenset(
    {"扩", "展", "膨", "胀", "拓", "攀", "扬", "隆", "昂", "伸"}
)
_DECREASE_DIRECTION_FEATURES = frozenset(
    {"缩", "窄", "坠", "沉", "萎", "凹", "塌", "陷", "衰", "退"}
)
_SCOPE_RELATION_MORPHEMES = ("内", "中", "里")
_MEASUREMENT_TIMEPOINTS = (
    ("前天", -2),
    ("大前天", -3),
    ("昨天", -1),
    ("昨日", -1),
    ("今天", 0),
    ("今日", 0),
    ("明天", 1),
    ("次日", 1),
    ("后天", 2),
    ("起初", -1),
    ("最初", -1),
    ("原先", -1),
    ("此前", -1),
    ("之前", -1),
    ("后来", 1),
    ("随后", 1),
    ("之后", 1),
    ("此后", 1),
    ("接着", 1),
    ("历史测量", -1),
    ("历史值", -1),
    ("原始值", -1),
    ("初始测量", -1),
    ("初始值", -1),
    ("先前值", -1),
    ("旧值", -1),
    ("前一阶段", -1),
    ("前一时点", -1),
    ("上一时点", -1),
    ("当前测量", 2),
    ("当前值", 2),
    ("当前阶段", 2),
    ("当前时点", 2),
    ("现阶段", 2),
    ("现值", 2),
    ("最新值", 2),
    ("更新后", 2),
    ("修订后", 2),
    ("后续阶段", 1),
    ("后续时点", 1),
    ("后一阶段", 1),
    ("后一时点", 1),
    ("终值", 3),
    ("末值", 3),
    ("现在", 2),
    ("当前", 2),
    ("如今", 2),
    ("目前", 2),
    ("最终", 3),
    ("最后", 3),
)


def _has_trend_baseline(text: str, position: int) -> bool:
    prefix = text[:position]
    if any(prefix.rfind(marker) >= 0 for marker in _TREND_START_MARKERS):
        return True
    clause_start = max(
        (prefix.rfind(marker) for marker in ("，", ",", "；", ";", "。")),
        default=-1,
    )
    baseline_phrase = prefix[clause_start + 1 :]
    return re.search(
        r"(?:初|始|起|开)[^，,；;。]{0,10}"
        r"(?:读数|读值|测值|数值|取值|量值|值|读|测|只有|仅有|为|是)",
        baseline_phrase,
    ) is not None
_KNOWN_UNIT_FORMS = _ABSTRACT_UNITS
_SUM_QUERY_CUES = (
    "总共",
    "一共",
    "合计",
    "共计",
    "总和",
    "合起来",
    "合并",
    "汇总",
    "求和",
    "相加",
    "加起来",
    "加在一起",
    "合算",
    "统共",
    "诸项相加",
    "全部加起来",
    "total",
    "sum",
)
_REFERENCE_AGGREGATE_CUES = (
    *_SUM_QUERY_CUES,
    "累计",
    "一并",
    "汇总",
    "求和",
    "加总",
    "共同计算",
    "总计",
    "之和",
    "相加",
    "加起来",
    "加在一起",
    "加总",
    "合算",
    "一并计算",
)


def _has_reference_aggregate_cue(text: str) -> bool:
    if any(
        cue in text
        for cue in _REFERENCE_AGGREGATE_CUES
        if cue not in {"total", "sum"}
    ):
        return True
    normalized_text = unicodedata.normalize("NFKC", text).casefold()
    return re.search(r"\b(?:total|sum)\b", normalized_text) is not None


_REFERENCE_REQUEST_CUES = (
    "多少",
    "多长",
    "多高",
    "多宽",
    "多深",
    "几何",
    "几许",
    "何值",
    "何数",
    "什么",
    "哪一个",
    "哪项",
    "如何",
    "怎样",
    "请问",
    "想知道",
    "调取",
    "读取",
    "读出",
    "查询",
    "查阅",
    "检索",
    "提供",
    "请报",
    "你还记得",
    "给出",
    "告诉我",
    "告知",
    "报告",
    "回报",
    "报出",
    "报一下",
    "报个数",
    "报给我",
    "返回",
    "复述",
    "列出",
    "统计",
)
_RATIO_QUERY_CUES = (
    "百分之多少",
    "百分之几",
    "百分比",
    "百分率",
    "百分数",
    "百分含量",
    "百分占比",
    "几分之几",
    "多少倍",
    "几倍",
    "倍数",
    "倍数关系",
    "占比",
    "占比率",
    "构成比",
    "构成比例",
    "组成比",
    "组成比例",
    "成分比",
    "成分比例",
    "份额率",
    "份额比例",
    "比重",
    "配比",
    "比例",
    "比值",
    "fraction",
    "ratio",
)
_RATIO_CONNECTORS = (
    "相对于",
    "相对",
    "相比于",
    "相比",
    "相较于",
    "相较",
    "对",
    "占",
    "是",
    "为",
    "相当于",
)
_PART_WHOLE_QUESTION_RELATIONS = (
    "占",
    "所占",
    "部分",
    "份额",
    "组成部分",
    "构成",
    "成分",
    "组成",
    "属于",
    "归属",
    "归入",
    "组件",
    "构件",
    "比重",
    "占比率",
    "百分含量",
    "份额率",
)
_PERCENT_RESULT_CUES = (
    "百分之多少",
    "百分之几",
    "百分比",
    "百分率",
    "百分数",
    "百分含量",
    "百分占比",
    "用百分比表示",
    "用百分数表示",
)
_RATIO_ROLE_DESCRIPTORS = (
    "的长度", "的宽度", "的深度", "的厚度", "的重量", "的质量",
    "的体积", "的容量", "的数量", "的总量", "的面积", "的数值",
    "长度", "宽度", "深度", "厚度", "重量", "质量", "体积",
    "容量", "数量", "总量", "面积", "数值",
)


def _normalize_input_surface(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    normalized = re.sub(r"[,，、;；]+", "，", normalized)
    normalized = re.sub(r"[。！？!?]+", "，", normalized)
    normalized = re.sub(r"(?<!\d)\.+|\.+(?!\d)", "，", normalized)
    normalized = re.sub(r"，{2,}", "，", normalized)
    return normalized.strip("， ")


def _duplicate_input_identity(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"[\s,，、;；。.!！？?]+", "", normalized)


def _is_ratio_question(text: str) -> bool:
    if any(cue in text for cue in _RATIO_QUERY_CUES):
        return True
    return re.search(
        r"(?:占|构成|组成|成分|份额|配比|比重)"
        r"(?:比|率|值|例|重|含量|百分|几|多少)",
        text,
    ) is not None


def _partial_arithmetic_operation_hints(
    text: str,
) -> tuple[CandidateOperation, ...]:
    normalized_text = unicodedata.normalize("NFKC", text).casefold()
    hints: set[CandidateOperation] = set()
    if any(
        cue in text
        for cue in _SUM_QUERY_CUES
        if cue not in {"total", "sum"}
    ) or re.search(r"\b(?:total|sum)\b", normalized_text    ) or any(
        cue in text
        for cue in (
            "加起来",
            "相加",
            "加在一起",
            "加总",
            "求和",
            "合算",
            "一并计算",
        )
    ):
        hints.add(CandidateOperation.ADD)
    if any(
        cue in text
        for cue in _RATIO_QUERY_CUES
        if cue not in {"fraction", "ratio"}
    ) or re.search(r"\b(?:fraction|ratio)\b", normalized_text):
        hints.add(CandidateOperation.DIVIDE)
    if any(
        cue in text
        for cue in (
            "相差",
            "差值",
            "差额",
            "差量",
            "差距",
            "差异",
            "差别",
            "之差",
            "间距",
            "间隔",
        )
    ) or re.search(r"\bdifference\b", normalized_text    ) or re.search(
        r"(?:求|计算|取)(?:两者|二者|两量|二量)?(?:之)?差"
        r"(?:的)?(?:绝对值|多少|几|值)",
        text,
    ) or re.search(
        r"(?:两者|二者|两量|二量)(?:的|之)?差(?:的)?"
        r"(?:绝对值|多少|几|值)",
        text,
    ) or (
        not any(
            cue in text
            for cue in (
                "比例",
                "占比",
                "比率",
                "比重",
                "比值",
                "倍数",
                "几倍",
                "几分之几",
                "百分比",
            )
        )
        and re.search(
            r"(?:比起|相比|相较|相对于|较|比(?!例|率|重|分|值|较)).{1,12}"
            r"(?:高|低|长|短|深|浅|重|轻|多|少|大|小)(?:出|了)?"
            r"(?:多少|几(?:何)?|[?？])",
            text,
        )
    ):
        hints.add(CandidateOperation.ABSOLUTE_DIFFERENCE)
    if _has_pairwise_difference_request(text):
        hints.add(CandidateOperation.ABSOLUTE_DIFFERENCE)
    return tuple(sorted(hints, key=lambda operation: operation.value))


def _has_absolute_difference_request(text: str) -> bool:
    return (
        CandidateOperation.ABSOLUTE_DIFFERENCE
        in _partial_arithmetic_operation_hints(text)
        or _has_pairwise_difference_request(text)
        or re.search(
            r"(?:求|计算|取)(?:两者|二者|它们|两段|两项|两量)?"
            r"(?:的|之间的)?(?:长度|宽度|深度|高度|重量|质量|数量|数值)?"
            r"(?:绝对)?差(?:值|量|额)?"
            r"(?:是|为)?(?:多少|几(?:个|米|厘米|元|岁)?)",
            text,
        )
        is not None
    )


def _has_pairwise_difference_request(text: str) -> bool:
    numbers = list(re.finditer(_SHADOW_NUMBER, text))
    if len(numbers) < 2:
        return False
    question_tail = text[numbers[-1].end() :]
    has_quantity_query = re.search(
        r"(?:多少|几何|多大|多远|几(?:个|米|厘米|元|岁)?|"
        r"距离|路程|长度|[?？])",
        question_tail,
    ) is not None
    has_difference_marker = re.search(
        r"(?:相差|相距|差(?:别|异|距|值|量|额)?|之差|间距|间隔|"
        r"差异|差别)",
        question_tail,
    ) is not None
    if has_difference_marker and has_quantity_query:
        return True
    has_gap_question = re.search(
        r"(?:隔|离|距|间).{0,8}(?:几|多|何|怎)"
        r"|(?:几|多|何|怎).{0,4}(?:隔|离|距|间)",
        question_tail,
    ) is not None
    if has_gap_question:
        slots = _extract_abstract_slots(text)
        if (
            slots is None
            or len(slots) != 2
            or slots[0].feature != slots[1].feature
        ):
            return False
        left_entity, left_measure = _quantity_entity_and_measure_label(
            text,
            slots[0],
            slots,
        )
        right_entity, right_measure = _quantity_entity_and_measure_label(
            text,
            slots[1],
            slots,
        )
        if not left_entity or not right_entity or left_entity == right_entity:
            return False
        if (
            left_measure
            and right_measure
            and _canonical_quantity_measure_label(left_measure)
            != _canonical_quantity_measure_label(right_measure)
        ):
            return False
        return True
    if "多远" not in question_tail or not has_quantity_query:
        return False
    slots = _extract_abstract_slots(text)
    if (
        len(slots) != 2
        or slots[0].feature != slots[1].feature
        or slots[0].feature != "length"
    ):
        return False
    return not re.search(r"(?:速度|速率|时速|每秒|每小时)", text)


def _is_quantity_operation_prompt(text: str) -> bool:
    if _partial_arithmetic_operation_hints(text):
        return True
    return re.search(
        r"求(?:出|得|算|差|和|总量|比例)(?=.{0,12}(?:[？?。！!]|$))"
        r"|计算(?:出|得|一下|结果)?"
        r"|相加|加起来|加在一起|合算|一并计算"
        r"|相差|相距|差值|差量|差额|合计|总和|总计|占比|比例|净变化|"
        r"变化量|累计(?:增加|减少|上升|下降)"
        r"|是多少|(?:多少|几(?:个|米|厘米|元|岁|何)?)(?=[？?。！!，,；; ]|$)",
        text,
    ) is not None


def _declared_fact_prefix_before_question(text: str) -> str | None:
    if not _is_quantity_operation_prompt(text):
        return None
    operation = re.search(
        r"求(?:出|得|算|差|和|总量|比例)(?=.{0,12}(?:[？?。！!]|$))"
        r"|计算(?:出|得|一下|结果)?"
        r"|相加|加起来|加在一起|合算|一并计算"
        r"|相差|相距|差值|差量|差额|合计|总和|总计|占比|比例|净变化|"
        r"变化量|累计(?:增加|减少|上升|下降)"
        r"|是多少|(?:多少|几(?:个|米|厘米|元|岁|何)?)(?=[？?。！!，,；; ]|$)",
        text,
    )
    if operation is None:
        return None
    prefix = text[: operation.start()]
    boundary = max(
        (prefix.rfind(marker) for marker in ("。", "！", "？", "!", "?", "；", ";")),
        default=-1,
    )
    if boundary < 0:
        return None
    declared = prefix[: boundary + 1].strip()
    if not any(
        cue in declared
        for cue in ("记录", "登记", "存档", "测量结果", "测定", "更正", "更新", "修正")
    ):
        return None
    return declared


def _declarative_observation_slot_ids(
    text: str,
    slots: tuple[AbstractNumericSlot, ...],
    assertions: tuple[SemanticAssertion, ...],
    difference_requested: bool,
) -> tuple[str, ...]:
    is_difference = difference_requested or any(
        isinstance(assertion, QuantityDifferenceAssertion)
        for assertion in assertions
    )
    if not is_difference:
        return ()
    if is_difference and _has_directed_comparison_query(text):
        return ()

    question_start = re.search(
        r"(?:请问|问|求|计算|取)(?:出|得|算)?"
        r"|(?:两者|二者|两个数值|两项|两段|两件|两数|两量|两处|它们)?"
        r"(?:之间的|的)?(?:相差|相距|相隔|相离|相去|隔开|"
        r"差值|差量|差额|差距|差异|差别|之差)"
        r"|(?:绝对差|绝对差值|绝对差额|绝对值)",
        text,
    )
    task_context = re.search(
        r"(?:题目|问题|例题|已知|假设|假如|如果|若|设定)"
        r"(?:[：:]|\s)",
        text,
    )
    conditional_clause = re.compile(
        r"^\s*(?:如果|假如|假设|若|要是|倘若|设若|设定为)"
    )
    boundaries = tuple(
        re.finditer(r"[，,、；;。！？!?]", text)
    )
    declaration_ids: list[str] = []
    for slot in slots:
        if question_start is not None and slot.text_start >= question_start.start():
            continue
        if task_context is not None and slot.text_start >= task_context.start():
            continue
        clause_start = max(
            (
                boundary.end()
                for boundary in boundaries
                if boundary.end() <= slot.text_start
            ),
            default=0,
        )
        clause_end = min(
            (
                boundary.start()
                for boundary in boundaries
                if boundary.start() >= slot.text_end
            ),
            default=len(text),
        )
        if question_start is not None and question_start.start() >= slot.text_end:
            clause_end = min(clause_end, question_start.start())
        clause = text[clause_start:clause_end]
        if conditional_clause.match(clause):
            continue
        if _is_quantity_operation_prompt(clause):
            continue
        entity, _ = _quantity_entity_and_measure_label(text, slot, slots)
        if (
            entity is not None
            and entity not in _GENERIC_QUANTITY_ROLE_DESCRIPTORS
            and re.fullmatch(
                r"(?:第[一二两三四五六七八九十\d]+"
                r"(?:段|项|个|份|组|部分|者))",
                entity,
            )
            is None
        ):
            declaration_ids.append(slot.slot_id)
    return tuple(declaration_ids)


def _non_declarative_quantity_slot_ids(
    text: str,
    slots: tuple[AbstractNumericSlot, ...],
) -> frozenset[str]:
    question_start = re.search(
        r"(?:请问|问|求|计算|取)(?:出|得|算)?"
        r"|(?:两者|二者|两个数值|两项|两段|两件|两数|两量|两处|两读数|它们)?"
        r"(?:之间的|的)?(?:相差|相距|相隔|相离|相去|隔开|"
        r"差值|差量|差额|差距|差异|差别|之差)"
        r"|(?:绝对差|绝对差值|绝对差额|绝对值)"
        r"|(?:是多少|为多少|多少|几(?:个|米|厘米|元|岁|步|度|格|许|何)?)"
        r"(?=[？?。！!，,；; ]|$)",
        text,
    )
    task_context = re.search(
        r"(?:题目|问题|例题|已知|假设|假如|如果|若|设定)"
        r"(?:[：:]|\s)",
        text,
    )
    conditional_clause = re.compile(
        r"^\s*(?:如果|假如|假设|若|要是|倘若|设若|设定为)"
    )
    boundaries = tuple(re.finditer(r"[，,、；;。！？!?]", text))
    excluded: set[str] = set()
    for slot in slots:
        if question_start is not None and slot.text_start >= question_start.start():
            excluded.add(slot.slot_id)
            continue
        if task_context is not None and slot.text_start >= task_context.start():
            excluded.add(slot.slot_id)
            continue
        clause_start = max(
            (
                boundary.end()
                for boundary in boundaries
                if boundary.end() <= slot.text_start
            ),
            default=0,
        )
        clause = text[clause_start : slot.text_start]
        if conditional_clause.match(clause):
            excluded.add(slot.slot_id)
    return frozenset(excluded)


def _has_partial_change_sequence(
    text: str,
    slots: tuple[AbstractNumericSlot, ...] | None = None,
) -> bool:
    numbers = list(re.finditer(_SHADOW_NUMBER, text))
    if len(numbers) < 2:
        return False
    has_explicit_baseline = _has_trend_baseline(
        text,
        numbers[0].start(),
    )
    first_slot = (
        _slot_at_start(slots, numbers[0].start())
        if slots is not None
        else None
    )
    has_entity_anchored_baseline = (
        first_slot is not None
        and _quantity_entity_and_measure_label(
            text,
            first_slot,
            slots or (),
        )[0]
        is not None
    )
    if not has_explicit_baseline and not has_entity_anchored_baseline:
        return False
    for before, after in zip(numbers, numbers[1:]):
        before_slot = _slot_at_start(slots, before.start()) if slots else None
        transition_start = (
            before_slot.text_end if before_slot is not None else before.end()
        )
        transition = text[transition_start : after.start()]
        if not (
            _has_directional_change_signal(transition)
            or any(
                cue in transition
                for cue in ("变化", "变动", "改变量", "加")
            )
        ):
            return False
    return True


def _partial_question_frame(
    text: str,
    operation_hints: tuple[CandidateOperation, ...],
) -> str:
    if _has_partial_change_sequence(text):
        if re.search(
            r"(?:最后|最终|终值|结尾|结束|末尾)"
            r"(?:的)?(?:数值|值)?(?:是|为)?(?:多少|几)",
            text,
        ):
            return "change:final_value"
        if any(cue in text for cue in _CHANGE_MAGNITUDE_CUES):
            return "change:net_delta"
        return "change:unresolved"
    if operation_hints:
        return "+".join(operation.value for operation in operation_hints)
    return "unspecified"


def _slot_at_start(
    slots: tuple[AbstractNumericSlot, ...], start: int
) -> AbstractNumericSlot | None:
    return next((slot for slot in slots if slot.text_start == start), None)


def _make_scalar_slots(
    text: str, numbers: list[re.Match[str]]
) -> tuple[AbstractNumericSlot, ...]:
    scalar_slots: list[AbstractNumericSlot] = []
    for index, number in enumerate(numbers):
        scalar_slots.append(
            AbstractNumericSlot(
                    slot_id=f"slot-{_slot_label(index)}:unit:scalar",
                feature="unit:scalar",
                value=Decimal(number.group()),
                unit="",
                text_context=text[
                    max(0, number.start() - 6) : min(
                        len(text), number.end() + 6
                    )
                ],
                text_start=number.start(),
                text_end=number.end(),
            )
        )
    return tuple(scalar_slots)


def _has_known_unit_after(text: str, number: re.Match[str]) -> bool:
    suffix = text[number.end() :].lstrip()
    return any(suffix.startswith(unit) for unit in _KNOWN_UNIT_FORMS)


def _slot_owner(
    text: str, slot: AbstractNumericSlot, labels: tuple[str, str]
) -> str | None:
    preceding: list[tuple[int, int, str]] = []
    for label in labels:
        for match in re.finditer(re.escape(label), text):
            if match.end() <= slot.text_start:
                preceding.append((match.start(), match.end(), label))
    non_overlapping = [
        item
        for item in preceding
        if not any(
            other[2] != item[2]
            and other[0] <= item[0]
            and item[1] <= other[1]
            and (other[0], other[1]) != (item[0], item[1])
            for other in preceding
        )
    ]
    return max(non_overlapping, default=(0, 0, None))[2]


def _quantity_entity_aliases(
    text: str,
    slot: AbstractNumericSlot,
    slots: tuple[AbstractNumericSlot, ...],
) -> tuple[str, ...]:
    entity, _ = _quantity_entity_and_measure_label(text, slot, slots)
    return (entity,) if entity else ()


_QUANTITY_MEASURE_LABELS = (
    "长度",
    "身高",
    "体重",
    "质量",
    "重量",
    "体积",
    "容积",
    "容量",
    "宽度",
    "高度",
    "厚度",
    "深度",
    "水位",
    "水温",
    "面积",
    "速度",
    "持续时间",
    "时长",
    "时间",
    "温度",
    "表面温度",
    "甜度",
    "功率",
    "电压",
    "电流",
    "电阻",
    "硬度",
    "韧度",
    "浊度",
    "密度",
    "角度",
    "数量",
    "数值",
    "值",
    "长",
    "宽",
    "高",
    "深",
    "重",
)
_REFERENCE_MEASURE_CUES = (
    *_QUANTITY_MEASURE_LABELS,
    "成分",
    "测量值",
    "测量结果",
    "测值",
    "读数",
    "量值",
    "尺度",
    "参数",
    "指标",
)
_GENERIC_QUANTITY_MEASURE_LABELS = {"数量", "数值", "值"}
_MEASURE_FEATURE_CONSTRAINTS: dict[str, frozenset[str]] = {
    "长度": frozenset({"dimension:L"}),
    "身高": frozenset({"dimension:L"}),
    "宽度": frozenset({"dimension:L"}),
    "高度": frozenset({"dimension:L"}),
    "厚度": frozenset({"dimension:L"}),
    "深度": frozenset({"dimension:L"}),
    "水位": frozenset({"dimension:L"}),
    "重量": frozenset({"dimension:M", "mass"}),
    "体重": frozenset({"dimension:M", "mass"}),
    "质量": frozenset({"dimension:M", "mass"}),
    "体积": frozenset({"dimension:L^3"}),
    "面积": frozenset({"dimension:L^2"}),
    "持续时间": frozenset({"dimension:T"}),
    "时长": frozenset({"dimension:T"}),
    "时间": frozenset({"dimension:T"}),
}
_IMPLICIT_QUANTITY_REFERENCE_PREFIXES = (
    "它们",
    "它",
    "该水池",
    "该对象",
    "该实体",
    "该量",
    "该值",
    "该项",
    "此水池",
    "此对象",
    "此实体",
    "此量",
    "此值",
    "此项",
    "上述",
    "前述",
    "刚才那个",
    "刚才的",
    "前面那个",
    "前面的",
    "上一个",
    "前一项",
    "前者",
    "后者",
    "那个",
    "那项",
    "那根",
    "那条",
    "这个",
    "这项",
    "这根",
    "这条",
)
_QUANTITY_MEASURE_LABEL_PATTERN = "|".join(
    sorted(_QUANTITY_MEASURE_LABELS, key=len, reverse=True)
)


def _quantity_measure_labels(
    text: str = "",
    known_labels: tuple[str, ...] = (),
) -> tuple[str, ...]:
    labels = set(_QUANTITY_MEASURE_LABELS)
    labels.update(label for label in known_labels if label)
    degree_measure = rf"[{_CJK_CODEPOINT_RANGES}]{{1,4}}度"
    measure_following = (
        r"(?=(?:\s*(?:是|为|读数|测量|测值|数值|数据|指标|"
        r"合计|总和)|\s*[+-]?\d|当前|现在|变化|如何|几何|多少|"
        r"[的，,：:。；;！？!?]|$))"
    )
    labels.update(
        match.group("label")
        for match in re.finditer(
            rf"的(?P<label>{degree_measure}){measure_following}",
            text,
        )
    )
    labels.update(
        match.group("label")
        for match in re.finditer(
            rf"(?:这边|那边|这里|那里|此处|该处|处)[，,]"
            rf"(?P<label>{degree_measure}){measure_following}",
            text,
        )
    )
    return tuple(sorted(labels, key=lambda label: (-len(label), label)))


def _quantity_measure_pattern(
    text: str = "",
    known_labels: tuple[str, ...] = (),
) -> str:
    return "|".join(
        re.escape(label)
        for label in _quantity_measure_labels(text, known_labels)
    )


def _canonical_quantity_measure_label(label: str) -> str:
    if label in {"体积", "容积", "容量"}:
        return "体积"
    if label in {"时长", "持续时间", "时间"}:
        return "时长"
    if label == "长":
        return "长度"
    if label == "宽":
        return "宽度"
    if label == "高":
        return "高度"
    if label == "深":
        return "深度"
    if label == "重":
        return "重量"
    return label


_QUANTITY_MEASURE_WRAPPERS = (
    "测量读数",
    "读数值",
    "测量值",
    "测量结果",
    "测量数据",
    "读数",
    "数值",
    "测值",
    "结果",
    "数据",
)


def _strip_quantity_measure_wrappers(text: str) -> str:
    value = text.rstrip(" \t:：=的，,、;；")
    while True:
        previous = value
        for wrapper in _QUANTITY_MEASURE_WRAPPERS:
            if value.endswith(wrapper):
                value = value[: -len(wrapper)].rstrip(" 的")
                break
        if value == previous:
            return value


def _reference_feature_filter(text: str) -> str | None:
    if any(cue in text for cue in ("时间", "多久", "多长时间")):
        return "dimension:T"
    if any(cue in text for cue in ("重量", "体重", "多重", "质量")):
        return "dimension:M"
    if any(cue in text for cue in ("体积", "容积", "容量")):
        return "dimension:L^3"
    if any(
        cue in text
        for cue in (
            "长度", "身高", "高度", "宽度", "厚度", "深度",
            "多长", "多高", "多宽", "多深",
        )
    ):
        return "dimension:L"
    return None


def _is_implicit_quantitative_reference(
    text: str,
    known_measure_labels: tuple[str, ...] = (),
) -> bool:
    request_text = re.sub(
        r"^(?:请问|麻烦|请|帮我|查询|查阅|调取|读取|报告|回报|告诉我)+",
        "",
        text.strip(),
    )
    prefix = next(
        (
            item
            for item in _IMPLICIT_QUANTITY_REFERENCE_PREFIXES
            if request_text.startswith(item)
        ),
        None,
    )
    if prefix is None:
        return False
    remainder = request_text[len(prefix) :]
    measure_positions = [
        position
        for label in (
            *_quantity_measure_labels(request_text, known_measure_labels),
            *_REFERENCE_MEASURE_CUES,
        )
        if label and (position := remainder.find(label)) >= 0
    ]
    if not measure_positions:
        return False
    before_measure = remainder[: min(measure_positions)]
    before_measure = re.sub(
        r"(?:的|请问|请|告知|报告|回报|数值|测量值|读数|是|为|如何|怎样|[，,：:？?])",
        "",
        before_measure,
    )
    return not before_measure.strip()


def _quantity_entity_and_measure_label(
    text: str,
    slot: AbstractNumericSlot,
    slots: tuple[AbstractNumericSlot, ...],
) -> tuple[str | None, str | None]:
    text_before_slot = text[: slot.text_start]
    delimiters = tuple(
        re.finditer(r"[，,。；;！？!?：:]", text_before_slot)
    )
    if delimiters:
        final_delimiter = delimiters[-1]
        measure_surface = text_before_slot[final_delimiter.end() :].strip(
            " \t=：:"
        )
        measure_surface = re.sub(
            r"(?:是|为|等于|计作|计|更新为|更正为)$",
            "",
            measure_surface,
        )
        measure_surface = _strip_quantity_measure_wrappers(measure_surface)
        measure_match = re.fullmatch(
            rf"(?:的)?(?P<label>{_quantity_measure_pattern(text)})",
            measure_surface,
        )
        if measure_match is not None:
            entity_start = (
                delimiters[-2].end() if len(delimiters) > 1 else 0
            )
            entity_surface = text_before_slot[
                entity_start : final_delimiter.start()
            ]
            entity_surface = re.sub(
                r"^(?:关于|针对|在|于|对|就)",
                "",
                entity_surface,
            )
            entity_surface = re.sub(
                r"(?:这边|那边|这里|那里|此处|该处|处)$",
                "",
                entity_surface,
            )
            entity_surface = entity_surface.strip(
                " \t:：=的，,、;；。—–-「」『』“”‘’\"'（）()【】[]"
            )
            if re.fullmatch(
                rf"[A-Za-z][A-Za-z0-9_-]*|[{_CJK_CODEPOINT_RANGES}]{{1,12}}",
                entity_surface,
            ):
                return entity_surface, measure_match.group("label")

    boundary = max(
        (
            match.end()
            for match in re.finditer(r"[，,。；;！？!?]", text[: slot.text_start])
        ),
        default=0,
    )
    previous_slots = [
        item.text_end
        for item in slots
        if item.text_end <= slot.text_start
        and item.text_end > boundary
    ]
    if previous_slots:
        boundary = max(previous_slots)
    prefix = text[boundary : slot.text_start].strip(" \t:：=的，,、")
    measure_label: str | None = None
    structurally_split_label = False
    if (
        boundary
        and not previous_slots
        and text[boundary - 1 : boundary] in {"，", ","}
    ):
        segment_start = max(
            (
                match.end()
                for match in re.finditer(
                    r"[，,。；;！？!?：:]",
                    text[: boundary - 1],
                )
            ),
            default=0,
        )
        label_segment = text[segment_start : boundary - 1].strip(
            " \t:：=的，,、"
        )
        label_core = _strip_quantity_measure_wrappers(label_segment)
        label_match = re.search(
            rf"(?:的)?(?P<label>{_quantity_measure_pattern(text)})$",
            label_core,
        )
        if label_match is None:
            label_match = re.search(
                rf"的(?P<label>[{_CJK_CODEPOINT_RANGES}]{{1,4}})$",
                label_core,
            )
        if label_match is not None and label_core[: label_match.start()].strip(
            " \t:：=的，,、"
        ):
            entity_prefix = label_core[: label_match.start()].strip(
                " \t:：=的，,、"
            )
            measure_label = label_match.group("label")
            prefix = entity_prefix
            boundary = segment_start
            structurally_split_label = True
        elif label_core in _QUANTITY_MEASURE_LABELS:
            preceding_delimiters = tuple(
                re.finditer(r"[，,。；;！？!?：:]", text[:segment_start])
            )
            entity_start = (
                preceding_delimiters[-2].end()
                if len(preceding_delimiters) > 1
                else 0
            )
            entity_prefix = text[entity_start:segment_start].strip(
                " \t:：=的，,、"
            )
            if entity_prefix:
                measure_label = label_core
                prefix = entity_prefix
                boundary = 0
                structurally_split_label = True
    if (
        boundary
        and not previous_slots
        and not any(item.text_end <= slot.text_start for item in slots)
        and text[boundary - 1 : boundary] in {"，", ","}
        and re.fullmatch(
            rf"[{_CJK_CODEPOINT_RANGES}]{{1,12}}|[A-Za-z][A-Za-z0-9_-]*",
            prefix,
        )
        and re.search(r"[：:]", text[: boundary - 1])
    ):
        preceding_boundary = max(
            (
                match.end()
                for match in re.finditer(r"[：:]", text[: boundary - 1])
            ),
            default=None,
        )
        if preceding_boundary is not None:
            entity_prefix = text[preceding_boundary : boundary - 1].strip(
                " \t:：=的，,、"
            )
        else:
            entity_prefix = ""
        if entity_prefix:
            measure_label = prefix
            prefix = entity_prefix
            boundary = preceding_boundary
            structurally_split_label = True
    if (
        not structurally_split_label
        and _strip_quantity_measure_wrappers(prefix) in _QUANTITY_MEASURE_LABELS
        and boundary
    ):
        preceding_boundary = max(
            (
                match.start()
                for match in re.finditer(
                    r"[，,。；;！？!?：:]",
                    text[:boundary],
                )
            ),
            default=None,
        )
        if preceding_boundary is not None:
            measure_label = _strip_quantity_measure_wrappers(prefix)
            prefix = text[:preceding_boundary].strip(
                " \t:：=的，,、"
            )
            boundary = 0
            structurally_split_label = True
    while True:
        previous_prefix = prefix
        prefix = re.sub(
            r"(?:(?:作用在|作用于|作用|位于|来自|对应|分别为|分别是|"
            r"等于|为|是|有|给出|已知|经测量|测量|量出来|量得|测得|"
            r"取值|记|计作))+$",
            "",
            prefix,
        )
        prefix = re.sub(
            r"(?:更新|更正|修正|修订|调整|改|覆盖|变更)$",
            "",
            prefix,
        )
        for cue, _ in _MEASUREMENT_TIMEPOINTS:
            if prefix.endswith(cue):
                prefix = prefix[: -len(cue)].rstrip(" 的")
        label_core = _strip_quantity_measure_wrappers(prefix)
        label_match = (
            None
            if structurally_split_label
            else re.search(
                rf"(?:的)?(?P<label>{_quantity_measure_pattern(text)})$",
                label_core,
            )
        )
        if label_match is None and not structurally_split_label:
            label_match = re.search(
                rf"的(?P<label>[{_CJK_CODEPOINT_RANGES}]{{1,4}})$",
                label_core,
            )
        if label_match is not None:
            measure_label = label_match.group("label")
            prefix = prefix[: label_match.start()]
        prefix = re.sub(
            rf"的[{_CJK_CODEPOINT_RANGES}]{{1,5}}$",
            "",
            prefix,
        )
        prefix = prefix.strip(
            " \t:：=的，,、;；。—–-「」『』“”‘’\"'（）()【】[]"
        )
        if prefix == previous_prefix:
            break

    prefix = re.sub(r"^(?:对比|拿来对照|与之对照)", "", prefix)
    prefix = re.sub(
        r"^(?:上次|之前|此前|前面)(?:说|提到|提过|提及)?的?",
        "",
        prefix,
    )
    prefix = re.sub(
        r"^(?:留心|注意|留意|提醒|说一下|告诉你一个数据|告诉你|"
        r"请记住|记住|记一下|记一笔|数据点|数据)[：:，,、]?",
        "",
        prefix,
    )
    prefix = re.sub(
        r"^(?:留心|注意|留意|提醒|说一下|告诉你一个数据|告诉你|"
        r"记一笔|备个案|数据点|时长测定|时长测量|归档条目|归档记录|档案载入|档案记录|"
        r"存档条目|存档记录|备个案|备案|新数据|新记录|新测量|"
        r"档案|存档|更正|修正|更新|"
        r"测量记录|量测结果|测量结果|参数记录|条目记录|记录结果|记录一下|"
        r"记录一笔|记录|登记|录入|载入|数据点|数据记录|数据|资料)"
        r"[：:，,、\s〔【《（(]*",
        "",
        prefix,
    )
    prefix = re.sub(
        r"(?:一开始|开始时|起初|最初)$",
        "",
        prefix,
    )
    prefix = re.sub(
        r"(?:一开始(?:只|有|只有|为|是)?|起初(?:只有|为|是)?|"
        r"最初(?:只有|为|是)?|初始(?:读数|测值|数值|值)?|"
        r"起始(?:读数|测值|数值|值)?|起测(?:读数|测值|数值|值)?|"
        r"初读数|开端(?:读数|测值|数值|值))$",
        "",
        prefix,
    )
    if not measure_label and re.match(
        r"^(?:随后|继而|接着|之后|然后|后来|紧接着|旋即|转而|再)",
        prefix,
    ):
        return None, measure_label
    for cue, _ in _MEASUREMENT_TIMEPOINTS:
        if prefix.startswith(cue):
            prefix = prefix[len(cue) :].lstrip(" 的")
        if prefix.endswith(cue):
            prefix = prefix[: -len(cue)].rstrip(" 的")
    prefix = re.sub(
        r"^(?:那根|这根|一根|该根|那条|这条|一条|那块|这块|一块|"
        r"那个|这个|那袋|这袋|一袋|那只|这只|那瓶|这瓶|那把|这把|"
        r"那份|这份|那段|这段|那张|这张|那座|这座|那辆|这辆|那台|这台)",
        "",
        prefix,
    ).strip(" \t:：=的，,、〔〕【】《》〈〉（）()—–-")
    prefix = re.sub(r"^(?:其中|内含|包含|包括|由|其)", "", prefix).strip(
        " \t:：=的，,、"
    )
    for descriptor in sorted(
        _GENERIC_QUANTITY_ROLE_DESCRIPTORS,
        key=len,
        reverse=True,
    ):
        if prefix == descriptor:
            return None, measure_label
        if prefix.endswith(descriptor):
            prefix = prefix[: -len(descriptor)].rstrip(" 的")
            break
    prefix = prefix.strip(
        " \t:：=的，,、;；。—–-「」『』“”‘’\"'（）()【】[]"
    )
    prefix = re.sub(
        r"^(?:留心|注意|留意|提醒|说一下|告诉你一个数据|告诉你|"
        r"记一笔|备个案|数据点|档案载入|档案记录|存档条目|存档记录|备个案|备案|"
        r"新数据|新记录|新测量|档案|存档|"
        r"测量记录|量测结果|测量结果|参数记录|记录结果|记录一下|"
        r"记录一笔|记录|登记|录入|载入|数据点|数据记录|数据|资料)"
        r"[：:，,、\s]*",
        "",
        prefix,
    )
    prefix = re.sub(
        r"^(?:请|麻烦|烦请)?(?:把|将)?"
        r"(?:记录|存档|归档|登记|录入|载入|测量|量测|测定|观测|采集|检测)"
        r"(?:一下|一笔|条目|记录|结果|数据|信息|完成)?"
        r"[：:，,、\s〔【《（(]+",
        "",
        prefix,
    )
    prefix = re.sub(
        r"(?:进行|执行|记录|存档|归档|登记|录入|测量|量测|测定|观测|采集|检测)$",
        "",
        prefix,
    )
    prefix = re.sub(
        r"(?:这个|该|当前|此|那|这)"
        r"(?:样本|对象|实体|物体|材料|标本|工件)(?:上|中|内)?$",
        "",
        prefix,
    )
    prefix = re.sub(r"(?:这边|那边|这里|那里|此处|该处|处)$", "", prefix)
    prefix = re.sub(r"^(?:在|于|对|就|关于|针对)", "", prefix)
    entity_pattern = (
        rf"(?:[A-Za-z][A-Za-z0-9_-]*|[{_CJK_CODEPOINT_RANGES}]{{1,12}})"
    )
    bracketed_entity = re.search(
        rf"[〔【《〈（(](?P<entity>{entity_pattern})[〕】》〉）)]",
        prefix,
    )
    if bracketed_entity is not None:
        prefix = bracketed_entity.group("entity")
    else:
        header, separator, candidate = prefix.rpartition("：")
        if not separator:
            header, separator, candidate = prefix.rpartition(":")
        candidate = candidate.strip(
            " \t:：=的，,、;；。—–-〔〕【】《》〈〉「」『』“”‘’\"'（）()[]"
        )
        if (
            separator
            and re.fullmatch(entity_pattern, candidate)
            and any(
                cue in header
                for cue in (
                    "档案",
                    "存档",
                    "归档",
                    "测量",
                    "复测",
                    "复核",
                    "记录",
                    "登记",
                    "录入",
                    "采集",
                    "检测",
                    "量测",
                    "测定",
                    "数据",
                    "资料",
                    "备个案",
                    "备案",
                    "参数",
                    "条目",
                )
            )
        ):
            prefix = candidate
    if prefix in _GENERIC_QUANTITY_ROLE_DESCRIPTORS or prefix in {
        "",
        "一",
        "其",
        "这",
        "那",
        "该",
        "此",
        "某",
        "另",
    }:
        return None, measure_label
    if not prefix or prefix in {
        "长度", "身高", "体重", "质量", "重量", "体积", "容量",
        "宽度", "高度", "厚度", "深度", "面积", "速度", "时间",
        "温度", "功率", "电压", "电流", "电阻", "硬度", "浊度",
        "密度", "角度", "数量", "数值",
    }:
        return None, measure_label
    prefix = prefix.strip(
        " \t:：=的，,、;；。—–-〔〕【】《》〈〉「」『』“”‘’\"'（）()[]"
    )
    if not prefix:
        return None, measure_label
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", prefix) or re.search(
        rf"[{_CJK_CODEPOINT_RANGES}]", prefix
    ):
        return prefix, measure_label
    return None, measure_label


def _quantity_surface_spans(
    text: str,
    slot: AbstractNumericSlot,
    entity: str | None,
    measure_label: str | None,
) -> dict[str, object]:
    limit = min(slot.text_start, len(text))
    measure_span: tuple[int, int] | None = None
    if measure_label:
        measure_matches = tuple(
            re.finditer(re.escape(measure_label), text[:limit])
        )
        if measure_matches:
            measure_span = measure_matches[-1].span()

    entity_span: tuple[int, int] | None = None
    if entity:
        entity_limit = measure_span[0] if measure_span is not None else limit
        entity_matches = tuple(
            re.finditer(re.escape(entity), text[:entity_limit])
        )
        if entity_matches:
            entity_span = entity_matches[-1].span()

    core_spans = sorted(
        span
        for span in (entity_span, measure_span, (slot.text_start, slot.text_end))
        if span is not None
    )
    wrappers: list[dict[str, int]] = []
    cursor = 0
    for start, end in core_spans:
        if cursor < start:
            wrappers.append({"start": cursor, "end": start})
        cursor = max(cursor, end)
    if cursor < len(text):
        wrappers.append({"start": cursor, "end": len(text)})
    return {
        "raw_surface_span": {"start": 0, "end": len(text)},
        "stripped_wrapper_spans": wrappers,
        "raw_entity_span": (
            {"start": entity_span[0], "end": entity_span[1]}
            if entity_span is not None
            else None
        ),
        "raw_measure_span": (
            {"start": measure_span[0], "end": measure_span[1]}
            if measure_span is not None
            else None
        ),
        "value_unit_span": {
            "start": slot.text_start,
            "end": slot.text_end,
        },
        "entity_span_matches_alias": (
            entity_span is not None
            and text[entity_span[0] : entity_span[1]] == entity
        ),
        "measure_span_matches_label": (
            measure_span is not None
            and text[measure_span[0] : measure_span[1]] == measure_label
        ),
    }


def _measurement_timepoint_rank(text: str) -> int | None:
    matches = (
        (match.start(), -len(cue), rank)
        for cue, rank in _MEASUREMENT_TIMEPOINTS
        if (match := re.search(re.escape(cue), text)) is not None
    )
    selected = min(matches, default=None)
    return selected[2] if selected is not None else None


_ENTITY_LEFT_CONTEXTS = (
    "那根", "这根", "一根", "该根", "那条", "这条", "一条",
    "那块", "这块", "一块", "那个", "这个", "那袋", "这袋",
    "一袋", "那只", "这只", "那瓶", "这瓶", "那把", "这把",
    "那份", "这份", "那段", "这段", "那张", "这张", "那座",
    "这座", "那辆", "这辆", "那台", "这台", "上次说的",
    "上次提到的", "之前说的", "之前提到的", "前面说的",
    "前面提到的", "此前说的", "此前提到的", "说的", "提到的",
    "提及的", "的", "把", "将", "和", "与", "及", "以及",
)
_ENTITY_RIGHT_CONTEXTS = (
    "的", "和", "与", "及", "以及", "合", "总", "共",
    "两者", "二者", "两个", "它们", "它们俩",
    "最近的", "最新的", "当前的", "目前的",
    "吗",
    "长度", "长", "宽度", "宽", "高度", "身高", "高", "深度",
    "深", "厚度", "厚", "重量", "体重", "质量", "体积", "容量",
    "面积", "速度", "时间", "温度", "湿度", "硬度", "浊度",
    "密度", "角度", "功率", "电压", "电流", "电阻", "数量",
    "数值", "值", "多长", "多宽", "多高", "多深", "多重",
    "是多少", "现在", "目前", "如今", "变化",
)
_GENERIC_QUANTITY_ROLE_DESCRIPTORS = (
    "整体", "总体", "全部", "全体", "总量", "总数", "总和", "总计",
    "合计", "共计", "总容量", "总额", "部分", "组件", "构件", "成分",
    "组分", "组成项", "构成项", "构成成分", "组成成分", "分量", "份额",
    "子项", "子成分", "局部", "分项",
)


def _entity_alias_is_mentioned(
    text: str,
    alias: str,
    allow_unlisted_left_context: bool = False,
) -> bool:
    for match in re.finditer(re.escape(alias), text):
        start, end = match.span()
        left_char = text[start - 1] if start else ""
        right = text[end:]
        right_char = right[:1]
        if any(
            label != alias
            and label.startswith(alias)
            and text.startswith(label, start)
            for label in _QUANTITY_MEASURE_LABELS
        ):
            continue
        if alias[:1].isascii() and alias[:1].isalnum():
            if left_char and (left_char.isascii() and (left_char.isalnum() or left_char == "_")):
                continue
        elif left_char and _is_cjk_character(left_char):
            context = text[:start]
            if (
                not allow_unlisted_left_context
                and not any(
                    context.endswith(item) for item in _ENTITY_LEFT_CONTEXTS
                )
            ):
                continue
        if alias[-1:].isascii() and alias[-1:].isalnum():
            if right_char and (right_char.isascii() and (right_char.isalnum() or right_char == "_")):
                continue
        elif right_char and _is_cjk_character(right_char):
            if not any(right.startswith(item) for item in _ENTITY_RIGHT_CONTEXTS):
                continue
        return True
    return False


def _explicit_aggregate_entities(text: str) -> tuple[str, ...]:
    aggregate_target = re.search(
        rf"(?P<label>{_quantity_measure_pattern(text)})"
        r"(?:的)?(?:总和|合计|总计|汇总|共计|之和|合起来|加起来|"
        r"相加|加在一起|求和|加总|合算|一并计算|一并统计|合并统计|"
        r"\b(?:total|sum)\b)",
        text,
        flags=re.IGNORECASE,
    )
    if aggregate_target is not None:
        entity_list = text[: aggregate_target.start()]
        boundary = max(
            (
                match.end()
                for match in re.finditer(r"[。；;！？!?]", entity_list)
            ),
            default=0,
        )
        entity_list = entity_list[boundary:].strip(" \t:：=的，,、")
        list_prefixes = (
            "之前那组",
            "之前那对",
            "此前那组",
            "此前那对",
            "先前那组",
            "先前那对",
            "早前那组",
            "早前那对",
            "此前说的",
            "此前提到的",
            "此前记录的",
            "之前记录的",
            "之前提到的",
            "先前说的",
            "先前记录的",
            "先前提到的",
            "早先记录的",
            "早前给出的",
            "早前提到的",
            "早前说的",
            "前面登记的",
            "前面提到的",
            "前面记录的",
            "此前登记的",
            "此前提到的",
            "此前记录的",
            "先前登记的",
            "先前提到的",
            "先前记录的",
            "前文所述",
            "前文提到的",
            "前述",
            "求出",
            "求一下",
            "计算一下",
            "计算",
            "请问",
            "麻烦",
            "请",
            "帮我",
            "求",
            "把",
            "将",
        )
        while True:
            prefix = next(
                (item for item in list_prefixes if entity_list.startswith(item)),
                None,
            )
            if prefix is None:
                break
            entity_list = entity_list[len(prefix) :].lstrip(
                " \t:：=的，,、"
            )
        entity_list = re.sub(
            r"(?:两者|二者|两个|它们俩|它们)(?:的)?\s*$",
            "",
            entity_list,
        ).strip(" \t:：=的，,、")
        entities = []
        for segment in re.split(r"以及|和|与|及|、|[,，]", entity_list):
            candidate = segment.strip(" \t:：=的，,、")
            candidate = re.sub(
                r"(?:两者|二者|两个|它们俩|它们)(?:的)?$",
                "",
                candidate,
            ).strip(" \t:：=的，,、")
            match = re.fullmatch(
                rf"[{_CJK_CODEPOINT_RANGES}]{{1,16}}|"
                r"[A-Za-z][A-Za-z0-9_-]*",
                candidate,
            )
            if match is None:
                continue
            entity = match.group()
            if (
                entity not in _GENERIC_QUANTITY_ROLE_DESCRIPTORS
                and entity not in _QUANTITY_MEASURE_LABELS
                and not entity.startswith(("其", "它", "这些", "那些"))
            ):
                entities.append(entity)
        if entities:
            return tuple(dict.fromkeys(entities))

    candidates: list[str] = []
    connectors = re.finditer(r"以及|和|与|及|、|[,，]", text)
    prefixes = tuple(
        sorted(
            (
                *_ENTITY_LEFT_CONTEXTS,
                "早前给出的",
                "早前提到的",
                "早前说的",
                "前面登记的",
                "前面提到的",
                "前面记录的",
                "此前登记的",
                "先前登记的",
                "先前记录的",
                "先前提到的",
                "之前记录的",
                "之前提到的",
                "之前那对",
                "此前说的",
                "此前提到的",
                "此前记录的",
                "先前说的",
                "前文所述",
                "前文提到的",
                "前述",
                "早先记录的",
            ),
            key=len,
            reverse=True,
        )
    )
    for connector in connectors:
        if connector.group() in {"、", ",", "，"}:
            left_context = text[: connector.start()]
            if re.search(r"以及|和|与|及|、|[,，]", left_context):
                continue
        if connector.group() == "和" and text[: connector.start()].endswith("总"):
            continue
        left_start = max(
            (
                match.end()
                for match in re.finditer(r"[，,。；;！？!?]", text[: connector.start()])
            ),
            default=0,
        )
        left = text[left_start : connector.start()].strip(" \t:：=的，,、")
        while True:
            prefix = next(
                (item for item in prefixes if left.startswith(item)),
                None,
            )
            if prefix is None:
                break
            left = left[len(prefix) :].lstrip(" \t:：=的，,、")

        right_end = re.search(
            r"[，,。；;！？!?]",
            text[connector.end() :],
        )
        right_end_position = (
            connector.end() + right_end.start()
            if right_end is not None
            else len(text)
        )
        right = text[connector.end() : right_end_position].strip(
            " \t:：=的，,、"
        )

        left_match = re.search(
            rf"(?P<entity>[A-Za-z][A-Za-z0-9_-]*|[{_CJK_CODEPOINT_RANGES}]{{1,12}})$",
            left,
        )
        right_match = re.match(
            rf"(?P<entity>[A-Za-z][A-Za-z0-9_-]*|[{_CJK_CODEPOINT_RANGES}]{{1,12}}?)"
            r"(?=的|[,，。；;！？!?]|合起来|合并|总和|总计|合计|共计|"
            r"一共|它们|它|$)",
            right,
        )
        for match in (left_match, right_match):
            if match is None:
                continue
            entity = match.group("entity")
            if entity in _GENERIC_QUANTITY_ROLE_DESCRIPTORS:
                continue
            if entity in _QUANTITY_MEASURE_LABELS or entity in {
                "它",
                "它们",
                "他们",
                "这些",
                "那些",
                "多少",
                "几",
                "总和",
                "总计",
                "合计",
                "共计",
            }:
                continue
            if (
                any(marker in entity for marker in ("以及", "和", "与", "及", "、", ",", "，"))
                or entity.startswith(("其", "它", "他们", "这些", "那些"))
                or any(label in entity for label in _QUANTITY_MEASURE_LABELS)
            ):
                continue
            candidates.append(entity)
    return tuple(dict.fromkeys(candidates))


def _comparison_relation(text: str, end: int) -> ComparisonRelation:
    predicate = re.split(r"[，,。！？!?]", text[end:], maxsplit=1)[0]
    query = re.search(r"多少|几(?:个|米|厘米|元|岁)?", predicate)
    if query is not None:
        predicate = predicate[: query.start()]
    if any(cue in predicate for cue in _LOWER_COMPARATIVE_CUES):
        return ComparisonRelation.LESS_THAN
    return ComparisonRelation.GREATER_THAN


def _change_direction_from_text(
    text: str,
) -> tuple[ChangeDirection | None, str | None]:
    increased = tuple(cue for cue in _INCREASE_CUES if cue in text)
    decreased = tuple(cue for cue in _DECREASE_CUES if cue in text)
    if increased and not decreased:
        return ChangeDirection.INCREASE, None
    if decreased and not increased:
        return ChangeDirection.DECREASE, None
    if increased or decreased:
        return None, None

    morphemes = tuple(
        (morpheme, direction)
        for morpheme, direction in _CHANGE_MORPHEMES.items()
        if morpheme in text
    )
    directions = {direction for _, direction in morphemes}
    if len(directions) == 1:
        direction = next(iter(directions))
        matched = ",".join(
            morpheme
            for morpheme, candidate in morphemes
            if candidate is direction
        )
        return direction, f"trend_morpheme:{matched}:{direction.value}"
    if morphemes:
        return None, None

    feature_morphemes = tuple(
        (morpheme, ChangeDirection.INCREASE)
        for morpheme in _INCREASE_DIRECTION_FEATURES
        if morpheme in text
    ) + tuple(
        (morpheme, ChangeDirection.DECREASE)
        for morpheme in _DECREASE_DIRECTION_FEATURES
        if morpheme in text
    )
    directions = {direction for _, direction in feature_morphemes}
    if len(directions) != 1:
        return None, None
    direction = next(iter(directions))
    matched = ",".join(
        morpheme
        for morpheme, candidate in feature_morphemes
        if candidate is direction
    )
    return direction, f"trend_direction_feature:{matched}:{direction.value}"


def _has_directional_change_signal(text: str) -> bool:
    return any(cue in text for cue in (*_INCREASE_CUES, *_DECREASE_CUES)) or any(
        morpheme in text
        for morpheme in (
            set(_CHANGE_MORPHEMES)
            | _INCREASE_DIRECTION_FEATURES
            | _DECREASE_DIRECTION_FEATURES
        )
    )


def _change_query_intent(
    text: str,
) -> tuple[ChangeDirection | None, bool]:
    magnitude_requested = any(cue in text for cue in _CHANGE_MAGNITUDE_CUES)
    if not magnitude_requested:
        return None, False
    direction, _ = _change_direction_from_text(text)
    if direction is None:
        if re.search(r"(?:更?高(?:出)?|低(?:于|出)?)\s*(?:多少|几)", text):
            direction = (
                ChangeDirection.INCREASE
                if "高" in text
                else ChangeDirection.DECREASE
            )
    return direction, True


def _has_directed_comparison_query(text: str) -> bool:
    return re.search(
        r"(?:比起|相比|相较|相对于|(?<!对)比)"
        r"[^，,。！？!?]{0,16}"
        r"(?:更|较)?(?:高|低|长|短|深|浅|重|轻|多|少|大|小|快|慢)"
        r"(?:出|了)?\s*(?:多少|几(?:何)?|多大|几(?:米|厘米|个|元|岁))",
        text,
    ) is not None


def _is_change_quantity_reference(text: str) -> bool:
    if any(
        cue in text
        for cue in (
            "变化量",
            "净变化",
            "净变动",
            "净差",
            "改变量",
            "变动量",
            "变化幅度",
            "变动幅度",
            "变了多少",
        )
    ):
        return True
    return bool(
        re.search(
            r"(?:变化|改变|变动)(?:了|的)?"
            r"(?:幅度|数量|数值|值|量)?(?:是|为)?(?:多少|多大)",
            text,
        )
        or re.search(
            r"(?:变了|变化了|改了|改变了?|变动了?)"
            r"(?:幅度|数量|数值|值|量)?(?:是|为)?(?:多少|几|多大)",
            text,
        )
        or re.search(
            r"(?:前后|先后).{0,8}(?:相差|差值|差量|变化|改变|变动)",
            text,
        )
        or re.search(
            r"(?:最终|终值|末值|末尾|终点|结束时|收尾时|期末)"
            r"(?:与|相对|较|对照|相比)"
            r"(?:起点|起始(?:值)?|初值|基线|开场|开始)"
            r"(?:的)?(?:净)?(?:相差|差值|差量|变化|变动)"
            r"(?:是|为)?(?:多少|几|多大|几何)",
            text,
        )
    )


def _change_measure_from_text(text: str) -> ChangeMeasure:
    if any(
        cue in text
        for cue in (
            "净变化",
            "净变动",
            "净差",
            "净增",
            "净升",
            "净上升",
            "净增高",
            "合共净",
            "全程净",
        )
    ):
        return ChangeMeasure.NET
    if any(
        cue in text
        for cue in (
            "累计",
            "累积",
            "一共",
            "合共",
            "总共",
            "总计",
            "总上升",
            "总下降",
            "总增加",
            "总减少",
            "总上升幅度",
            "总下降幅度",
        )
    ):
        return ChangeMeasure.CUMULATIVE_DIRECTIONAL
    return ChangeMeasure.NET


def _endpoint_comparison_direction(text: str) -> ChangeDirection | None:
    increased = re.search(
        r"(?:最终|末尾|末尾时|结束时|结尾|终了|收束时)"
        r".{0,8}(?:比|较).{0,8}(?:最初|起始(?:值)?|开头|开场)"
        r".{0,4}(?:更)?(?:高|多|长|大)",
        text,
    )
    if increased:
        return ChangeDirection.INCREASE
    decreased = re.search(
        r"(?:最终|末尾|末尾时|结束时|结尾|终了|收束时)"
        r".{0,8}(?:比|较).{0,8}(?:最初|起始(?:值)?|开头|开场)"
        r".{0,4}(?:更)?(?:低|少|短|小)",
        text,
    )
    return ChangeDirection.DECREASE if decreased else None


def _ratio_entity_label(text: str) -> str | None:
    segment = re.split(r"[，,。；;！？!?]", text)[-1]
    segment = _ABSTRACT_QUANTITY_PATTERN.sub(" ", segment)
    segment = re.sub(_SHADOW_NUMBER, " ", segment)
    segment = re.sub(
        r"(?:的)?(?:倍数|比例|比值)(?:关系)?"
        r"(?:如何|怎样|怎么样|几何|是多少|为多少|是几|多少)?\s*$",
        "",
        segment,
    )
    segment = re.sub(
        r"^(?:已知|那么|则|求|计算|请问|请|问)\s*",
        "",
        segment,
    )
    segment = segment.strip(" \t:：=的")
    for descriptor in sorted(_RATIO_ROLE_DESCRIPTORS, key=len, reverse=True):
        if segment.endswith(descriptor):
            segment = segment[: -len(descriptor)].rstrip(" 的")
            break
    segment = segment.rstrip(" 的值为是占")
    matches = tuple(
        re.finditer(
            rf"[A-Za-z][A-Za-z0-9_-]*|[{_CJK_CODEPOINT_RANGES}]{{1,12}}",
            segment,
        )
    )
    return matches[-1].group() if matches else None


def _ratio_reference_slot(
    label: str,
    slots: tuple[AbstractNumericSlot, ...],
) -> AbstractNumericSlot | None:
    if len(slots) != 2:
        return None
    ordered = tuple(sorted(slots, key=lambda slot: slot.text_start))
    references = {
        "前者": 0,
        "前一个": 0,
        "前项": 0,
        "前者量": 0,
        "后者": 1,
        "后一个": 1,
        "后项": 1,
        "后者量": 1,
    }
    index = references.get(label)
    if index is None or index >= len(ordered):
        return None
    return ordered[index]


class InputSemanticParser:
    def parse(self, text: str) -> InputInterpretation:
        normalized = _normalize_input_surface(text)
        unit_conversions = _extract_text_unit_conversions(normalized)
        semantic_text = _masked_conversion_text(normalized, unit_conversions)
        extracted = _extract_abstract_slots(semantic_text)
        slots = extracted if extracted is not None else ()
        number_matches = list(re.finditer(_SHADOW_NUMBER, semantic_text))
        if (
            extracted is None
            and self._has_trend_structure(semantic_text, number_matches)
            and not any(
                _has_known_unit_after(semantic_text, number)
                for number in number_matches
            )
        ):
            slots = _make_scalar_slots(semantic_text, number_matches)

        part_whole_premises = self._part_whole_premises(semantic_text, slots)
        trend = self._trend_assertion(semantic_text, slots, number_matches)
        directional_sequence = (
            trend is not None and trend[0].is_delta_sequence
        )
        unresolved_change_sequence = (
            trend is None
            and _has_partial_change_sequence(
                semantic_text,
                slots,
            )
            and (
                _is_change_quantity_reference(semantic_text)
                or _change_query_intent(semantic_text)[1]
                or _is_final_value_query(semantic_text)
            )
        )

        assertions: list[SemanticAssertion] = []
        selected: list[str] = []
        resolution_evidence: list[str] = []
        difference_requested = False

        if trend is not None:
            assertion, selected_ids, evidence = trend
            assertions.append(assertion)
            selected.extend(selected_ids)
            if evidence is not None:
                resolution_evidence.append(evidence)

        part_whole = (
            None
            if directional_sequence
            else self._part_whole_assertion(semantic_text, slots)
        )
        if part_whole is not None:
            assertion, selected_ids, evidence = part_whole
            assertions.append(assertion)
            selected.extend(selected_ids)
            if evidence is not None:
                resolution_evidence.append(evidence)
        elif not directional_sequence:
            ratio = self._ratio_assertion(semantic_text, slots)
            if ratio is not None:
                assertions.append(ratio)
                selected.extend((ratio.numerator_slot, ratio.denominator_slot))
                resolution_evidence.append(
                    "ratio_roles:numerator="
                    f"{ratio.numerator_slot};denominator={ratio.denominator_slot}"
                )

        comparison = (
            None
            if directional_sequence
            else self._comparison_assertion(semantic_text, slots)
        )
        if comparison is not None:
            assertion, selected_ids, difference_requested = comparison
            assertions.append(assertion)
            selected.extend(selected_ids)
        elif not assertions and not directional_sequence:
            difference = self._comparative_difference_assertion(
                semantic_text,
                slots,
            )
            if difference is None:
                difference = self._unanchored_difference_assertion(
                    semantic_text,
                    slots,
                )
            if difference is not None:
                assertions.append(difference)
                selected.extend((difference.left_slot, difference.right_slot))
                difference_requested = True
        if (
            not assertions
            and not unresolved_change_sequence
            and not directional_sequence
        ):
            summed = self._sum_assertion(semantic_text, slots)
            if summed is not None:
                assertions.append(summed)
                selected.extend(summed.addend_slots)
                resolution_evidence.append(
                    "sum_operands:" + ",".join(summed.addend_slots)
                )
        if unresolved_change_sequence:
            resolution_evidence.append("change_sequence_unresolved")

        selected_ids = tuple(dict.fromkeys(selected))
        excluded_ids = (
            tuple(
                slot.slot_id
                for slot in slots
                if slot.slot_id not in selected_ids
            )
            if assertions
            else ()
        )
        declaration_slot_ids = _declarative_observation_slot_ids(
            semantic_text,
            slots,
            tuple(assertions),
            difference_requested,
        )
        role_binding = _resolve_semantic_role_binding(
            tuple(assertions) + part_whole_premises,
            slots,
        )
        role_binding_state = role_binding.status.value
        if (
            not assertions
            and len(part_whole_premises) > 1
            and _is_ratio_question(semantic_text)
        ):
            role_binding_state = _RoleBindingStatus.AMBIGUOUS.value
        return InputInterpretation(
            normalized_text=normalized,
            slots=slots,
            semantics=InputSemantics(
                assertions=tuple(assertions),
                selected_slot_ids=selected_ids,
                excluded_slot_ids=excluded_ids,
                difference_requested=difference_requested,
                resolution_evidence=tuple(resolution_evidence),
                premise_assertions=part_whole_premises,
                role_binding_state=role_binding_state,
                declaration_slot_ids=declaration_slot_ids,
            ),
            unit_conversions=unit_conversions,
        )

    @staticmethod
    def _trend_assertion(
        text: str,
        slots: tuple[AbstractNumericSlot, ...],
        numbers: list[re.Match[str]],
    ) -> tuple[ChangeDirectionAssertion, tuple[str, ...], str | None] | None:
        delta_sequence = InputSemanticParser._delta_sequence_assertion(
            text,
            slots,
            numbers,
        )
        if delta_sequence is not None:
            return delta_sequence
        if len(numbers) < 2:
            return None
        path_slots = tuple(
            _slot_at_start(slots, number.start()) for number in numbers
        )
        if any(slot is None for slot in path_slots):
            return None
        concrete_path = tuple(
            slot for slot in path_slots if slot is not None
        )
        if any(
            slot.feature != concrete_path[0].feature
            for slot in concrete_path[1:]
        ):
            return None
        first_number = numbers[0]
        if not _has_trend_baseline(text, first_number.start()):
            return None
        directions = []
        for before_slot, after_slot in zip(concrete_path, concrete_path[1:]):
            transition = text[before_slot.text_end : after_slot.text_start]
            if not any(marker in transition for marker in _TREND_END_MARKERS):
                return None
            direction, _ = _change_direction_from_text(transition)
            if direction is None:
                if (
                    len(concrete_path) != 2
                    or before_slot.unit != after_slot.unit
                    or before_slot.value == after_slot.value
                    or not any(
                        marker in transition
                        for marker in (
                            "改为",
                            "改成",
                            "更正为",
                            "修订为",
                            "调整为",
                        )
                    )
                ):
                    return None
                requested_direction, magnitude_requested = _change_query_intent(
                    text[after_slot.text_end :]
                )
                final_value_requested = _is_final_value_query(
                    text[after_slot.text_end :]
                )
                if not magnitude_requested and not final_value_requested:
                    return None
                direction = (
                    ChangeDirection.INCREASE
                    if after_slot.value > before_slot.value
                    else ChangeDirection.DECREASE
                )
                measure = _change_measure_from_text(
                    text[after_slot.text_end :]
                )
                assertion = ChangeDirectionAssertion(
                    before_slot=before_slot.slot_id,
                    after_slot=after_slot.slot_id,
                    direction=direction,
                    requested_direction=requested_direction,
                    magnitude_requested=magnitude_requested,
                    waypoint_slots=(
                        before_slot.slot_id,
                        after_slot.slot_id,
                    ),
                    measure=measure,
                    final_value_requested=final_value_requested,
                )
                return (
                    assertion,
                    (before_slot.slot_id, after_slot.slot_id),
                    f"explicit_endpoint_change:{direction.value}",
                )
            directions.append(direction)
        if not directions:
            return None
        suffix = text[concrete_path[-1].text_end :]
        requested_direction, magnitude_requested = _change_query_intent(suffix)
        final_value_requested = _is_final_value_query(suffix)
        measure = _change_measure_from_text(
            suffix
        )
        evidence = None
        if len(directions) == 1:
            transition = text[
                concrete_path[0].text_end : concrete_path[1].text_start
            ]
            _, evidence = _change_direction_from_text(transition)
        else:
            evidence = (
                "trend_sequence:"
                + ",".join(direction.value for direction in directions)
                + f";measure={measure.value}"
            )
        return (
            ChangeDirectionAssertion(
                before_slot=concrete_path[0].slot_id,
                after_slot=concrete_path[-1].slot_id,
                direction=directions[0],
                requested_direction=requested_direction,
                magnitude_requested=magnitude_requested,
                waypoint_slots=tuple(slot.slot_id for slot in concrete_path),
                leg_directions=tuple(directions),
                measure=measure,
                final_value_requested=final_value_requested,
            ),
            tuple(slot.slot_id for slot in concrete_path),
            evidence,
        )

    @staticmethod
    def _delta_sequence_assertion(
        text: str,
        slots: tuple[AbstractNumericSlot, ...],
        numbers: list[re.Match[str]],
    ) -> tuple[ChangeDirectionAssertion, tuple[str, ...], str] | None:
        if len(numbers) < 2:
            return None

        path_slots = tuple(
            _slot_at_start(slots, number.start()) for number in numbers
        )
        if any(slot is None for slot in path_slots):
            return None
        concrete_path = tuple(
            slot for slot in path_slots if slot is not None
        )
        if any(
            slot.feature != concrete_path[0].feature
            for slot in concrete_path[1:]
        ):
            return None
        has_explicit_baseline = _has_trend_baseline(
            text,
            numbers[0].start(),
        )
        has_entity_anchored_baseline = (
            _quantity_entity_and_measure_label(
                text,
                concrete_path[0],
                slots,
            )[0]
            is not None
        )
        if not has_explicit_baseline and not has_entity_anchored_baseline:
            return None

        directions = []
        for before_slot, amount_number in zip(
            concrete_path, numbers[1:]
        ):
            transition = text[before_slot.text_end : amount_number.start()]
            direction, _ = _change_direction_from_text(transition)
            if (
                direction is None
                or any(marker in transition for marker in _TREND_END_MARKERS)
                or amount_number.group().startswith("-")
            ):
                return None
            directions.append(direction)

        suffix = text[concrete_path[-1].text_end :]
        requested_direction, magnitude_requested = _change_query_intent(suffix)
        final_value_requested = _is_final_value_query(suffix)
        net_change_requested = _is_change_quantity_reference(suffix)
        if not final_value_requested and (
            not magnitude_requested and not net_change_requested
            or requested_direction is None and not net_change_requested
        ):
            return None

        assertion = ChangeDirectionAssertion(
            before_slot=concrete_path[0].slot_id,
            after_slot=concrete_path[-1].slot_id,
            direction=directions[0],
            requested_direction=requested_direction,
            magnitude_requested=True,
            waypoint_slots=tuple(slot.slot_id for slot in concrete_path),
            leg_directions=tuple(directions),
            measure=_change_measure_from_text(suffix),
            is_delta_sequence=True,
            final_value_requested=final_value_requested,
        )
        return (
            assertion,
            tuple(slot.slot_id for slot in concrete_path),
            "trend_delta_sequence:"
            + ",".join(direction.value for direction in directions)
            + f";measure={assertion.measure.value}",
        )

    @staticmethod
    def _has_trend_structure(
        text: str, numbers: list[re.Match[str]]
    ) -> bool:
        if len(numbers) < 2:
            return False
        if not _has_trend_baseline(text, numbers[0].start()):
            return False
        return all(
            any(
                marker in text[before.end() : after.start()]
                for marker in _TREND_END_MARKERS
            )
            for before, after in zip(numbers, numbers[1:])
        )

    @staticmethod
    def _compact_aggregate_share_roles(
        text: str,
        slots: tuple[AbstractNumericSlot, ...],
    ) -> PartWholeAssertion | None:
        if len(slots) != 2 or not _is_ratio_question(text):
            return None
        whole, part = sorted(slots, key=lambda slot: slot.text_start)
        whole_context = text[: whole.text_start]
        part_context = text[whole.text_end : part.text_start]
        question = text[part.text_end :]
        if (
            re.search(
                rf"(?:合计|总计|共计)\s*"
                rf"(?:{_quantity_measure_pattern(text)})?\s*$",
                whole_context,
            )
            is None
            or re.search(
                r"(?:^|[,，;；])\s*[^,，;；。]{1,24}?(?:的)?计\s*$",
                part_context,
            )
            is None
            or re.search(r"相当于|相对于|对应于|占", question) is None
        ):
            return None
        return PartWholeAssertion(
            part_slot=part.slot_id,
            whole_slot=whole.slot_id,
        )

    @staticmethod
    def _part_whole_assertion(
        text: str, slots: tuple[AbstractNumericSlot, ...]
    ) -> tuple[PartWholeAssertion, tuple[str, str], str | None] | None:
        ordered_slots = tuple(sorted(slots, key=lambda slot: slot.text_start))
        compact_share = InputSemanticParser._compact_aggregate_share_roles(
            text,
            ordered_slots,
        )
        if compact_share is not None:
            return (
                compact_share,
                (compact_share.part_slot, compact_share.whole_slot),
                "part_whole_compact_aggregate_share",
            )
        if len(ordered_slots) == 2:
            whole, part = ordered_slots
            whole_context = text[: whole.text_start]
            part_context = text[whole.text_end : part.text_start]
            question = text[part.text_end :]
            if (
                re.search(r"合计|共计|总共|总计|总和", whole_context)
                and "部分" in part_context
                and re.search(r"占(?:比|率)|比例", question)
            ):
                return (
                    PartWholeAssertion(
                        part_slot=part.slot_id,
                        whole_slot=whole.slot_id,
                    ),
                    (part.slot_id, whole.slot_id),
                    "part_whole_aggregate_part_label",
                )

        marker_match = re.search(r"其中|内含|包含|包括", text)
        marker = marker_match.start() if marker_match is not None else -1
        if marker >= 0:
            marker_end = marker_match.end()
            whole_slots = [slot for slot in slots if slot.text_end <= marker]
            part_slots = [
                slot for slot in slots if slot.text_start >= marker_end
            ]
            if len(whole_slots) != 1 or len(part_slots) != 1:
                return None
            whole = whole_slots[0]
            part = part_slots[0]
            return (
                PartWholeAssertion(
                    part_slot=part.slot_id,
                    whole_slot=whole.slot_id,
                ),
                (part.slot_id, whole.slot_id),
                f"part_whole_scope_morpheme:{marker_match.group()[0]}",
            )

        if len(ordered_slots) != 2:
            return None
        whole, part = ordered_slots
        between = text[whole.text_end : part.text_start]
        punctuation = " \t,，;；:："
        for morpheme in _SCOPE_RELATION_MORPHEMES:
            marker_start = between.find(morpheme)
            if marker_start < 0:
                continue
            prefix = between[:marker_start].strip(punctuation)
            suffix = between[marker_start + len(morpheme) :].strip(punctuation)
            if len(prefix) > 3 or len(suffix) > 4:
                continue
            return (
                PartWholeAssertion(
                    part_slot=part.slot_id,
                    whole_slot=whole.slot_id,
                ),
                (part.slot_id, whole.slot_id),
                f"part_whole_scope_morpheme:{morpheme}",
            )
        ratio = InputSemanticParser._ratio_assertion(text, slots)
        if ratio is not None and "占" in text:
            return (
                PartWholeAssertion(
                    part_slot=ratio.numerator_slot,
                    whole_slot=ratio.denominator_slot,
                ),
                (ratio.numerator_slot, ratio.denominator_slot),
                "part_whole_ratio_relation:占",
            )
        if _is_ratio_question(text):
            relationships = InputSemanticParser._part_whole_premises(
                text,
                slots,
            )
            if len(relationships) == 1:
                relation = relationships[0]
                return (
                    relation,
                    (relation.part_slot, relation.whole_slot),
                    "part_whole_role_relation",
                )
        return None

    @staticmethod
    def _part_whole_premises(
        text: str,
        slots: tuple[AbstractNumericSlot, ...],
    ) -> tuple[PartWholeAssertion, ...]:
        compact_share = InputSemanticParser._compact_aggregate_share_roles(
            text,
            slots,
        )
        if compact_share is not None:
            return (compact_share,)

        whole_markers = (
            "总数",
            "总量",
            "主体总量",
            "整体量",
            "整体",
            "总体",
            "总长",
            "总额",
            "总和",
            "总容积",
            "总共",
            "总计",
            "合计",
            "共计",
            "全体",
            "全集",
            "总值",
            "总容量",
            "全部",
            "全量",
            "完整量",
            "总含量",
            "总计量",
            "满装",
            "容量",
            "至多容纳",
            "可容纳",
            "最多容纳",
            "最多装",
            "容纳",
            "容量为",
            "装满",
        )
        part_markers = (
            "其中",
            "内含",
            "含",
            "包含",
            "包括",
            "由",
            "部分",
            "局部",
            "分项",
            "组分",
            "组成",
            "份额",
            "组成部分",
            "子项",
            "子集",
            "组件",
            "构成成分",
            "组成成分",
            "构成项",
            "组成项",
            "成分",
            "分量",
            "子成分",
            "构件",
            "分部",
            "属于",
            "归属",
            "归入",
            "之一",
            "来自",
            "内容物",
            "内容量",
            "现有",
            "装有",
            "盛放",
        )
        whole_slots = []
        part_slots = []
        part_scope = False
        previous_end = 0
        for slot in sorted(slots, key=lambda item: item.text_start):
            segment = text[previous_end : slot.text_start]
            whole_positions = [
                segment.rfind(marker)
                for marker in whole_markers
                if marker in segment
            ]
            part_positions = [
                segment.rfind(marker)
                for marker in part_markers
                if marker in segment
            ]
            whole_position = max(whole_positions, default=-1)
            part_position = max(part_positions, default=-1)
            is_whole = whole_position >= part_position and whole_position >= 0
            if is_whole:
                whole_slots.append(slot)
                part_scope = False
            elif part_position >= 0:
                part_scope = True
            if part_scope and not is_whole:
                part_slots.append(slot)
            previous_end = slot.text_end

        scope_match = re.search(r"其中|内含|包含|包括", text)
        ordered_slots = tuple(
            sorted(slots, key=lambda item: item.text_start)
        )
        if (
            not whole_slots
            and len(ordered_slots) == 2
            and scope_match is not None
            and ordered_slots[0].text_end <= scope_match.start()
            and scope_match.end() <= ordered_slots[1].text_start
        ):
            whole_slots.append(ordered_slots[0])
            if ordered_slots[1] not in part_slots:
                part_slots.append(ordered_slots[1])

        if (
            not whole_slots
            and slots
            and _is_ratio_question(text)
        ):
            last_slot = max(slots, key=lambda item: item.text_start)
            trailing_context = text[last_slot.text_end :]
            if any(marker in trailing_context for marker in whole_markers):
                whole_slots.append(last_slot)

        assertions = []
        if len(whole_slots) == 1 and part_slots:
            whole = whole_slots[0]
            assertions.extend(
                PartWholeAssertion(
                    part_slot=part.slot_id,
                    whole_slot=whole.slot_id,
                )
                for part in part_slots
                if part.slot_id != whole.slot_id
            )

        if (
            len(slots) == 2
            and len(whole_slots) == 1
            and any(
                relation in text
                for relation in _PART_WHOLE_QUESTION_RELATIONS
            )
            and _is_ratio_question(text)
        ):
            whole = whole_slots[0]
            part = next(
                slot for slot in slots if slot.slot_id != whole.slot_id
            )
            relation = PartWholeAssertion(
                part_slot=part.slot_id,
                whole_slot=whole.slot_id,
            )
            if relation not in assertions:
                assertions.append(relation)

        ratio = InputSemanticParser._ratio_assertion(text, slots)
        if not assertions and ratio is not None and any(
            relation in text for relation in _PART_WHOLE_QUESTION_RELATIONS
        ):
            relation = PartWholeAssertion(
                part_slot=ratio.numerator_slot,
                whole_slot=ratio.denominator_slot,
            )
            if relation not in assertions:
                assertions.append(relation)
        return tuple(assertions)

    @staticmethod
    def _ratio_assertion(
        text: str,
        slots: tuple[AbstractNumericSlot, ...],
    ) -> QuantityRatioAssertion | None:
        if len(slots) < 2:
            return None
        query_pattern = "|".join(
            re.escape(cue)
            for cue in sorted(_RATIO_QUERY_CUES, key=len, reverse=True)
        )
        query_matches = tuple(re.finditer(query_pattern, text, flags=re.IGNORECASE))
        if not query_matches:
            return None
        query = query_matches[-1]
        prefix = text[: query.start()]
        connector_pattern = "|".join(
            re.escape(cue)
            for cue in sorted(_RATIO_CONNECTORS, key=len, reverse=True)
        )
        connectors = tuple(
            re.finditer(connector_pattern, prefix, flags=re.IGNORECASE)
        )
        if not connectors:
            if (
                len(slots) == 2
                and re.search(
                    r"(?:请问|问|求|计算)?(?:一下)?"
                    r"(?:两者|二者)?(?:的)?"
                    r"(?:倍数(?:关系)?|比例关系|比值关系)"
                    r"(?:如何|怎样|怎么样|几何|是多少|为多少|是几|多少)?"
                    r"[？?。！! ]*$",
                    text,
                )
            ):
                numerator, denominator = sorted(
                    slots,
                    key=lambda slot: slot.text_start,
                )
                return QuantityRatioAssertion(
                    numerator_slot=numerator.slot_id,
                    denominator_slot=denominator.slot_id,
                )
            return None
        connector = connectors[-1]
        numerator_label = _ratio_entity_label(prefix[: connector.start()])
        denominator_label = _ratio_entity_label(prefix[connector.end() :])
        if (
            numerator_label is None
            or denominator_label is None
            or numerator_label == denominator_label
        ):
            return None
        numerator_reference = _ratio_reference_slot(numerator_label, slots)
        denominator_reference = _ratio_reference_slot(denominator_label, slots)
        if numerator_reference is not None or denominator_reference is not None:
            if numerator_reference is None or denominator_reference is None:
                return None
            numerator, denominator = numerator_reference, denominator_reference
            if numerator.slot_id == denominator.slot_id:
                return None
            return QuantityRatioAssertion(
                numerator_slot=numerator.slot_id,
                denominator_slot=denominator.slot_id,
            )
        slot_owners = {}
        for slot in slots:
            if len(slots) == 2:
                slot_owners[slot.slot_id] = _slot_owner(
                    text,
                    slot,
                    (numerator_label, denominator_label),
                )
            else:
                owner, _ = _quantity_entity_and_measure_label(
                    text,
                    slot,
                    slots,
                )
                slot_owners[slot.slot_id] = owner or _slot_owner(
                    text,
                    slot,
                    (numerator_label, denominator_label),
                )
        numerator_slots = [
            slot for slot in slots if slot_owners[slot.slot_id] == numerator_label
        ]
        denominator_slots = [
            slot for slot in slots if slot_owners[slot.slot_id] == denominator_label
        ]
        if len(numerator_slots) != 1 or len(denominator_slots) != 1:
            return None
        numerator = numerator_slots[0]
        denominator = denominator_slots[0]
        return QuantityRatioAssertion(
            numerator_slot=numerator.slot_id,
            denominator_slot=denominator.slot_id,
        )

    @staticmethod
    def _sum_assertion(
        text: str,
        slots: tuple[AbstractNumericSlot, ...],
    ) -> QuantitySumAssertion | None:
        if len(slots) < 2 or not any(
            cue in text for cue in _SUM_QUERY_CUES
        ) and not re.search(
            r"\b(?:total|sum)\b",
            unicodedata.normalize("NFKC", text).casefold(),
        ):
            return None
        if any(slot.feature != slots[0].feature for slot in slots[1:]):
            return None
        part_whole_premises = InputSemanticParser._part_whole_premises(
            text,
            slots,
        )
        if part_whole_premises:
            return QuantitySumAssertion(
                addend_slots=tuple(
                    dict.fromkeys(
                        assertion.part_slot
                        for assertion in part_whole_premises
                    )
                ),
                whole_slot=part_whole_premises[0].whole_slot,
            )
        return QuantitySumAssertion(
            addend_slots=tuple(slot.slot_id for slot in slots)
        )

    @staticmethod
    def _comparison_assertion(
        text: str, slots: tuple[AbstractNumericSlot, ...]
    ) -> tuple[QuantityComparisonAssertion, tuple[str, str], bool] | None:
        match = _ENTITY_COMPARISON_PATTERN.search(text)
        if match is None:
            front_reference = re.search(r"前者", text)
            if (
                front_reference is not None
                and len(slots) == 2
                and re.search(r"较|更", text[front_reference.end() :])
            ):
                left_slot, right_slot = sorted(
                    slots,
                    key=lambda slot: slot.text_start,
                )
                return (
                    QuantityComparisonAssertion(
                        left_slot=left_slot.slot_id,
                        relation=_comparison_relation(
                            text,
                            front_reference.end(),
                        ),
                        right_slot=right_slot.slot_id,
                    ),
                    (left_slot.slot_id, right_slot.slot_id),
                    "多少" in text[front_reference.end() :],
                )
            return None
        comparison_start = text.find("比", match.start(), match.end())
        if comparison_start < 0:
            return None
        query_start = re.search(
            r"多少|几(?:个|米|厘米|元|岁)?",
            text[comparison_start + 1 :],
        )
        right_end = (
            comparison_start + 1 + query_start.start()
            if query_start is not None
            else match.end()
        )
        left_phrase = text[:comparison_start].rstrip(" \t,，、;；:：")
        right_phrase = text[comparison_start + 1 : right_end].strip(
            " \t,，、;；:："
        )

        def suffix_candidates(phrase: str) -> tuple[str, ...]:
            ascii_match = re.search(r"[A-Za-z][A-Za-z0-9_-]*$", phrase)
            if ascii_match is not None:
                return (ascii_match.group(),)
            chinese_match = re.search(
                rf"[{_CJK_CODEPOINT_RANGES}]{{1,16}}$",
                phrase,
            )
            if chinese_match is None:
                return ()
            token = chinese_match.group()
            return tuple(token[index:] for index in range(len(token)))

        def prefix_candidates(phrase: str) -> tuple[str, ...]:
            ascii_match = re.match(r"[A-Za-z][A-Za-z0-9_-]*", phrase)
            if ascii_match is not None:
                return (ascii_match.group(),)
            chinese_match = re.match(
                rf"[{_CJK_CODEPOINT_RANGES}]{{1,16}}",
                phrase,
            )
            if chinese_match is None:
                return ()
            token = chinese_match.group()
            return tuple(token[:end] for end in range(1, len(token) + 1))

        bindings = []
        for left_label in suffix_candidates(left_phrase):
            for right_label in prefix_candidates(right_phrase):
                if left_label == right_label:
                    continue
                left_slots = [
                    slot
                    for slot in slots
                    if _slot_owner(text, slot, (left_label, right_label))
                    == left_label
                ]
                right_slots = [
                    slot
                    for slot in slots
                    if _slot_owner(text, slot, (left_label, right_label))
                    == right_label
                ]
                if not left_slots or not right_slots:
                    continue
                left_features = {slot.feature for slot in left_slots}
                right_features = {slot.feature for slot in right_slots}
                shared_features = left_features & right_features
                if len(shared_features) == 1:
                    feature = next(iter(shared_features))
                    left_slot = max(
                        (slot for slot in left_slots if slot.feature == feature),
                        key=lambda slot: slot.text_start,
                    )
                    right_slot = max(
                        (slot for slot in right_slots if slot.feature == feature),
                        key=lambda slot: slot.text_start,
                    )
                elif (
                    not shared_features
                    and len(left_features) == 1
                    and len(right_features) == 1
                ):
                    left_slot = max(left_slots, key=lambda slot: slot.text_start)
                    right_slot = max(right_slots, key=lambda slot: slot.text_start)
                else:
                    continue
                bindings.append(
                    (
                        (len(left_label) + len(right_label), len(left_label), len(right_label)),
                        left_slot,
                        right_slot,
                        left_label,
                        right_label,
                    )
                )
        if not bindings:
            return None
        best_score = max(binding[0] for binding in bindings)
        best_bindings = {
            (
                binding[1].slot_id,
                binding[2].slot_id,
                binding[3],
                binding[4],
            )
            for binding in bindings
            if binding[0] == best_score
        }
        if len(best_bindings) != 1:
            return None
        left_slot_id, right_slot_id, _, right_label = next(iter(best_bindings))
        left_slot = next(slot for slot in slots if slot.slot_id == left_slot_id)
        right_slot = next(slot for slot in slots if slot.slot_id == right_slot_id)
        relation_start = comparison_start + 1 + len(right_label)
        difference_requested = (
            query_start is not None
            or "相差" in text[comparison_start + 1 :]
        )
        return (
            QuantityComparisonAssertion(
                left_slot=left_slot.slot_id,
                relation=_comparison_relation(text, relation_start),
                right_slot=right_slot.slot_id,
            ),
            (left_slot.slot_id, right_slot.slot_id),
            difference_requested,
        )

    @staticmethod
    def _unanchored_difference_assertion(
        text: str,
        slots: tuple[AbstractNumericSlot, ...],
    ) -> QuantityDifferenceAssertion | None:
        numbers = list(re.finditer(_SHADOW_NUMBER, text))
        directed_comparison = re.search(
            r"(?:比起|相比|相较|相对于|比(?!例|率|重|分|值|较)).{0,16}"
            r"(?:更|较|高|低|长|短|深|浅|重|轻|多|少|大|小)",
            text,
        )
        symmetric_difference = re.search(
            r"(?:相差|相距|差值|差量|差额)"
            r"(?:是|为|了|有)?\s*(?:多少|多大|几何|几(?:个|米|厘米|元|岁)?)"
            r"|(?:两者|二者|两项|两段)?(?:之间的|的)?"
            r"(?:差距|差异)(?:是|为|了|有)?\s*(?:多少|多大|几何|几)"
            r"|(?:绝对差|绝对差值|绝对差额|绝对值)"
            r"(?:是|为)?\s*(?:多少|几(?:个|米|厘米|元|岁)?)?"
            r"|(?:求|计算|取)(?:两者|二者|它们|两段|两项|两量)?"
            r"(?:的|之间的)?(?:相差|相距|差距|差异|差值|差量|差额)"
            r"(?:的)?(?:数值|大小|幅度)?"
            r"(?:是多少|为多少|多少|多大|几何|几|值)?"
            r"|(?:求|计算|取)(?:两者|二者|它们|两段|两项|两量)?"
            r"(?:的|之间的)?(?:长度|宽度|深度|高度|重量|质量|数量)?"
            r"(?:绝对)?差(?:值|量|额)?"
            r"(?:是|为)?(?:多少|几(?:个|米|厘米|元|岁)?)",
            text,
        )
        trailing_difference = re.search(
            r"(?:相差|相距|差值|差量|差额|差距|差异|差)"
            r"(?:是|为|了|有)?\s*"
            r"(?:多少|多大|几何|几(?:个|米|厘米|元|岁)?)"
            rf"\s*(?:{_ABSTRACT_UNIT_PATTERN})?(?:[。！？!?])?$",
            text,
        )
        question_tail = text[numbers[-1].end() :] if numbers else ""
        pairwise_relation = _has_pairwise_difference_request(text)
        if (
            directed_comparison is not None
            or InputSemanticParser._has_trend_structure(text, numbers)
            or (
                symmetric_difference is None
                and trailing_difference is None
                and not pairwise_relation
            )
        ):
            return None
        if len(slots) != 2 or slots[0].feature != slots[1].feature:
            return None
        left_slot, right_slot = sorted(
            slots,
            key=lambda slot: slot.text_start,
        )
        left_entity, left_measure = _quantity_entity_and_measure_label(
            text,
            left_slot,
            slots,
        )
        right_entity, right_measure = _quantity_entity_and_measure_label(
            text,
            right_slot,
            slots,
        )
        if (
            left_entity
            and right_entity
            and left_entity == right_entity
            and left_measure
            and right_measure
            and _canonical_quantity_measure_label(left_measure)
            != _canonical_quantity_measure_label(right_measure)
        ):
            return None
        return QuantityDifferenceAssertion(
            left_slot=left_slot.slot_id,
            right_slot=right_slot.slot_id,
        )

    @staticmethod
    def _comparative_difference_assertion(
        text: str,
        slots: tuple[AbstractNumericSlot, ...],
    ) -> QuantityDifferenceAssertion | None:
        if (
            len(slots) != 2
            or slots[0].feature != slots[1].feature
            or not _has_absolute_difference_request(text)
        ):
            return None
        left_slot, right_slot = sorted(
            slots,
            key=lambda slot: slot.text_start,
        )
        connector = re.search(
            r"(?:对比|拿来对照|与之对照)",
            text[left_slot.text_end : right_slot.text_start],
        )
        if connector is None:
            return None
        if re.search(
            r"(?<!对)(?:比起|相比|相较|相对于|比)"
            r".{0,16}(?:更|较|高|低|长|短|深|浅|重|轻|多|少|大|小)",
            text[right_slot.text_end :],
        ):
            return None
        left_entity, left_measure = _quantity_entity_and_measure_label(
            text,
            left_slot,
            slots,
        )
        right_entity, right_measure = _quantity_entity_and_measure_label(
            text,
            right_slot,
            slots,
        )
        if (
            not left_entity
            or not right_entity
            or left_entity == right_entity
            or not left_measure
            or not right_measure
            or _canonical_quantity_measure_label(left_measure)
            != _canonical_quantity_measure_label(right_measure)
        ):
            return None
        return QuantityDifferenceAssertion(
            left_slot=left_slot.slot_id,
            right_slot=right_slot.slot_id,
        )


def _match_role_markers(
    slots: tuple[AbstractNumericSlot, ...],
    markers: tuple[str, ...],
    text: str,
) -> AbstractNumericSlot | None:
    matched_slots = set()
    for marker in markers:
        occurrences = tuple(
            (match.start(), match.end())
            for match in re.finditer(re.escape(marker), text)
        )
        if not occurrences:
            return None
        for marker_start, marker_end in occurrences:
            distances = tuple(
                (
                    min(
                        abs(marker_start - slot.text_end),
                        abs(slot.text_start - marker_end),
                    ),
                    slot,
                )
                for slot in slots
            )
            minimum_distance = min(distance for distance, _ in distances)
            nearest = tuple(
                slot
                for distance, slot in distances
                if distance == minimum_distance
            )
            if len(nearest) != 1:
                return None
            matched_slots.add(nearest[0])
    return next(iter(matched_slots)) if len(matched_slots) == 1 else None


def _surface_role_order_from_markers(
    text: str,
    left_markers: tuple[str, ...],
    right_markers: tuple[str, ...],
) -> tuple[str, ...]:
    if not left_markers and not right_markers:
        return ()
    if not left_markers or not right_markers:
        return ()
    positions = tuple(
        (text.find(marker), role)
        for marker, role in (
            *((marker, "left") for marker in left_markers),
            *((marker, "right") for marker in right_markers),
        )
    )
    if any(position < 0 for position, _ in positions):
        return ()
    return tuple(role for _, role in sorted(positions))


def _oracle_review_row_id(
        proposal_id: int,
        hypothesis_id: str,
        witness_issue_id: int,
) -> str:
        return (
            f"proposal-{proposal_id}:hypothesis-{hypothesis_id}:"
            f"witness-{witness_issue_id}"
        )


def _signature_has_semantic_role_binding(signature: str) -> bool:
    if any(
        ordering in signature
        for ordering in (
            "subject=slot-a>object=slot-b",
            "part=slot-a>whole=slot-b",
            "before=slot-a>after=slot-b",
            "numerator=slot-a>denominator=slot-b",
        )
    ):
        return True
    roles_match = re.search(r"\|roles:([^|]+)", signature)
    slots_match = re.search(r"\|slots:([^|]+)", signature)
    if roles_match is None or slots_match is None:
        return False
    roles = tuple(roles_match.group(1).split(">"))
    slot_features = tuple(slots_match.group(1).split(","))
    if len(roles) != len(slot_features) or len(roles) < 2:
        return False
    return all(
        role == f"addend-{index}=slot-{_slot_label(index - 1)}"
        for index, role in enumerate(roles, 1)
    )


def _structural_feature(slot: AbstractNumericSlot) -> str:
    if _unit_dimension(slot.unit) is not None:
        return "physical-quantity"
    return slot.feature


def _structural_unit_pattern(
    slots: tuple[AbstractNumericSlot, ...],
    declarations: tuple[UnitConversionDeclaration, ...],
) -> str:
    if len(slots) < 2:
        return "insufficient-operands"
    target = slots[0]
    unresolved = False
    for source in slots[1:]:
        if source.unit == target.unit:
            continue
        target_dimension = _unit_dimension(target.unit)
        source_dimension = _unit_dimension(source.unit)
        if (
            target_dimension is not None
            and source_dimension is not None
            and target_dimension != source_dimension
        ):
            return "dimension-mismatch"
        factor, _, error, _ = _conversion_resolution(
            source.unit,
            target.unit,
            declarations,
        )
        if factor is None or error is not None:
            unresolved = True
    if unresolved:
        if all(
            _unit_dimension(slot.unit) == _unit_dimension(target.unit)
            for slot in slots
        ):
            return "same-dimension-unresolved"
        return "unknown-unit-pair"
    return "compatible"


class _RoleBindingStatus(str, Enum):
    BOUND = "bound"
    UNRESOLVED = "unresolved"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True)
class _RoleBindingResolution:
    status: _RoleBindingStatus
    slots: tuple[AbstractNumericSlot, ...] = ()


def _resolve_semantic_role_binding(
    assertions: tuple[SemanticAssertion, ...],
    slots: tuple[AbstractNumericSlot, ...],
) -> _RoleBindingResolution:
    slots_by_id = {slot.slot_id: slot for slot in slots}
    ratio = next(
        (item for item in assertions if isinstance(item, QuantityRatioAssertion)),
        None,
    )
    if ratio is not None:
        ordered_ids = (ratio.numerator_slot, ratio.denominator_slot)
    else:
        comparison = next(
            (item for item in assertions if isinstance(item, QuantityComparisonAssertion)),
            None,
        )
        difference = next(
            (item for item in assertions if isinstance(item, QuantityDifferenceAssertion)),
            None,
        )
        part_whole = next(
            (item for item in assertions if isinstance(item, PartWholeAssertion)),
            None,
        )
        change = next(
            (item for item in assertions if isinstance(item, ChangeDirectionAssertion)),
            None,
        )
        summed = next(
            (item for item in assertions if isinstance(item, QuantitySumAssertion)),
            None,
        )
        if comparison is not None:
            ordered_ids = (comparison.left_slot, comparison.right_slot)
        elif difference is not None:
            ordered_ids = (difference.left_slot, difference.right_slot)
        elif part_whole is not None:
            ordered_ids = (part_whole.part_slot, part_whole.whole_slot)
        elif change is not None:
            ordered_ids = change.waypoint_slots or (
                change.before_slot,
                change.after_slot,
            )
        elif summed is not None:
            ordered_ids = tuple(summed.addend_slots)
        else:
            return _RoleBindingResolution(_RoleBindingStatus.UNRESOLVED)
    if len(set(ordered_ids)) != len(ordered_ids):
        return _RoleBindingResolution(_RoleBindingStatus.AMBIGUOUS)
    ordered_slots = tuple(
        slots_by_id[slot_id]
        for slot_id in ordered_ids
        if slot_id in slots_by_id
    )
    if len(ordered_slots) != len(ordered_ids):
        return _RoleBindingResolution(_RoleBindingStatus.UNRESOLVED)
    return _RoleBindingResolution(_RoleBindingStatus.BOUND, ordered_slots)


def _semantic_role_slots(
    assertions: tuple[SemanticAssertion, ...],
    slots: tuple[AbstractNumericSlot, ...],
) -> tuple[AbstractNumericSlot, ...] | None:
    resolution = _resolve_semantic_role_binding(assertions, slots)
    return (
        resolution.slots
        if resolution.status is _RoleBindingStatus.BOUND
        else None
    )


def _abstract_rule_signature(text: str) -> str | None:
    interpretation = InputSemanticParser().parse(text)
    slots = interpretation.slots
    if slots is None or len(slots) < 2:
        return None
    assertions = interpretation.semantics.assertions
    premise_assertions = interpretation.semantics.premise_assertions
    semantic_assertions = tuple(dict.fromkeys(assertions + premise_assertions))
    if (
        interpretation.semantics.role_binding_state
        == _RoleBindingStatus.AMBIGUOUS.value
    ):
        return None
    binding = _resolve_semantic_role_binding(semantic_assertions, slots)
    if binding.status is _RoleBindingStatus.AMBIGUOUS:
        return None
    if binding.status is _RoleBindingStatus.UNRESOLVED:
        if semantic_assertions:
            return None
        slot_features = ",".join(_structural_feature(slot) for slot in slots)
        unit_pattern = _structural_unit_pattern(
            tuple(slots),
            interpretation.unit_conversions,
        )
        operation_hints = _partial_arithmetic_operation_hints(text)
        question_frame = _partial_question_frame(text, operation_hints)
        presentation = (
            "|presentation:percentage"
            if any(cue in text for cue in _PERCENT_RESULT_CUES)
            else ""
        )
        return (
            f"abstract-shape|arity:{'two' if len(slots) == 2 else len(slots)}"
            f"|operation:unresolved"
            f"|question-frame:{question_frame}"
            f"|roles:unresolved"
            f"|unit-pattern:{unit_pattern}"
            f"|violation:none"
            f"|slots:{slot_features}"
            f"{presentation}"
        )
    signature_slots = binding.slots
    slot_indexes = {
        slot.slot_id: index
        for index, slot in enumerate(signature_slots, start=1)
    }
    roles: tuple[tuple[str, str], ...] = ()
    operation = "unresolved"
    ratio_assertion = next(
        (item for item in semantic_assertions if isinstance(item, QuantityRatioAssertion)),
        None,
    )
    sum_assertion = next(
        (item for item in semantic_assertions if isinstance(item, QuantitySumAssertion)),
        None,
    )
    part_whole = next(
        (item for item in semantic_assertions if isinstance(item, PartWholeAssertion)),
        None,
    )
    if ratio_assertion is not None or part_whole is not None:
        operation = "ratio:part-whole" if part_whole is not None else "ratio:quotient"
        roles = (
            ("numerator", signature_slots[0].slot_id),
            ("denominator", signature_slots[1].slot_id),
        )
    elif sum_assertion is not None:
        operation = "sum:addition"
        roles = tuple(
            (f"addend-{index}", slot.slot_id)
            for index, slot in enumerate(signature_slots, 1)
        )
    elif len(semantic_assertions) == 1:
        assertion = semantic_assertions[0]
        if isinstance(assertion, QuantityDifferenceAssertion):
            operation = "comparison-difference:absolute"
            roles = (
                ("subject", signature_slots[0].slot_id),
                ("object", signature_slots[1].slot_id),
            )
        elif isinstance(assertion, QuantityComparisonAssertion):
            operation = (
                "comparison-difference"
                if interpretation.semantics.difference_requested
                else "comparison-order"
            ) + f":{assertion.relation.value}"
            roles = (
                ("subject", signature_slots[0].slot_id),
                ("object", signature_slots[1].slot_id),
            )
        elif isinstance(assertion, PartWholeAssertion):
            operation = "part-whole"
            roles = (
                ("part", signature_slots[0].slot_id),
                ("whole", signature_slots[1].slot_id),
            )
        elif isinstance(assertion, ChangeDirectionAssertion):
            path = assertion.waypoint_slots or (
                assertion.before_slot,
                assertion.after_slot,
            )
            if assertion.is_delta_sequence:
                requested_direction = (
                    assertion.requested_direction.value
                    if assertion.requested_direction is not None
                    else "unsigned"
                )
                operation = (
                    f"change-delta-sequence:{assertion.measure.value}:"
                    f"{requested_direction}"
                )
                roles = (
                    (("starting-value", path[0]),)
                    + tuple(
                        (f"delta-{index}", slot_id)
                        for index, slot_id in enumerate(path[1:], 1)
                    )
                )
            elif len(path) > 2:
                requested_direction = (
                    assertion.requested_direction.value
                    if assertion.requested_direction is not None
                    else "unsigned"
                )
                operation = (
                    f"change-sequence:{assertion.measure.value}:"
                    f"{requested_direction}"
                )
                roles = tuple(
                    (f"waypoint-{index}", slot_id)
                    for index, slot_id in enumerate(path, 1)
                )
            else:
                operation = f"change:{assertion.direction.value}"
                roles = (
                    ("before", signature_slots[0].slot_id),
                    ("after", signature_slots[1].slot_id),
                )
    elif semantic_assertions:
        return None

    if roles:
        if any(slot_id not in slot_indexes for _, slot_id in roles):
            return None
        role_signature = ">".join(
            f"{role}=slot-{_slot_label(slot_indexes[slot_id] - 1)}"
            for role, slot_id in roles
        )
    else:
        role_signature = ">".join(
            f"input-{index}=slot-{_slot_label(index - 1)}"
            for index in range(1, len(signature_slots) + 1)
        )
    slot_features = ",".join(
        _structural_feature(slot) for slot in signature_slots
    )
    unit_pattern = _structural_unit_pattern(
        signature_slots,
        interpretation.unit_conversions,
    )
    leg_signature = ""
    change_assertion = next(
        (
            item
            for item in semantic_assertions
            if isinstance(item, ChangeDirectionAssertion)
            and (item.is_delta_sequence or len(item.waypoint_slots) > 2)
        ),
        None,
    )
    if change_assertion is not None:
        leg_signature = (
            "|legs:"
            + ",".join(direction.value for direction in change_assertion.leg_directions)
        )
    final_value_frame = (
        "|question-frame:change:final_value"
        if change_assertion is not None
        and change_assertion.final_value_requested
        else ""
    )
    percentage_presentation = (
        "|presentation:percentage"
        if (
            ratio_assertion is not None or part_whole is not None
        )
        and any(cue in text for cue in _PERCENT_RESULT_CUES)
        else ""
    )
    question_frame = ""
    if sum_assertion is not None or change_assertion is not None:
        question_frame = (
            "|question-frame:"
            + _partial_question_frame(
                text,
                _partial_arithmetic_operation_hints(text),
            )
        )
    return (
        f"abstract-shape|arity:{'two' if len(signature_slots) == 2 else len(signature_slots)}"
        f"|operation:{operation}"
        f"{question_frame}"
        f"|roles:{role_signature}"
        f"|unit-pattern:{unit_pattern}"
        f"{leg_signature}"
        f"{final_value_frame}"
        f"|violation:{','.join(sorted({report.violation_type for report in PremiseTruthReporter().inspect(interpretation.semantics, slots, interpretation.unit_conversions)})) or 'none'}"
        f"{percentage_presentation}"
        f"|slots:{slot_features}"
    )


def _resolve_hypothesis_slot(
    slots: tuple[AbstractNumericSlot, ...],
    slot_id: str,
) -> AbstractNumericSlot | None:
    match = re.match(r"^slot-([a-z]+):", slot_id)
    if match is None:
        return next((slot for slot in slots if slot.slot_id == slot_id), None)
    index = _slot_index(match.group(1))
    if index is None:
        return None
    return slots[index] if 0 <= index < len(slots) else None


def _legacy_signature_matches(
    signature: str,
    slots: tuple[AbstractNumericSlot, ...],
) -> bool:
    prefix = "abstract-shape|arity:two|slots:"
    if not signature.startswith(prefix) or len(slots) != 2:
        return False
    expected_features = signature[len(prefix) :].split(",")
    if len(expected_features) != len(slots):
        return False
    return all(
        expected == slot.feature or expected == f"unit:{slot.unit}"
        for expected, slot in zip(expected_features, slots)
    )


def _canonical_unit(unit: str) -> str:
    definition = _UNIT_SCALE_TO_BASE.get(unit)
    return definition[1] if definition is not None else unit


def _normalize_arithmetic_slot(
    slot: AbstractNumericSlot,
    target_unit: str,
    declarations: tuple[UnitConversionDeclaration, ...],
) -> tuple[Decimal, str, str] | None:
    factor, source, error, evidence = _conversion_resolution(
        slot.unit,
        target_unit,
        declarations,
    )
    if factor is None or error is not None:
        return None
    value = slot.value * factor
    return (
        value,
        source,
        (
            f"{slot.slot_id}: {slot.value} {slot.unit or '(unitless)'} -> "
            f"{value} {target_unit or '(unitless)'}; factor={factor}; "
            f"source={source}; evidence={evidence or 'identity'}"
        ),
    )


def _evaluate_arithmetic_hypothesis(
    hypothesis: ArithmeticHypothesis,
    text: str,
    evidence_sink: list[str] | None = None,
) -> str | None:
    interpretation = InputSemanticParser().parse(text)
    slots = interpretation.slots
    assertions = tuple(
        dict.fromkeys(
            interpretation.semantics.assertions
            + interpretation.semantics.premise_assertions
        )
    )
    operation_assertions: list[tuple[CandidateOperation, SemanticAssertion]] = []
    for assertion in assertions:
        if isinstance(assertion, QuantitySumAssertion):
            operation_assertions.append((CandidateOperation.ADD, assertion))
        elif isinstance(assertion, (PartWholeAssertion, QuantityRatioAssertion)):
            operation_assertions.append((CandidateOperation.DIVIDE, assertion))
        elif isinstance(assertion, QuantityDifferenceAssertion):
            operation_assertions.append(
                (CandidateOperation.ABSOLUTE_DIFFERENCE, assertion)
            )
        elif (
            isinstance(assertion, QuantityComparisonAssertion)
            and interpretation.semantics.difference_requested
        ):
            operation_assertions.append(
                (CandidateOperation.ABSOLUTE_DIFFERENCE, assertion)
            )
    asserted_operations = {item[0] for item in operation_assertions}
    partial_parse = (
        not assertions
        and interpretation.semantics.role_binding_state
        == _RoleBindingStatus.UNRESOLVED.value
    )
    if len(asserted_operations) != 1 or not operation_assertions:
        if not partial_parse:
            return None
        asserted_operation = hypothesis.operation
        assertion = None
    else:
        asserted_operation = next(iter(asserted_operations))
        assertion = operation_assertions[0][1]
    if hypothesis.operation is not asserted_operation:
        return None
    percentage_requested = any(
        cue in text for cue in _PERCENT_RESULT_CUES
    )
    expected_scale = (
        Decimal("100")
        if asserted_operation is CandidateOperation.DIVIDE
        and percentage_requested
        else Decimal("1")
    )
    if hypothesis.scale != expected_scale:
        return None
    if (
        slots is None
        or len(slots) < 2
        or _abstract_rule_signature(text) != hypothesis.signature
    ):
        return None
    binding_slots = (
        slots
        if partial_parse
        else _semantic_role_slots(assertions, slots)
    )
    expected_role_count = (
        len(hypothesis.operand_slots)
        if hypothesis.operation is CandidateOperation.ADD
        and hypothesis.operand_slots
        else 2
    )
    if binding_slots is None or len(binding_slots) != expected_role_count:
        return None
    if evidence_sink is not None:
        if partial_parse:
            evidence_sink.append(
                "source_binding: current-input partial parse; provisional "
                "slot-order roles remain unresolved"
            )
        else:
            evidence_sink.append(
                "source_binding: current-input semantic assertion="
                f"{type(assertion).__name__}; slots="
                + ",".join(
                    f"{slot.slot_id}:{slot.feature}:{slot.unit or '(unitless)'}"
                    for slot in binding_slots
                )
            )
    if hypothesis.operand_slots:
        if (
            hypothesis.operation is not CandidateOperation.ADD
            or len(hypothesis.operand_slots) != len(binding_slots)
        ):
            return None
        addends = tuple(
            _resolve_hypothesis_slot(binding_slots, slot_id)
            for slot_id in hypothesis.operand_slots
        )
        if any(slot is None for slot in addends):
            return None
        concrete_addends = tuple(
            slot for slot in addends if slot is not None
        )
        if len({slot.slot_id for slot in concrete_addends}) != len(
            concrete_addends
        ):
            return None
        target_unit = concrete_addends[0].unit
        normalized_addends = []
        for slot in concrete_addends:
            if (
                slot.unit != target_unit
                and (
                    _unit_dimension(slot.unit) is None
                    or _unit_dimension(slot.unit) != _unit_dimension(target_unit)
                )
            ):
                return None
            normalized = _normalize_arithmetic_slot(
                slot,
                target_unit,
                interpretation.unit_conversions,
            )
            if normalized is None:
                return None
            normalized_addends.append(normalized)
        result = sum(
            (normalized[0] for normalized in normalized_addends),
            Decimal("0"),
        ) * hypothesis.scale
        if evidence_sink is not None:
            evidence_sink.append(
                "generated slot binding: addends="
                + ",".join(slot.slot_id for slot in concrete_addends)
            )
            evidence_sink.extend(item[2] for item in normalized_addends)
            rendered = "0" if not result else format(result.normalize(), "f")
            evidence_sink.append(
                f"generated result: {rendered} {target_unit or '(unitless)'}; "
                f"operation={hypothesis.operation.value}; "
                f"scale={hypothesis.scale}; arity={len(concrete_addends)}"
            )
        rendered = "0" if not result else format(result.normalize(), "f")
        return f"归纳结果={rendered}"
    left_slot = (
        _match_role_markers(slots, hypothesis.left_role_markers, text)
        if hypothesis.left_role_markers
        else next(
            (
                slot
                for slot in (
                    _resolve_hypothesis_slot(
                        binding_slots,
                        hypothesis.left_slot,
                    ),
                )
                if slot is not None
            ),
            None,
        )
    )
    right_slot = (
        _match_role_markers(slots, hypothesis.right_role_markers, text)
        if hypothesis.right_role_markers
        else next(
            (
                slot
                for slot in (
                    _resolve_hypothesis_slot(
                        binding_slots,
                        hypothesis.right_slot,
                    ),
                )
                if slot is not None
            ),
            None,
        )
    )
    if left_slot is None or right_slot is None or left_slot.slot_id == right_slot.slot_id:
        return None
    if evidence_sink is not None:
        evidence_sink.append(
            f"generated slot binding: left={left_slot.slot_id}; right={right_slot.slot_id}"
        )

    declarations = interpretation.unit_conversions
    if hypothesis.operation in {
        CandidateOperation.ADD,
        CandidateOperation.SUBTRACT,
        CandidateOperation.ABSOLUTE_DIFFERENCE,
    }:
        left_dimension = _unit_dimension(left_slot.unit)
        right_dimension = _unit_dimension(right_slot.unit)
        if left_slot.unit != right_slot.unit and (
            left_dimension is None
            or right_dimension is None
            or left_dimension != right_dimension
        ):
            return None
        target_left = left_slot.unit
        target_right = target_left
    else:
        if left_slot.unit == right_slot.unit:
            target_left = left_slot.unit
            target_right = right_slot.unit
        else:
            target_left = _canonical_unit(left_slot.unit)
            target_right = _canonical_unit(right_slot.unit)
    normalized_left = _normalize_arithmetic_slot(
        left_slot,
        target_left,
        declarations,
    )
    normalized_right = _normalize_arithmetic_slot(
        right_slot,
        target_right,
        declarations,
    )
    if normalized_left is None or normalized_right is None:
        return None
    left, _, left_evidence = normalized_left
    right, _, right_evidence = normalized_right
    if evidence_sink is not None:
        evidence_sink.extend((left_evidence, right_evidence))
    if hypothesis.operation is CandidateOperation.MULTIPLY:
        result = left * right
        result_unit = (
            f"{target_left}·{target_right}"
            if target_left and target_right
            else target_left or target_right
        )
    elif hypothesis.operation is CandidateOperation.DIVIDE:
        if not right:
            return None
        result = left / right
        result_unit = (
            "1"
            if _unit_dimension(left_slot.unit) == _unit_dimension(right_slot.unit)
            and _unit_dimension(left_slot.unit) is not None
            else f"{target_left}/{target_right}"
        )
    elif hypothesis.operation is CandidateOperation.ADD:
        result = left + right
        result_unit = target_left
    elif hypothesis.operation is CandidateOperation.SUBTRACT:
        result = left - right
        result_unit = target_left
    else:
        result = abs(left - right)
        result_unit = target_left
    result *= hypothesis.scale
    rendered = "0" if not result else format(result.normalize(), "f")
    if (
        hypothesis.operation is CandidateOperation.DIVIDE
        and result_unit == "1"
        and hypothesis.scale == Decimal("100")
    ):
        result_unit = "%"
    if evidence_sink is not None:
        evidence_sink.append(
            f"generated result: {rendered} {result_unit or '(unitless)'}; "
            f"operation={hypothesis.operation.value}; scale={hypothesis.scale}"
        )
    return f"归纳结果={rendered}"


class SeedLibrary:
    """Versioned immutable seed data; proposals enter use only after named approval."""

    def __init__(
        self,
        initial_rules: Iterable[str] = (),
        shadow_log: ShadowLog | None = None,
        include_seed_relations: bool = True,
    ) -> None:
        seed = DatasetVersion.create(1, initial_rules, None)
        self._versions: list[DatasetVersion] = [seed]
        self._proposals: dict[int, RuleProposal] = {}
        self._generated_proposals: dict[int, GeneratedNotSignedProposal] = {}
        self._generated_hypothesis_proposals: dict[
            int, GeneratedHypothesisSpaceProposal
        ] = {}
        self._hypothesis_decision_audits: list[HypothesisDecisionAudit] = []
        self._signed_generated_rules: list[SignedRule] = []
        self._regression_repairs: dict[int, RegressionRepairProposal] = {}
        self._downgrade_proposals: dict[int, DowngradeProposal] = {}
        self._rule_revisions: list[RuleRevisionRecord] = []
        self._generated_answer_history: list[GeneratedAnswerRecord] = []
        self._rule_lifecycle_status: dict[int, RuleLifecycleStatus] = {}
        self._rule_lifecycle_events: list[RuleLifecycleEvent] = []
        self._next_lifecycle_event_id = 1
        self.shadow_log = shadow_log or ShadowLog()
        self._include_seed_relations = include_seed_relations
        self._next_id = 1
        self._next_answer_id = 1
        self._approved: set[int] = set()
        self._approved_generated: set[int] = set()
        self._approved_downgrades: set[int] = set()
        self._dismissed_downgrades: set[int] = set()
        self.replay_pipeline = ShadowPipelineScheduler(self, self.shadow_log)
        self.shadow_log.set_pipeline_listener(self.replay_pipeline.on_shadow_event)

    @property
    def current(self) -> DatasetVersion:
        return self._versions[-1]

    @property
    def versions(self) -> tuple[DatasetVersion, ...]:
        return tuple(self._versions)

    @property
    def seed_relation_rules(self) -> tuple[SeedRelationRule, ...]:
        return SEED_RELATION_RULES if self._include_seed_relations else ()

    @property
    def active_rules(self) -> tuple[str, ...]:
        disabled_formulas = {
            rule.rule.formula
            for rule in self._signed_generated_rules
            if rule.status is RuleStatus.DISABLED_BUT_VISIBLE
        }
        return tuple(rule for rule in self.current.rules if rule not in disabled_formulas)

    @property
    def visible_rules(self) -> tuple[str, ...]:
        return self.current.rules

    @property
    def pending_generated_proposals(self) -> tuple[GeneratedNotSignedProposal, ...]:
        return tuple(
            proposal
            for proposal_id, proposal in self._generated_proposals.items()
            if proposal_id not in self._approved_generated
        )

    @property
    def hypothesis_space_proposals(
        self,
    ) -> tuple[GeneratedHypothesisSpaceProposal, ...]:
        return tuple(self._generated_hypothesis_proposals.values())

    @property
    def pending_hypothesis_space_proposals(
        self,
    ) -> tuple[GeneratedHypothesisSpaceProposal, ...]:
        decided = {
            audit.proposal_id
            for audit in self._hypothesis_decision_audits
        }
        return tuple(
            proposal
            for proposal_id, proposal in self._generated_hypothesis_proposals.items()
            if proposal_id not in decided
        )

    @property
    def hypothesis_decision_audits(
        self,
    ) -> tuple[HypothesisDecisionAudit, ...]:
        return tuple(self._hypothesis_decision_audits)

    @property
    def pending_regression_repairs(self) -> tuple[RegressionRepairProposal, ...]:
        return tuple(self._regression_repairs.values())

    @property
    def pending_downgrade_proposals(self) -> tuple[DowngradeProposal, ...]:
        return tuple(
            proposal
            for proposal_id, proposal in self._downgrade_proposals.items()
            if proposal_id not in self._approved_downgrades
            and proposal_id not in self._dismissed_downgrades
        )

    @property
    def signed_generated_rules(self) -> tuple[SignedRule, ...]:
        return tuple(self._signed_generated_rules)

    @property
    def rule_revisions(self) -> tuple[RuleRevisionRecord, ...]:
        return tuple(self._rule_revisions)

    @property
    def generated_answer_history(self) -> tuple[GeneratedAnswerRecord, ...]:
        return tuple(self._generated_answer_history)

    @property
    def rule_lifecycle_events(self) -> tuple[RuleLifecycleEvent, ...]:
        return tuple(self._rule_lifecycle_events)

    def rule_lifecycle_audit(self) -> tuple[dict[str, object], ...]:
        return tuple(
            {
                "event_id": event.event_id,
                "timestamp": event.timestamp,
                "proposal_id": event.proposal_id,
                "rule_id": event.rule_id,
                "from_status": (
                    event.from_status.value
                    if event.from_status is not None
                    else None
                ),
                "to_status": event.to_status.value,
                "trigger_witness_ids": event.trigger_witness_ids,
                "review_scope": event.review_scope,
                "matrix_evidence": event.matrix_evidence,
                "decision_reason": event.decision_reason,
                "effective_at": event.effective_at,
                "reviewer": event.reviewer,
                "affected_answer_ids": event.affected_answer_ids,
                "boundary_diff": event.boundary_diff,
            }
            for event in self._rule_lifecycle_events
        )

    def _record_rule_lifecycle_transition(
        self,
        proposal_id: int,
        rule_id: str,
        to_status: RuleLifecycleStatus,
        *,
        trigger_witness_ids: Iterable[int],
        review_scope: str,
        matrix_evidence: Iterable[str],
        decision_reason: str,
        reviewer: str,
        affected_answer_ids: Iterable[int] = (),
        boundary_diff: str | None = None,
    ) -> None:
        if not rule_id.strip() or not review_scope.strip() or not decision_reason.strip():
            raise ValueError("rule lifecycle transitions require auditable provenance")
        previous = self._rule_lifecycle_status.get(proposal_id)
        if previous is to_status:
            return
        allowed = {
            None: {RuleLifecycleStatus.CANDIDATE},
            RuleLifecycleStatus.CANDIDATE: {
                RuleLifecycleStatus.APPROVED,
                RuleLifecycleStatus.PROVISIONALLY_APPROVED,
                RuleLifecycleStatus.REVISED,
                RuleLifecycleStatus.REVOKED,
                RuleLifecycleStatus.QUARANTINED,
            },
            RuleLifecycleStatus.APPROVED: {
                RuleLifecycleStatus.UNDER_REVIEW,
                RuleLifecycleStatus.REVISED,
                RuleLifecycleStatus.REVOKED,
                RuleLifecycleStatus.QUARANTINED,
                RuleLifecycleStatus.SUPERSEDED,
            },
            RuleLifecycleStatus.PROVISIONALLY_APPROVED: {
                RuleLifecycleStatus.APPROVED,
                RuleLifecycleStatus.UNDER_REVIEW,
                RuleLifecycleStatus.REVISED,
                RuleLifecycleStatus.REVOKED,
                RuleLifecycleStatus.QUARANTINED,
            },
            RuleLifecycleStatus.UNDER_REVIEW: {
                RuleLifecycleStatus.APPROVED,
                RuleLifecycleStatus.REVISED,
                RuleLifecycleStatus.REVOKED,
                RuleLifecycleStatus.QUARANTINED,
                RuleLifecycleStatus.SUPERSEDED,
            },
            RuleLifecycleStatus.REVISED: {
                RuleLifecycleStatus.UNDER_REVIEW,
                RuleLifecycleStatus.REVOKED,
                RuleLifecycleStatus.QUARANTINED,
                RuleLifecycleStatus.SUPERSEDED,
            },
        }
        if to_status not in allowed.get(previous, set()):
            raise ValueError(
                f"invalid rule lifecycle transition: "
                f"{previous!s} -> {to_status.value}"
            )
        timestamp = _utc_timestamp()
        event = RuleLifecycleEvent(
            event_id=self._next_lifecycle_event_id,
            timestamp=timestamp,
            proposal_id=proposal_id,
            rule_id=rule_id,
            from_status=previous,
            to_status=to_status,
            trigger_witness_ids=tuple(trigger_witness_ids),
            review_scope=review_scope,
            matrix_evidence=tuple(matrix_evidence),
            decision_reason=decision_reason,
            effective_at=timestamp,
            reviewer=reviewer,
            affected_answer_ids=tuple(affected_answer_ids),
            boundary_diff=boundary_diff,
        )
        self._rule_lifecycle_events.append(event)
        self._rule_lifecycle_status[proposal_id] = to_status
        self._next_lifecycle_event_id += 1

    def configure_replay(
        self,
        *,
        major_update_threshold: int | None = None,
        max_items_per_batch: int | None = None,
        max_seconds_per_batch: float | None = None,
    ) -> None:
        self.replay_pipeline.configure(
            major_update_threshold=major_update_threshold,
            max_items_per_batch=max_items_per_batch,
            max_seconds_per_batch=max_seconds_per_batch,
        )

    def configure_batch_interval(self, interval_seconds: float) -> None:
        self.replay_pipeline.configure_batch_interval(interval_seconds)

    def trigger_extinction_review(self, triggerer: str) -> ShadowReviewProgress:
        self.replay_pipeline.start_review(triggerer, "manual")
        return self.replay_pipeline.run_batch()

    def run_extinction_review_batch(
        self,
        *,
        max_items: int | None = None,
        max_seconds: float | None = None,
    ) -> ShadowReviewProgress | None:
        return self.replay_pipeline.run_batch(
            max_items=max_items,
            max_seconds=max_seconds,
        )

    @property
    def active_generated_rules(self) -> tuple[SignedRule, ...]:
        return tuple(
            rule
            for rule in self._signed_generated_rules
            if rule.status in {RuleStatus.ACTIVE, RuleStatus.CHALLENGED}
        )

    def submit(
        self, rule: str, replay_cases: Iterable[ReplayCase], source: str
    ) -> RuleProposal:
        if not rule.strip():
            raise ValueError("proposal rule cannot be empty")
        proposal = RuleProposal(
            self._next_id, rule, tuple(replay_cases), source
        )
        self._proposals[proposal.proposal_id] = proposal
        self._next_id += 1
        return proposal

    def approve(
        self,
        proposal_id: int,
        reviewer: str,
        replay: Callable[[str, str], str],
    ) -> Receipt:
        if not reviewer.strip():
            raise ValueError("approval requires a named reviewer")
        proposal = self._proposals[proposal_id]
        if proposal_id in self._approved:
            return Receipt(False, f"state unchanged: proposal {proposal_id} already approved")
        for case in proposal.replay_cases:
            actual = replay(proposal.rule, case.input)
            if actual != case.expected:
                return Receipt(
                    False,
                    f"replay mismatch for {case.input!r}: expected "
                    f"{case.expected!r}, got {actual!r}",
                )
        previous = self.current
        upgraded = DatasetVersion.create(
            previous.version + 1,
            (*previous.rules, proposal.rule),
            previous.version,
        )
        self._versions.append(upgraded)
        self._approved.add(proposal_id)
        self.replay_pipeline.on_rules_activated(len(previous.rules), reviewer)
        return Receipt(
            True,
            f"{reviewer} approved proposal {proposal_id}; dataset v{upgraded.version} activated",
        )

    def enqueue_generated(
        self,
        signature: str,
        rule: CandidateRuleSpec,
        replay_cases: Iterable[ReplayCase],
        shadow_witnesses: Iterable[ShadowEvent],
        shadow_log: ShadowLog | None = None,
    ) -> GeneratedNotSignedProposal:
        cases = tuple(replay_cases)
        witnesses = tuple(shadow_witnesses)
        if not cases or len(cases) != len(witnesses):
            raise ValueError("generated proposal requires one replay case per shadow witness")
        if any(case.source is not ReplaySource.SHADOW_NEGATIVE_WITNESS for case in cases):
            raise ValueError("generated replays must retain shadow-negative-witness lineage")
        source_log = shadow_log
        if source_log is not None:
            source_log.claim_cluster(witnesses)
        proposal = GeneratedNotSignedProposal(
            proposal_id=self._next_id,
            signature=signature,
            rule=rule,
            replay_cases=cases,
            shadow_witnesses=witnesses,
            source_log=source_log,
        )
        self._generated_proposals[proposal.proposal_id] = proposal
        self._record_rule_lifecycle_transition(
            proposal.proposal_id,
            rule.rule_id,
            RuleLifecycleStatus.CANDIDATE,
            trigger_witness_ids=(event.issue_id for event in witnesses),
            review_scope="candidate proposal and its replay witnesses",
            matrix_evidence=(
                f"signature={signature}",
                f"replay_cases={len(cases)}",
            ),
            decision_reason="generated candidate awaits named semantic review",
            reviewer="candidate-generator",
        )
        self._next_id += 1
        return proposal

    def enqueue_generated_hypothesis_space(
        self,
        signature: str,
        hypotheses: Iterable[ArithmeticHypothesis],
        shadow_witnesses: Iterable[ShadowEvent],
        shadow_log: ShadowLog | None = None,
    ) -> GeneratedHypothesisSpaceProposal:
        hypothesis_space = tuple(hypotheses)
        witnesses = tuple(shadow_witnesses)
        if not hypothesis_space or not witnesses:
            raise ValueError("generated hypothesis space requires hypotheses and witnesses")
        if any(
            hypothesis.signature != signature
            or hypothesis.uncertainty is not HypothesisUncertainty.UNRESOLVED
            for hypothesis in hypothesis_space
        ):
            raise ValueError("hypotheses must match the signature and remain unresolved")
        expected_inputs = tuple(event.original_text for event in witnesses)
        if any(
            tuple(replay.input for replay in hypothesis.replay_examples)
            != expected_inputs
            for hypothesis in hypothesis_space
        ):
            raise ValueError("each hypothesis must replay every shadow witness in order")
        source_log = shadow_log
        if source_log is not None:
            source_log.claim_cluster(witnesses)
        proposal = GeneratedHypothesisSpaceProposal(
            proposal_id=self._next_id,
            signature=signature,
            hypotheses=hypothesis_space,
            shadow_witnesses=witnesses,
            source_log=source_log,
            enumerated_operations=tuple(
                dict.fromkeys(hypothesis.operation for hypothesis in hypothesis_space)
            ),
            enumerated_scales=tuple(
                dict.fromkeys(hypothesis.scale for hypothesis in hypothesis_space)
            ),
            enumerated_binding_policies=tuple(
                dict.fromkeys(
                    hypothesis.binding_policy for hypothesis in hypothesis_space
                )
            ),
        )
        self._generated_hypothesis_proposals[proposal.proposal_id] = proposal
        self._record_rule_lifecycle_transition(
            proposal.proposal_id,
            f"proposal-{proposal.proposal_id}-hypothesis-space",
            RuleLifecycleStatus.CANDIDATE,
            trigger_witness_ids=(event.issue_id for event in witnesses),
            review_scope="hypothesis space crossed with every shadow witness",
            matrix_evidence=(
                f"signature={signature}",
                f"candidate_address={proposal.candidate_address}",
                f"hypotheses={len(hypothesis_space)}",
                f"witnesses={len(witnesses)}",
            ),
            decision_reason="generated hypothesis space awaits complete oracle review",
            reviewer="candidate-generator",
        )
        self._next_id += 1
        return proposal

    def decide_generated_hypothesis_space(
        self,
        proposal_id: int,
        reviewer: str,
        decision: HypothesisDecision,
        hypothesis_id: str | None = None,
        evidence_request: str | None = None,
        evidence_reviews: Iterable[OracleEvidenceReview] = (),
        left_role_markers: Iterable[str] = (),
        right_role_markers: Iterable[str] = (),
        reviewed_operation: CandidateOperation | None = None,
        reviewed_scale: Decimal | None = None,
        reviewed_left_slot: str | None = None,
        reviewed_binding_policy: OperandBindingPolicy | None = None,
    ) -> Receipt:
        if not reviewer.strip():
            raise ValueError("hypothesis-space decision requires a named reviewer")
        proposal = self._generated_hypothesis_proposals[proposal_id]
        review_records = tuple(evidence_reviews)
        left_markers = tuple(dict.fromkeys(marker.strip() for marker in left_role_markers))
        right_markers = tuple(dict.fromkeys(marker.strip() for marker in right_role_markers))
        if any(
            audit.proposal_id == proposal_id
            for audit in self._hypothesis_decision_audits
        ):
            return Receipt(False, f"state unchanged: proposal {proposal_id} already decided")
        selected = None
        if decision is HypothesisDecision.SELECT:
            if not hypothesis_id:
                raise ValueError("select decision requires a hypothesis id")
            selected = next(
                (
                    hypothesis
                    for hypothesis in proposal.hypotheses
                    if hypothesis.hypothesis_id == hypothesis_id
                ),
                None,
            )
            if selected is None:
                raise KeyError(hypothesis_id)
            if evidence_request:
                raise ValueError("select decision cannot include an evidence request")
            if not review_records:
                raise ValueError(
                    "select decision requires a complete evidence review for every hypothesis and witness"
                )
            if reviewed_operation is None or reviewed_scale is None:
                raise ValueError(
                    "select decision requires an explicit reviewed operation and scale"
                )
            if reviewed_binding_policy is None:
                raise ValueError(
                    "select decision requires an explicit reviewed binding policy"
                )
            if (
                selected.operation is not reviewed_operation
                or selected.scale != reviewed_scale
            ):
                raise ValueError(
                    "selected hypothesis does not match the reviewed operation and scale"
                )
            if selected.binding_policy is not reviewed_binding_policy:
                raise ValueError(
                    "selected hypothesis does not match the reviewed binding policy"
                )
            slot_features = proposal.signature.split("|slots:", 1)[-1].split(",")
            expected_reviews = {
                (hypothesis.hypothesis_id, witness.issue_id, witness.original_text):
                _oracle_review_row_id(
                    proposal_id,
                    hypothesis.hypothesis_id,
                    witness.issue_id,
                )
                for hypothesis in proposal.hypotheses
                for witness in proposal.shadow_witnesses
            }
            actual_reviews = {
                (review.hypothesis_id, review.witness_issue_id, review.witness_text)
                for review in review_records
            }
            if (
                len(review_records) != len(expected_reviews)
                or actual_reviews != set(expected_reviews)
                or len({review.matrix_row_id for review in review_records})
                != len(expected_reviews)
            ):
                raise ValueError(
                    "evidence review must cover every hypothesis against every witness exactly once"
                )
            for review in review_records:
                hypothesis = next(
                    hypothesis
                    for hypothesis in proposal.hypotheses
                    if hypothesis.hypothesis_id == review.hypothesis_id
                )
                expected_assessment = (
                    OracleEvidenceAssessment.SUPPORTS
                    if hypothesis.operation is reviewed_operation
                    and hypothesis.scale == reviewed_scale
                    and hypothesis.binding_policy is reviewed_binding_policy
                    and (
                        hypothesis.binding_policy
                        is OperandBindingPolicy.UNORDERED
                        or bool(left_markers)
                        or hypothesis.left_slot == reviewed_left_slot
                    )
                    else OracleEvidenceAssessment.NOT_SELECTED
                )
                expected_role_order = _surface_role_order_from_markers(
                    review.witness_text,
                    left_markers,
                    right_markers,
                )
                if (
                    not review.rationale.strip()
                    or not review.text_cues
                    or review.matrix_row_id
                    != expected_reviews[
                        (
                            review.hypothesis_id,
                            review.witness_issue_id,
                            review.witness_text,
                        )
                    ]
                    or review.matrix_row_id not in review.rationale
                    or set(review.reviewed_dimensions)
                    != {"operation", "scale", "binding", "structure", "units"}
                    or review.surface_role_order != expected_role_order
                    or review.assessment is not expected_assessment
                    or review.assessment is OracleEvidenceAssessment.UNRESOLVED
                    or review.binding_policy is not hypothesis.binding_policy
                    or any(
                        not cue or cue not in review.witness_text
                        for cue in review.text_cues
                    )
                ):
                    raise ValueError(
                        "each evidence review requires literal text cues and a rationale"
                    )
            selected_reviews = tuple(
                review
                for review in review_records
                if review.hypothesis_id == selected.hypothesis_id
            )
            if any(
                review.assessment is not OracleEvidenceAssessment.SUPPORTS
                for review in selected_reviews
            ):
                raise ValueError(
                    "selected hypothesis must be supported for every witness"
                )
            if reviewed_binding_policy is OperandBindingPolicy.UNORDERED:
                expected_slots = tuple(
                    f"slot-{_slot_label(index - 1)}:{feature}"
                    for index, feature in enumerate(slot_features, start=1)
                )
                selected_slots = (
                    selected.operand_slots
                    if selected.operand_slots
                    else (selected.left_slot, selected.right_slot)
                )
                if left_markers or right_markers or reviewed_left_slot is not None:
                    raise ValueError(
                        "unordered binding review cannot include directional role markers or a left slot"
                    )
                if (
                    len(expected_slots) < 2
                    or selected_slots != expected_slots
                    or (
                        len(expected_slots) > 2
                        and selected.operation is not CandidateOperation.ADD
                    )
                ):
                    raise ValueError(
                        "unordered binding must use the canonical complete operand sequence"
                    )
            else:
                if bool(left_markers) != bool(right_markers):
                    raise ValueError(
                        "semantic role binding requires both left and right role markers"
                    )
                if left_markers:
                    if reviewed_left_slot is not None:
                        raise ValueError(
                            "semantic role binding cannot also specify a surface slot"
                        )
                elif (
                    reviewed_left_slot is None
                    or selected.left_slot != reviewed_left_slot
                ):
                    raise ValueError(
                        "selection requires an explicit left-slot binding review"
                    )
                if (
                    len(slot_features) > 1
                    and len(set(slot_features)) == 1
                ):
                    if (
                        not left_markers
                        and not _signature_has_semantic_role_binding(
                            proposal.signature
                        )
                    ):
                        raise ValueError(
                            "same-feature slots require semantic role markers before selection"
                        )
            if left_markers:
                for witness in proposal.shadow_witnesses:
                    slots = _extract_abstract_slots(witness.original_text)
                    if (
                        slots is None
                        or _match_role_markers(
                            slots, left_markers, witness.original_text
                        )
                        is None
                        or _match_role_markers(
                            slots, right_markers, witness.original_text
                        )
                        is None
                        or _match_role_markers(
                            slots, left_markers, witness.original_text
                        )
                        == _match_role_markers(
                            slots, right_markers, witness.original_text
                        )
                    ):
                        raise ValueError(
                            "semantic role markers must identify distinct numeric slots in every witness"
                        )
        elif decision is HypothesisDecision.REJECT_ALL:
            if hypothesis_id is not None:
                raise ValueError("reject-all decision cannot select a hypothesis")
            expected_reviews = {
                (hypothesis.hypothesis_id, witness.issue_id, witness.original_text):
                _oracle_review_row_id(
                    proposal_id,
                    hypothesis.hypothesis_id,
                    witness.issue_id,
                )
                for hypothesis in proposal.hypotheses
                for witness in proposal.shadow_witnesses
            }
            actual_reviews = {
                (review.hypothesis_id, review.witness_issue_id, review.witness_text)
                for review in review_records
            }
            if (
                len(review_records) != len(expected_reviews)
                or actual_reviews != set(expected_reviews)
                or len({review.matrix_row_id for review in review_records})
                != len(expected_reviews)
            ):
                raise ValueError(
                    "reject-all decision requires a complete hypothesis/witness review matrix"
                )
            for review in review_records:
                hypothesis = next(
                    item
                    for item in proposal.hypotheses
                    if item.hypothesis_id == review.hypothesis_id
                )
                expected_role_order = _surface_role_order_from_markers(
                    review.witness_text,
                    left_markers,
                    right_markers,
                )
                if (
                    review.matrix_row_id
                    != expected_reviews[
                        (
                            review.hypothesis_id,
                            review.witness_issue_id,
                            review.witness_text,
                        )
                    ]
                    or review.matrix_row_id not in review.rationale
                    or not review.rationale.strip()
                    or not review.text_cues
                    or set(review.reviewed_dimensions)
                    != {"operation", "scale", "binding", "structure", "units"}
                    or review.surface_role_order != expected_role_order
                    or review.binding_policy is not hypothesis.binding_policy
                    or any(
                        not cue or cue not in review.witness_text
                        for cue in review.text_cues
                    )
                ):
                    raise ValueError(
                        "reject-all matrix rows require literal cues and a cited rationale"
                    )
        elif decision is HypothesisDecision.REQUEST_EVIDENCE:
            if not evidence_request or not evidence_request.strip():
                raise ValueError("request-evidence decision requires a request")
            if hypothesis_id is not None:
                raise ValueError("request-evidence decision cannot select a hypothesis")
        else:
            raise ValueError(f"unsupported hypothesis decision: {decision}")

        rejected_count = (
            len(proposal.hypotheses) - 1
            if decision is HypothesisDecision.SELECT
            else len(proposal.hypotheses)
            if decision is HypothesisDecision.REJECT_ALL
            else 0
        )
        audit = HypothesisDecisionAudit(
            proposal_id=proposal_id,
            space_size=len(proposal.hypotheses),
            decision=decision,
            selected_hypothesis_id=selected.hypothesis_id if selected else None,
            rejected_hypothesis_count=rejected_count,
            reviewer=reviewer,
            evidence_request=evidence_request,
            evidence_reviews=review_records,
            reviewed_matrix_row_ids=tuple(
                review.matrix_row_id for review in review_records
            ),
            left_role_markers=left_markers,
            right_role_markers=right_markers,
            reviewed_operation=reviewed_operation,
            reviewed_scale=reviewed_scale,
            reviewed_left_slot=reviewed_left_slot,
            reviewed_binding_policy=reviewed_binding_policy,
            enumerated_operations=proposal.enumerated_operations,
            enumerated_scales=proposal.enumerated_scales,
            enumerated_binding_policies=proposal.enumerated_binding_policies,
            operator_scale_policy=proposal.operator_scale_policy,
            operator_scale_reasoning=proposal.operator_scale_reasoning,
            approval_guard_version=APPROVAL_GUARD_VERSION,
            approval_guard_predecessor=APPROVAL_GUARD_PREDECESSOR,
        )
        self._hypothesis_decision_audits.append(audit)
        if decision is not HypothesisDecision.SELECT or selected is None:
            return Receipt(
                False,
                f"{reviewer} recorded {decision.value} for proposal {proposal_id}; "
                f"space size {len(proposal.hypotheses)}",
            )

        selected_hypothesis = replace(
            selected,
            uncertainty=HypothesisUncertainty.ORACLE_SELECTED_UNVERIFIED,
            left_role_markers=left_markers,
            right_role_markers=right_markers,
        )
        rule = CandidateRuleSpec(
            rule_id=f"generated.abstract.{proposal_id}.{selected.hypothesis_id}",
            formula=selected.formula,
            input_shape=CandidateInputShape.ABSTRACT_RELATION,
            operation=selected.operation,
            hypothesis=selected_hypothesis,
        )
        approved_at = _utc_timestamp()
        if proposal.source_log is not None:
            proposal.source_log.resolve_cluster(
                proposal.shadow_witnesses,
                reviewer,
                f"oracle selected hypothesis {selected.hypothesis_id}",
            )
        previous = self.current
        upgraded = DatasetVersion.create(
            previous.version + 1,
            (*previous.rules, rule.formula),
            previous.version,
        )
        self._versions.append(upgraded)
        self._approved_generated.add(proposal_id)
        self._signed_generated_rules.append(
            SignedRule(
                proposal_id,
                rule,
                reviewer,
                status_history=(
                    RuleStatusTransition(
                        timestamp=approved_at,
                        actor=ShadowActor.APPROVER,
                        actor_name=reviewer,
                        from_status=None,
                        to_status=RuleStatus.ACTIVE,
                    ),
                ),
            )
        )
        self._record_rule_lifecycle_transition(
            proposal_id,
            rule.rule_id,
            RuleLifecycleStatus.APPROVED,
            trigger_witness_ids=(
                witness.issue_id for witness in proposal.shadow_witnesses
            ),
            review_scope="selected hypothesis across all proposal witnesses",
            matrix_evidence=(
                f"selected_hypothesis={selected.hypothesis_id}",
                f"review_rows={len(review_records)}",
                f"rejected_hypotheses={rejected_count}",
            ),
            decision_reason=(
                "named oracle selected the operation after complete witness review"
            ),
            reviewer=reviewer,
        )
        self.replay_pipeline.on_rules_activated(len(previous.rules), reviewer)
        return Receipt(
            True,
            f"{reviewer} selected {selected.hypothesis_id} from "
            f"{len(proposal.hypotheses)} hypotheses; "
            f"{rejected_count} rejected; dataset v{upgraded.version} activated",
        )

    def approve_generated(
        self,
        proposal_id: int,
        reviewer: str,
        additional_replay_cases: Iterable[ReplayCase] = (),
    ) -> Receipt:
        if not reviewer.strip():
            raise ValueError("generated proposal approval requires a named reviewer")
        proposal = self._generated_proposals[proposal_id]
        if proposal_id in self._approved_generated:
            return Receipt(False, f"state unchanged: proposal {proposal_id} already approved")
        all_replay_cases = (*proposal.replay_cases, *tuple(additional_replay_cases))
        for case in all_replay_cases:
            actual = proposal.rule.evaluate(case.input)
            if actual != case.expected:
                return Receipt(
                    False,
                    f"replay mismatch for {case.input!r}: expected "
                    f"{case.expected!r}, got {actual!r}",
                )
        previous_rule_entry = next(
            (
                (index, signed_rule)
                for index, signed_rule in reversed(
                    tuple(enumerate(self._signed_generated_rules))
                )
                if signed_rule.rule.input_shape is proposal.rule.input_shape
            ),
            None,
        )
        previous_rule_index, previous_rule = (
            previous_rule_entry
            if previous_rule_entry is not None
            else (None, None)
        )
        if proposal.source_log is not None:
            proposal.source_log.resolve_cluster(
                proposal.shadow_witnesses,
                reviewer,
                f"approved generated rule {proposal.rule.rule_id}",
            )
        previous = self.current
        upgraded = DatasetVersion.create(
            previous.version + 1,
            (*previous.rules, proposal.rule.formula),
            previous.version,
        )
        self._versions.append(upgraded)
        self._approved_generated.add(proposal_id)
        approved_at = _utc_timestamp()
        self._signed_generated_rules.append(
            SignedRule(
                proposal_id,
                proposal.rule,
                reviewer,
                status_history=(
                    RuleStatusTransition(
                        timestamp=approved_at,
                        actor=ShadowActor.APPROVER,
                        actor_name=reviewer,
                        from_status=None,
                        to_status=RuleStatus.ACTIVE,
                    ),
                ),
            )
        )
        if previous_rule is not None and previous_rule.rule != proposal.rule:
            previous_status = previous_rule.status
            if previous_status is not RuleStatus.DISABLED_BUT_VISIBLE:
                transition = RuleStatusTransition(
                    timestamp=approved_at,
                    actor=ShadowActor.APPROVER,
                    actor_name=reviewer,
                    from_status=previous_status,
                    to_status=RuleStatus.DISABLED_BUT_VISIBLE,
                )
                self._signed_generated_rules[previous_rule_index] = replace(
                    previous_rule,
                    status=RuleStatus.DISABLED_BUT_VISIBLE,
                    status_history=(*previous_rule.status_history, transition),
                )
            self._rule_revisions.append(
                RuleRevisionRecord(
                    timestamp=approved_at,
                    reviewer=reviewer,
                    input_shape=proposal.rule.input_shape,
                    previous_proposal_id=previous_rule.proposal_id,
                    new_proposal_id=proposal_id,
                    previous_rule_id=previous_rule.rule.rule_id,
                    new_rule_id=proposal.rule.rule_id,
                    previous_formula=previous_rule.rule.formula,
                    new_formula=proposal.rule.formula,
                )
            )
            previous_lifecycle = self._rule_lifecycle_status.get(
                previous_rule.proposal_id
            )
            if previous_lifecycle not in {
                RuleLifecycleStatus.REVOKED,
                RuleLifecycleStatus.QUARANTINED,
                RuleLifecycleStatus.SUPERSEDED,
            }:
                self._record_rule_lifecycle_transition(
                    previous_rule.proposal_id,
                    previous_rule.rule.rule_id,
                    RuleLifecycleStatus.SUPERSEDED,
                    trigger_witness_ids=(
                        witness.issue_id for witness in proposal.shadow_witnesses
                    ),
                    review_scope="same input shape; old rule execution disabled",
                    matrix_evidence=(
                        f"old_formula={previous_rule.rule.formula}",
                        f"new_formula={proposal.rule.formula}",
                        f"historical_answers="
                        f"{sum(answer.proposal_id == previous_rule.proposal_id for answer in self._generated_answer_history)}",
                    ),
                    decision_reason="new approved boundary supersedes the prior rule",
                    reviewer=reviewer,
                    affected_answer_ids=(
                        answer.answer_id
                        for answer in self._generated_answer_history
                        if answer.proposal_id == previous_rule.proposal_id
                    ),
                    boundary_diff=(
                        f"{previous_rule.rule.formula} -> "
                        f"{proposal.rule.formula}"
                    ),
                )
        self._record_rule_lifecycle_transition(
            proposal_id,
            proposal.rule.rule_id,
            (
                RuleLifecycleStatus.REVISED
                if previous_rule is not None
                and previous_rule.rule != proposal.rule
                else RuleLifecycleStatus.APPROVED
            ),
            trigger_witness_ids=(
                witness.issue_id for witness in proposal.shadow_witnesses
            ),
            review_scope="candidate rule across every replay witness",
            matrix_evidence=(
                f"signature={proposal.signature}",
                f"replay_cases_passed={len(all_replay_cases)}",
            ),
            decision_reason="named approval followed successful replay",
            reviewer=reviewer,
            boundary_diff=(
                f"{previous_rule.rule.formula} -> {proposal.rule.formula}"
                if previous_rule is not None
                and previous_rule.rule != proposal.rule
                else None
            ),
        )
        self.replay_pipeline.on_rules_activated(len(previous.rules), reviewer)
        return Receipt(
            True,
            f"{reviewer} approved generated proposal {proposal_id}; "
            f"dataset v{upgraded.version} activated",
        )

    def evaluate_signed_generated_rule(
        self, text: str
    ) -> tuple[SignedRule, str, tuple[str, ...]] | None:
        for signed_rule in reversed(self._signed_generated_rules):
            if signed_rule.status not in {RuleStatus.ACTIVE, RuleStatus.CHALLENGED}:
                continue
            lifecycle_status = self._rule_lifecycle_status.get(
                signed_rule.proposal_id
            )
            if lifecycle_status in {
                RuleLifecycleStatus.UNDER_REVIEW,
                RuleLifecycleStatus.REVOKED,
                RuleLifecycleStatus.QUARANTINED,
                RuleLifecycleStatus.SUPERSEDED,
            }:
                continue
            result, evidence = signed_rule.rule.evaluate_with_evidence(text)
            if result is None:
                continue
            provenance = self._validated_expansion_provenance(
                signed_rule,
                evidence,
            )
            if provenance is not None:
                return signed_rule, result, (
                    *evidence,
                    *provenance,
                    f"signed rule: {signed_rule.rule.rule_id}",
                    f"approved by: {signed_rule.reviewer}",
                    f"generated lineage: {signed_rule.origin_lineage.value}",
                )
        return None

    def execute_signed_generated_rule(self, text: str) -> tuple[SignedRule, str] | None:
        evaluated = self.evaluate_signed_generated_rule(text)
        if evaluated is None:
            return None
        signed_rule, result, _ = evaluated
        return signed_rule, result

    def _validated_expansion_provenance(
        self,
        signed_rule: SignedRule,
        source_evidence: tuple[str, ...],
    ) -> tuple[str, ...] | None:
        if (
            signed_rule not in self._signed_generated_rules
            or not signed_rule.reviewer.strip()
            or signed_rule.origin_lineage is not ProposalLineage.GENERATED_NOT_SIGNED
        ):
            return None
        source_binding = next(
            (
                item
                for item in source_evidence
                if item.startswith("source_binding: current-input ")
            ),
            None,
        )
        if source_binding is None:
            return None

        lifecycle_events = tuple(
            event
            for event in self._rule_lifecycle_events
            if event.proposal_id == signed_rule.proposal_id
        )
        candidate_event = next(
            (
                event
                for event in lifecycle_events
                if event.to_status is RuleLifecycleStatus.CANDIDATE
            ),
            None,
        )
        approval_event = next(
            (
                event
                for event in reversed(lifecycle_events)
                if event.to_status
                in {RuleLifecycleStatus.APPROVED, RuleLifecycleStatus.REVISED}
                and event.reviewer == signed_rule.reviewer
            ),
            None,
        )
        if candidate_event is None or approval_event is None:
            return None

        if signed_rule.rule.hypothesis is not None:
            proposal = self._generated_hypothesis_proposals.get(
                signed_rule.proposal_id
            )
            audit = next(
                (
                    item
                    for item in reversed(self._hypothesis_decision_audits)
                    if item.proposal_id == signed_rule.proposal_id
                    and item.decision is HypothesisDecision.SELECT
                    and item.selected_hypothesis_id
                    == signed_rule.rule.hypothesis.hypothesis_id
                    and item.reviewer == signed_rule.reviewer
                ),
                None,
            )
            if proposal is None or audit is None:
                return None
            if any(witness.issue_id is None for witness in proposal.shadow_witnesses):
                return None
            expected_pairs = {
                (hypothesis.hypothesis_id, witness.issue_id)
                for hypothesis in proposal.hypotheses
                for witness in proposal.shadow_witnesses
            }
            reviewed_pairs = {
                (review.hypothesis_id, review.witness_issue_id)
                for review in audit.evidence_reviews
            }
            expected_rows = {
                _oracle_review_row_id(
                    signed_rule.proposal_id,
                    hypothesis_id,
                    issue_id,
                )
                for hypothesis_id, issue_id in expected_pairs
            }
            reviewed_rows = {
                review.matrix_row_id for review in audit.evidence_reviews
            }
            if (
                reviewed_pairs != expected_pairs
                or reviewed_rows != expected_rows
                or set(audit.reviewed_matrix_row_ids) != expected_rows
            ):
                return None
            causal_detail = (
                f"proposal-{signed_rule.proposal_id}"
                f" -> selected:{audit.selected_hypothesis_id}"
                f" -> reviewer:{audit.reviewer}"
                f" -> lifecycle-event:{approval_event.event_id}"
            )
        else:
            proposal = self._generated_proposals.get(signed_rule.proposal_id)
            if (
                proposal is None
                or signed_rule.proposal_id not in self._approved_generated
                or len(proposal.replay_cases) != len(proposal.shadow_witnesses)
                or any(
                    case.input != witness.original_text
                    for case, witness in zip(
                        proposal.replay_cases,
                        proposal.shadow_witnesses,
                    )
                )
            ):
                return None
            causal_detail = (
                f"proposal-{signed_rule.proposal_id}"
                f" -> replayed-witnesses:{len(proposal.shadow_witnesses)}"
                f" -> reviewer:{signed_rule.reviewer}"
                f" -> lifecycle-event:{approval_event.event_id}"
            )

        return (
            f"approved_artifact: generated-proposal-{signed_rule.proposal_id}; "
            f"reviewer={signed_rule.reviewer}",
            f"oracle_causal_chain: {causal_detail}",
            f"current_input_source_binding: {source_binding}",
        )

    def observe_generated_answer(
        self,
        text: str,
        signed_rule: SignedRule,
        answer: str,
    ) -> tuple[ShadowIssue, ...]:
        _, source_evidence = signed_rule.rule.evaluate_with_evidence(text)
        provenance = self._validated_expansion_provenance(
            signed_rule,
            source_evidence,
        )
        if provenance is None:
            raise ValueError(
                "generated answer requires approved artifact, oracle causal "
                "chain, and current-input source binding"
            )
        question_key = re.sub(r"[\s,，、。.!！?？]+", "", text.strip())
        current = GeneratedAnswerRecord(
            answer_id=self._next_answer_id,
            original_text=text,
            question_key=question_key,
            answer=answer,
            rule=signed_rule.rule,
            proposal_id=signed_rule.proposal_id,
            answered_at=_utc_timestamp(),
            provenance=provenance,
        )
        self._next_answer_id += 1
        detected: list[ShadowIssue] = []
        for previous in self._generated_answer_history:
            if previous.rule.input_shape is not signed_rule.rule.input_shape:
                continue
            revision_known = self._has_revision_path(
                previous.proposal_id,
                signed_rule.proposal_id,
            )
            if previous.question_key == current.question_key and previous.answer != answer:
                evidence_level = (
                    EvidenceLevel.CROSS_REVISION_CONFLICT
                    if revision_known
                    else EvidenceLevel.INTERNAL_INCONSISTENCY
                )
                detail = (
                    f"same question returned {previous.answer!r} "
                    f"then {answer!r}; previous proposal {previous.proposal_id}, "
                    f"current proposal {signed_rule.proposal_id}"
                )
                detected.append(
                    self.shadow_log.record_automated_regression(
                        previous.original_text,
                        previous.rule.rule_id,
                        evidence_level,
                        "cross_falsification"
                        if revision_known
                        else "consistency_sentinel",
                        detail,
                    )
                )
            elif revision_known:
                old_prediction = previous.rule.evaluate(text)
                new_prediction = signed_rule.rule.evaluate(previous.original_text)
                if (
                    (old_prediction is not None and old_prediction != answer)
                    or (
                        new_prediction is not None
                        and new_prediction != previous.answer
                    )
                ):
                    detail = (
                        f"same shape revision conflicts with historical answer "
                        f"{previous.answer!r}; current answer is {answer!r}; "
                        f"old-rule prediction on current input={old_prediction!r}, "
                        f"new-rule prediction on historical input={new_prediction!r}"
                    )
                    detected.append(
                        self.shadow_log.record_automated_regression(
                            previous.original_text,
                            previous.rule.rule_id,
                            EvidenceLevel.CROSS_REVISION_CONFLICT,
                            "cross_falsification",
                            detail,
                        )
                    )
        self._generated_answer_history.append(current)
        return tuple(detected)

    def _has_revision_path(self, previous_proposal_id: int, current_proposal_id: int) -> bool:
        if previous_proposal_id == current_proposal_id:
            return False
        pending = [previous_proposal_id]
        visited: set[int] = set()
        while pending:
            proposal_id = pending.pop()
            if proposal_id in visited:
                continue
            visited.add(proposal_id)
            for revision in self._rule_revisions:
                if revision.previous_proposal_id != proposal_id:
                    continue
                if revision.new_proposal_id == current_proposal_id:
                    return True
                pending.append(revision.new_proposal_id)
        return False

    def challenge_frequency(self, rule_id: str) -> int:
        return sum(
            issue.related_rule == rule_id
            and issue.evidence_level is EvidenceLevel.BARE_CHALLENGE
            for issue in self.shadow_log.issues_for_track(ShadowTrack.REGRESSION)
        )

    def challenge_counts_by_reporter(self, rule_id: str) -> dict[str, int]:
        counts: dict[str, int] = {}
        for issue in self.shadow_log.issues_for_track(ShadowTrack.REGRESSION):
            reporter = issue.reporter_signature
            if (
                issue.related_rule == rule_id
                and issue.evidence_level is EvidenceLevel.BARE_CHALLENGE
                and reporter is not None
            ):
                counts[reporter] = counts.get(reporter, 0) + 1
        return counts

    def falsify(
        self,
        rule_id: str,
        evidence_text: str,
        reporter: str,
        related_input: str | None = None,
    ) -> ShadowIssue:
        if not reporter.strip():
            raise ValueError("falsification requires a named reporter")
        matching_indices = tuple(
            index
            for index, signed_rule in enumerate(self._signed_generated_rules)
            if signed_rule.rule.rule_id == rule_id
            and signed_rule.status in {RuleStatus.ACTIVE, RuleStatus.CHALLENGED}
        )
        if not matching_indices:
            raise KeyError(f"no active or challenged generated rule {rule_id!r}")
        evidence_level, repair_case = self._classify_falsification(
            self._signed_generated_rules[matching_indices[-1]],
            evidence_text,
            related_input,
        )
        issue = self.shadow_log.record_regression(
            evidence_text,
            reporter,
            rule_id=rule_id,
            related_input=related_input,
            evidence_level=evidence_level,
        )
        if evidence_level is EvidenceLevel.BARE_CHALLENGE:
            for index in matching_indices:
                signed_rule = self._signed_generated_rules[index]
                if signed_rule.status is not RuleStatus.ACTIVE:
                    continue
                transition = RuleStatusTransition(
                    timestamp=_utc_timestamp(),
                    actor=ShadowActor.FALSIFICATION,
                    actor_name=reporter,
                    from_status=RuleStatus.ACTIVE,
                    to_status=RuleStatus.CHALLENGED,
                    issue_id=issue.issue_id,
                )
                self._signed_generated_rules[index] = replace(
                    signed_rule,
                    status=RuleStatus.CHALLENGED,
                    status_history=(*signed_rule.status_history, transition),
                )
            if self.challenge_frequency(rule_id) >= 2:
                review_issue_ids = tuple(
                    regression.issue_id
                    for regression in self.shadow_log.issues_for_track(
                        ShadowTrack.REGRESSION
                    )
                    if regression.related_rule == rule_id
                    and regression.evidence_level is EvidenceLevel.BARE_CHALLENGE
                )
                for index in matching_indices:
                    signed_rule = self._signed_generated_rules[index]
                    self._record_rule_lifecycle_transition(
                        signed_rule.proposal_id,
                        signed_rule.rule.rule_id,
                        RuleLifecycleStatus.UNDER_REVIEW,
                        trigger_witness_ids=review_issue_ids,
                        review_scope="rule-wide systematic falsification review",
                        matrix_evidence=(
                            f"independent_bare_challenges={len(review_issue_ids)}",
                            "review threshold reached; execution paused",
                        ),
                        decision_reason=(
                            "repeated challenge evidence requires named rule review"
                        ),
                        reviewer=reporter,
                        affected_answer_ids=(
                            answer.answer_id
                            for answer in self._generated_answer_history
                            if answer.proposal_id == signed_rule.proposal_id
                        ),
                    )
                pending_for_rule = any(
                    proposal.rule_id == rule_id
                    for proposal in self.pending_downgrade_proposals
                )
                if not pending_for_rule:
                    reporter_counts = self.challenge_counts_by_reporter(rule_id)
                    issue_ids = tuple(
                        regression.issue_id
                        for regression in self.shadow_log.issues_for_track(
                            ShadowTrack.REGRESSION
                        )
                        if regression.related_rule == rule_id
                        and regression.evidence_level is EvidenceLevel.BARE_CHALLENGE
                    )
                    proposal = DowngradeProposal(
                        proposal_id=self._next_id,
                        rule_id=rule_id,
                        issue_ids=issue_ids,
                        reporter_counts=tuple(sorted(reporter_counts.items())),
                        created_at=_utc_timestamp(),
                    )
                    self._downgrade_proposals[proposal.proposal_id] = proposal
                    self._next_id += 1
            return issue

        for index in matching_indices:
            signed_rule = self._signed_generated_rules[index]
            transition = RuleStatusTransition(
                timestamp=_utc_timestamp(),
                actor=ShadowActor.FALSIFICATION,
                actor_name=reporter,
                from_status=signed_rule.status,
                to_status=RuleStatus.DISABLED_BUT_VISIBLE,
                issue_id=issue.issue_id,
            )
            self._signed_generated_rules[index] = replace(
                signed_rule,
                status=RuleStatus.DISABLED_BUT_VISIBLE,
                status_history=(*signed_rule.status_history, transition),
            )
            self._record_rule_lifecycle_transition(
                signed_rule.proposal_id,
                signed_rule.rule.rule_id,
                RuleLifecycleStatus.QUARANTINED,
                trigger_witness_ids=(issue.issue_id,),
                review_scope="rule-wide; validated counterexample",
                matrix_evidence=(
                    issue.evidence_detail or evidence_text,
                    f"evidence_level={evidence_level.value}",
                ),
                decision_reason=(
                    "validated counterexample blocks further generated answers"
                ),
                reviewer=reporter,
                affected_answer_ids=(
                    answer.answer_id
                    for answer in self._generated_answer_history
                    if answer.proposal_id == signed_rule.proposal_id
                ),
            )
        if repair_case is not None:
            repair = RegressionRepairProposal(
                proposal_id=self._next_id,
                rule_id=rule_id,
                issue_id=issue.issue_id,
                replay_cases=(repair_case,),
                reporter_signature=reporter,
                created_at=_utc_timestamp(),
            )
            self._regression_repairs[repair.proposal_id] = repair
            self._next_id += 1
        return issue

    def approve_downgrade(self, proposal_id: int, reviewer: str) -> Receipt:
        if not reviewer.strip():
            raise ValueError("downgrade requires a named approver")
        proposal = self._downgrade_proposals[proposal_id]
        if proposal_id in self._dismissed_downgrades:
            return Receipt(False, f"state unchanged: downgrade {proposal_id} was withdrawn")
        if proposal_id in self._approved_downgrades:
            return Receipt(False, f"state unchanged: downgrade {proposal_id} already approved")
        indices = tuple(
            index
            for index, rule in enumerate(self._signed_generated_rules)
            if rule.rule.rule_id == proposal.rule_id
            and rule.status is RuleStatus.CHALLENGED
        )
        if not indices:
            return Receipt(False, "no challenged rule to downgrade")
        issue_id = proposal.issue_ids[-1]
        for index in indices:
            signed_rule = self._signed_generated_rules[index]
            transition = RuleStatusTransition(
                timestamp=_utc_timestamp(),
                actor=ShadowActor.APPROVER,
                actor_name=reviewer,
                from_status=signed_rule.status,
                to_status=RuleStatus.DISABLED_BUT_VISIBLE,
                issue_id=issue_id,
            )
            self._signed_generated_rules[index] = replace(
                signed_rule,
                status=RuleStatus.DISABLED_BUT_VISIBLE,
                status_history=(*signed_rule.status_history, transition),
            )
            self._record_rule_lifecycle_transition(
                signed_rule.proposal_id,
                signed_rule.rule.rule_id,
                RuleLifecycleStatus.REVOKED,
                trigger_witness_ids=proposal.issue_ids,
                review_scope="rule-wide downgrade after named review",
                matrix_evidence=(
                    f"reviewed_issue_ids={proposal.issue_ids}",
                    f"reporter_counts={proposal.reporter_counts}",
                ),
                decision_reason="named reviewer approved generated-rule downgrade",
                reviewer=reviewer,
                affected_answer_ids=(
                    answer.answer_id
                    for answer in self._generated_answer_history
                    if answer.proposal_id == signed_rule.proposal_id
                ),
            )
        self._approved_downgrades.add(proposal_id)
        return Receipt(True, f"{reviewer} approved downgrade of {proposal.rule_id}")

    def restore_challenged_rule(self, rule_id: str, reviewer: str) -> Receipt:
        if not reviewer.strip():
            raise ValueError("challenge resolution requires a named reviewer")
        indices = tuple(
            index
            for index, rule in enumerate(self._signed_generated_rules)
            if rule.rule.rule_id == rule_id and rule.status is RuleStatus.CHALLENGED
        )
        if not indices:
            return Receipt(False, f"no challenged generated rule {rule_id!r}")
        challenge_issues = tuple(
            issue
            for issue in self.shadow_log.issues_for_track(ShadowTrack.REGRESSION)
            if issue.related_rule == rule_id
            and issue.evidence_level is EvidenceLevel.BARE_CHALLENGE
        )
        issue_id = challenge_issues[-1].issue_id if challenge_issues else None
        for index in indices:
            signed_rule = self._signed_generated_rules[index]
            transition = RuleStatusTransition(
                timestamp=_utc_timestamp(),
                actor=ShadowActor.APPROVER,
                actor_name=reviewer,
                from_status=RuleStatus.CHALLENGED,
                to_status=RuleStatus.ACTIVE,
                issue_id=issue_id,
            )
            self._signed_generated_rules[index] = replace(
                signed_rule,
                status=RuleStatus.ACTIVE,
                status_history=(*signed_rule.status_history, transition),
            )
            self._record_rule_lifecycle_transition(
                signed_rule.proposal_id,
                signed_rule.rule.rule_id,
                RuleLifecycleStatus.APPROVED,
                trigger_witness_ids=(issue_id,) if issue_id is not None else (),
                review_scope="rule-wide challenge resolution",
                matrix_evidence=("named reviewer restored service status",),
                decision_reason="review found insufficient validated contrary evidence",
                reviewer=reviewer,
            )
        for proposal_id, proposal in self._downgrade_proposals.items():
            if (
                proposal.rule_id == rule_id
                and proposal_id not in self._approved_downgrades
            ):
                self._dismissed_downgrades.add(proposal_id)
        return Receipt(True, f"{reviewer} restored challenged rule {rule_id}")

    @staticmethod
    def _classify_falsification(
        signed_rule: SignedRule,
        evidence_text: str,
        related_input: str | None,
    ) -> tuple[EvidenceLevel, ReplayCase | None]:
        template = CANDIDATE_TEMPLATES_BY_SHAPE.get(signed_rule.rule.input_shape)
        if template is None:
            return EvidenceLevel.BARE_CHALLENGE, None
        reference_rule = CandidateRuleSpec(
            template.rule_id,
            template.formula,
            template.input_shape,
            template.operation,
        )

        if related_input is not None:
            expected = reference_rule.evaluate(related_input)
            actual = signed_rule.rule.evaluate(related_input)
            claimed = _CORRECTION_VALUE.search(evidence_text)
            expected_value = _RESULT_VALUE.search(expected or "")
            if (
                expected is not None
                and actual != expected
                and claimed is not None
                and expected_value is not None
                and Decimal(claimed.group("value"))
                == Decimal(expected_value.group("value"))
                and claimed.group("unit") == expected_value.group("unit")
            ):
                return (
                    EvidenceLevel.CORRECT_VALUE,
                    ReplayCase(
                        related_input,
                        expected,
                        ReplaySource.REGRESSION_CORRECTION,
                    ),
                )

        counterexample = _COUNTEREXAMPLE_RATIO.search(evidence_text)
        if (
            counterexample is not None
            and signed_rule.rule.input_shape
            is CandidateInputShape.DISTANCE_TIME_TO_SPEED
        ):
            counterexample_input = (
                f"路程{counterexample.group('distance')}m"
                f"时间{counterexample.group('time')}s求速度"
            )
            expected = reference_rule.evaluate(counterexample_input)
            actual = signed_rule.rule.evaluate(counterexample_input)
            if expected is not None and actual != expected:
                return (
                    EvidenceLevel.COUNTEREXAMPLE,
                    ReplayCase(
                        counterexample_input,
                        expected,
                        ReplaySource.REGRESSION_CORRECTION,
                    ),
                )
        return EvidenceLevel.BARE_CHALLENGE, None


class ShadowLog:
    """Append-only issue history with isolated ordinary and regression tracks."""

    def __init__(self) -> None:
        self._entries: list[tuple[str, str]] = []
        self._entry_issue_ids: list[int] = []
        self._issues: dict[int, ShadowIssue] = {}
        self._next_issue_id = 1
        self._review_triggers: list[ShadowReviewTrigger] = []
        self._replay_records: list[ShadowReplayRecord] = []
        self._pipeline_listener: Callable[[ShadowIssue], None] | None = None

    @property
    def entries(self) -> tuple[tuple[str, str], ...]:
        return tuple(self._entries)

    @property
    def review_triggers(self) -> tuple[ShadowReviewTrigger, ...]:
        return tuple(self._review_triggers)

    @property
    def replay_records(self) -> tuple[ShadowReplayRecord, ...]:
        return tuple(self._replay_records)

    @property
    def issues(self) -> tuple[ShadowIssue, ...]:
        return tuple(self._issues.values())

    def get_issue(self, issue_id: int) -> ShadowIssue:
        return self._issues[issue_id]

    def issues_for_track(self, track: ShadowTrack) -> tuple[ShadowIssue, ...]:
        return tuple(issue for issue in self._issues.values() if issue.track is track)

    def set_pipeline_listener(
        self, listener: Callable[[ShadowIssue], None]
    ) -> None:
        self._pipeline_listener = listener

    def record(self, text: str, failure_point: str) -> int:
        issue_id = self._create_issue(
            original_text=text,
            failure_point=failure_point,
            track=ShadowTrack.OPEN,
            actor=ShadowActor.USER,
            actor_name="user",
            detail="unhandled input recorded",
        )
        self._entries.append((text, failure_point))
        self._entry_issue_ids.append(issue_id)
        self._notify_pipeline(issue_id)
        return issue_id

    def record_contradiction(self, text: str, detail: str) -> ShadowIssue:
        issue_id = self._create_issue(
            original_text=text,
            failure_point="contradiction",
            track=ShadowTrack.CONTRADICTION,
            actor=ShadowActor.USER,
            actor_name="user",
            detail="contradictory values detected; input isolated from mining",
            evidence_level=EvidenceLevel.INPUT_CONTRADICTION,
            detection_source="contradiction_detector",
            evidence_detail=detail,
        )
        self._entries.append((text, "contradiction"))
        self._entry_issue_ids.append(issue_id)
        self._notify_pipeline(issue_id)
        return self._issues[issue_id]

    def record_automated_regression(
        self,
        original_text: str,
        rule_id: str,
        evidence_level: EvidenceLevel,
        detection_source: str,
        detail: str,
    ) -> ShadowIssue:
        failure_point = f"automated {detection_source}: {rule_id}"
        issue_id = self._create_issue(
            original_text=original_text,
            failure_point=failure_point,
            track=ShadowTrack.REGRESSION,
            actor=ShadowActor.AUTOMATION,
            actor_name=detection_source,
            detail=detail,
            related_rule=rule_id,
            evidence_level=evidence_level,
            detection_source=detection_source,
            evidence_detail=detail,
        )
        self._entries.append((original_text, failure_point))
        self._entry_issue_ids.append(issue_id)
        self._notify_pipeline(issue_id)
        return self._issues[issue_id]

    def record_regression(
        self,
        evidence_text: str,
        reporter: str,
        rule_id: str,
        related_input: str | None = None,
        evidence_level: EvidenceLevel = EvidenceLevel.BARE_CHALLENGE,
    ) -> ShadowIssue:
        original_text = related_input if related_input is not None else evidence_text
        failure_point = (
            f"challenged rule: {rule_id}"
            if evidence_level is EvidenceLevel.BARE_CHALLENGE
            else f"falsified rule: {rule_id}"
        )
        detail = (
            f"rule {rule_id} challenged; rebuttal retained verbatim"
            if evidence_level is EvidenceLevel.BARE_CHALLENGE
            else f"rule {rule_id} falsified; rebuttal retained verbatim"
        )
        issue_id = self._create_issue(
            original_text=original_text,
            failure_point=failure_point,
            track=ShadowTrack.REGRESSION,
            actor=ShadowActor.FALSIFICATION,
            actor_name=reporter,
            detail=detail,
            related_rule=rule_id,
            rebuttal_text=evidence_text,
            reporter_signature=reporter,
            evidence_level=evidence_level,
        )
        self._entries.append((original_text, failure_point))
        self._entry_issue_ids.append(issue_id)
        self._notify_pipeline(issue_id)
        return self._issues[issue_id]

    def approve_wontfix(self, issue_id: int, reviewer: str) -> ShadowIssue:
        if not reviewer.strip():
            raise ValueError("wontfix requires a named approver")
        return self._transition(
            issue_id,
            ShadowStatus.WONTFIX,
            ShadowActor.APPROVER,
            reviewer,
            "wontfix approved",
        )

    def claim_cluster(
        self,
        events: Iterable[ShadowEvent],
        actor_name: str = "CandidateGenerator",
    ) -> None:
        issue_ids = tuple(dict.fromkeys(event.issue_id for event in events if event.issue_id is not None))
        for issue_id in issue_ids:
            issue = self._issues[issue_id]
            if issue.track is not ShadowTrack.OPEN or issue.status is not ShadowStatus.CLUSTERED:
                raise ValueError(f"shadow issue {issue_id} is not available to claim")
        for issue_id in issue_ids:
            self._transition(
                issue_id,
                ShadowStatus.CLAIMED,
                ShadowActor.GENERATOR,
                actor_name,
                "candidate proposal queued",
            )

    def resolve_cluster(
        self,
        events: Iterable[ShadowEvent],
        reviewer: str,
        detail: str,
    ) -> None:
        issue_ids = tuple(dict.fromkeys(event.issue_id for event in events if event.issue_id is not None))
        for issue_id in issue_ids:
            issue = self._issues[issue_id]
            if issue.track is not ShadowTrack.OPEN or issue.status is not ShadowStatus.CLAIMED:
                raise ValueError(f"shadow issue {issue_id} is not claimed")
        for issue_id in issue_ids:
            self._transition(
                issue_id,
                ShadowStatus.RESOLVED,
                ShadowActor.APPROVER,
                reviewer,
                detail,
            )

    def mine_shadow(self, min_frequency: int = 2) -> tuple[ShadowCluster, ...]:
        if min_frequency < 1:
            raise ValueError("min_frequency must be at least 1")

        grouped: dict[tuple[str, str], list[ShadowEvent]] = {}
        signatures: dict[tuple[str, str], tuple[str, str]] = {}
        for issue in tuple(self._issues.values()):
            if issue.track is not ShadowTrack.OPEN or issue.status not in {
                ShadowStatus.OPEN,
                ShadowStatus.CLUSTERED,
            }:
                continue
            original_text = issue.original_text
            failure_point = issue.failure_point
            signature, shape_class, safe_to_generalize = _abstract_shadow_shape(original_text)
            if safe_to_generalize:
                key = (shape_class, signature)
            elif shape_class == "opaque":
                key = (
                    shape_class,
                    sha256(original_text.encode("utf-8")).hexdigest(),
                )
            else:
                key = (shape_class, signature)
            grouped.setdefault(key, []).append(
                ShadowEvent(original_text, failure_point, issue.issue_id, issue.track)
            )
            signatures[key] = (signature, shape_class)
            if issue.status is ShadowStatus.OPEN:
                self._transition(
                    issue.issue_id,
                    ShadowStatus.CLUSTERED,
                    ShadowActor.GENERATOR,
                    "mine_shadow",
                    f"assigned to shape {signature}",
                )

        return tuple(
            ShadowCluster(
                signature=signatures[key][0],
                events=tuple(events),
                shape_class=signatures[key][1],
                eligible_for_proposal=len(events) >= min_frequency,
                source_log=self,
            )
            for key, events in grouped.items()
        )

    def propose(
        self,
        library: SeedLibrary,
        rule: str,
        replay_cases: Iterable[ReplayCase],
        source_index: int,
    ) -> RuleProposal:
        if source_index < 0 or source_index >= len(self.entries):
            raise IndexError("shadow source index is out of range")
        issue = self._issues[self._entry_issue_ids[source_index]]
        if issue.track is not ShadowTrack.OPEN or issue.status not in {
            ShadowStatus.OPEN,
            ShadowStatus.CLUSTERED,
        }:
            raise ValueError("only ordinary open-track issues may seed proposals")
        _, failure_point = self.entries[source_index]
        return library.submit(rule, replay_cases, f"shadow:{failure_point}")

    def _create_issue(
        self,
        original_text: str,
        failure_point: str,
        track: ShadowTrack,
        actor: ShadowActor,
        actor_name: str,
        detail: str,
        related_rule: str | None = None,
        rebuttal_text: str | None = None,
        reporter_signature: str | None = None,
        evidence_level: EvidenceLevel | None = None,
        detection_source: str | None = None,
        evidence_detail: str | None = None,
    ) -> int:
        issue_id = self._next_issue_id
        self._next_issue_id += 1
        transition = ShadowTransition(
            timestamp=_utc_timestamp(),
            actor=actor,
            actor_name=actor_name,
            from_status=None,
            to_status=ShadowStatus.OPEN,
            detail=detail,
        )
        self._issues[issue_id] = ShadowIssue(
            issue_id=issue_id,
            original_text=original_text,
            failure_point=failure_point,
            track=track,
            status=ShadowStatus.OPEN,
            transitions=(transition,),
            related_rule=related_rule,
            rebuttal_text=rebuttal_text,
            reporter_signature=reporter_signature,
            evidence_level=evidence_level,
            detection_source=detection_source,
            evidence_detail=evidence_detail,
        )
        return issue_id

    def _notify_pipeline(self, issue_id: int) -> None:
        if self._pipeline_listener is not None:
            self._pipeline_listener(self._issues[issue_id])

    def _record_review_trigger(self, trigger: ShadowReviewTrigger) -> None:
        self._review_triggers.append(trigger)

    def _record_replay(self, record: ShadowReplayRecord) -> None:
        if any(
            existing.review_id == record.review_id
            and existing.issue_id == record.issue_id
            for existing in self._replay_records
        ):
            return
        self._replay_records.append(record)

    def _resolve_from_replay(
        self, issue_id: int, answer: str, rules_version: int
    ) -> None:
        issue = self._issues[issue_id]
        detail = f"灭绝复审采用规则库 v{rules_version}: {answer}"
        if issue.status is ShadowStatus.WONTFIX:
            self._transition(
                issue_id,
                ShadowStatus.OPEN,
                ShadowActor.AUTOMATION,
                "extinction_review",
                f"灭绝复审复活；{detail}",
            )
        self._transition(
            issue_id,
            ShadowStatus.RESOLVED,
            ShadowActor.AUTOMATION,
            "extinction_review",
            (
                f"regression 出身；{detail}"
                if issue.track is ShadowTrack.REGRESSION
                else detail
            ),
        )

    def _transition(
        self,
        issue_id: int,
        status: ShadowStatus,
        actor: ShadowActor,
        actor_name: str,
        detail: str,
    ) -> ShadowIssue:
        issue = self._issues[issue_id]
        allowed = {
            ShadowStatus.OPEN: {ShadowStatus.CLUSTERED, ShadowStatus.RESOLVED},
            ShadowStatus.CLUSTERED: {
                ShadowStatus.CLAIMED,
                ShadowStatus.RESOLVED,
            },
            ShadowStatus.CLAIMED: {ShadowStatus.RESOLVED, ShadowStatus.WONTFIX},
            ShadowStatus.WONTFIX: {ShadowStatus.OPEN},
        }
        if status not in allowed.get(issue.status, set()):
            raise ValueError(
                f"invalid shadow transition {issue.status.value} -> {status.value}"
            )
        transition = ShadowTransition(
            timestamp=_utc_timestamp(),
            actor=actor,
            actor_name=actor_name,
            from_status=issue.status,
            to_status=status,
            detail=detail,
        )
        updated = replace(
            issue,
            status=status,
            transitions=(*issue.transitions, transition),
        )
        self._issues[issue_id] = updated
        return updated


@dataclass
class _ShadowReviewRound:
    trigger: ShadowReviewTrigger
    issue_ids: tuple[int, ...]
    rules: tuple[SignedRule, ...]
    cursor: int = 0

    @property
    def complete(self) -> bool:
        return self.cursor >= len(self.issue_ids)


class ShadowPipelineScheduler:
    """Runs immediate shadow events ahead of budgeted, resumable review batches."""

    _REPLAYABLE_STATUSES = frozenset(
        {
            ShadowStatus.OPEN,
            ShadowStatus.CLUSTERED,
            ShadowStatus.CLAIMED,
            ShadowStatus.WONTFIX,
        }
    )

    def __init__(self, library: SeedLibrary, shadow_log: ShadowLog) -> None:
        self.library = library
        self.shadow_log = shadow_log
        self.major_update_threshold = 0
        self.max_items_per_batch = 100
        self.max_seconds_per_batch = 1.0
        self._rounds: dict[int, _ShadowReviewRound] = {}
        self._batch_queue: deque[int] = deque()
        self._event_queue: deque[int] = deque()
        self._execution_history: list[PipelineExecutionRecord] = []
        self.batch_interval_seconds = 0.0
        self._last_batch_started_at: float | None = None

    @property
    def execution_history(self) -> tuple[PipelineExecutionRecord, ...]:
        return tuple(self._execution_history)

    @property
    def progress(self) -> ShadowReviewProgress | None:
        if not self._rounds:
            return None
        latest_version = next(reversed(self._rounds))
        return self._progress(self._rounds[latest_version])

    def configure(
        self,
        *,
        major_update_threshold: int | None = None,
        max_items_per_batch: int | None = None,
        max_seconds_per_batch: float | None = None,
    ) -> None:
        if major_update_threshold is not None:
            if major_update_threshold < 0:
                raise ValueError("major_update_threshold cannot be negative")
            self.major_update_threshold = major_update_threshold
        if max_items_per_batch is not None:
            if max_items_per_batch < 1:
                raise ValueError("max_items_per_batch must be positive")
            self.max_items_per_batch = max_items_per_batch
        if max_seconds_per_batch is not None:
            if max_seconds_per_batch <= 0:
                raise ValueError("max_seconds_per_batch must be positive")
            self.max_seconds_per_batch = max_seconds_per_batch

    def configure_batch_interval(self, interval_seconds: float) -> None:
        if interval_seconds < 0:
            raise ValueError("batch interval cannot be negative")
        self.batch_interval_seconds = interval_seconds

    def on_shadow_event(self, issue: ShadowIssue) -> None:
        self._event_queue.append(issue.issue_id)
        self._run_event_tasks()

    def on_rules_activated(self, previous_rule_count: int, actor: str) -> None:
        activated = len(self.library.current.rules) - previous_rule_count
        if activated <= self.major_update_threshold:
            return
        self.start_review(actor, "major_rule_activation")
        self.run_batch()

    def run_due_batch(
        self, *, now: float | None = None
    ) -> ShadowReviewProgress | None:
        self._run_event_tasks()
        if not self._batch_queue:
            return self.progress
        current_time = time.monotonic() if now is None else now
        if (
            self._last_batch_started_at is not None
            and current_time - self._last_batch_started_at < self.batch_interval_seconds
        ):
            return self.progress
        self._last_batch_started_at = current_time
        progress = self.run_batch()
        self._last_batch_started_at = current_time
        return progress

    def start_review(
        self, triggerer: str, reason: str = "manual"
    ) -> ShadowReviewProgress:
        if not triggerer.strip():
            raise ValueError("extinction review requires a named triggerer")
        version = self.library.current.version
        existing = self._rounds.get(version)
        if existing is not None:
            return self._progress(existing)

        review_id = len(self._rounds) + 1
        trigger = ShadowReviewTrigger(
            review_id=review_id,
            timestamp=_utc_timestamp(),
            triggered_by=triggerer,
            rules_version=version,
            reason=reason,
        )
        issue_ids = tuple(
            issue.issue_id
            for issue in self.shadow_log.issues
            if issue.status in self._REPLAYABLE_STATUSES
        )
        review = _ShadowReviewRound(
            trigger,
            issue_ids,
            self.library.active_generated_rules,
        )
        self._rounds[version] = review
        self._batch_queue.append(version)
        self.shadow_log._record_review_trigger(trigger)
        return self._progress(review)

    def run_batch(
        self,
        *,
        max_items: int | None = None,
        max_seconds: float | None = None,
    ) -> ShadowReviewProgress | None:
        item_budget = (
            self.max_items_per_batch if max_items is None else max_items
        )
        time_budget = (
            self.max_seconds_per_batch if max_seconds is None else max_seconds
        )
        if item_budget < 1:
            raise ValueError("max_items must be positive")
        if time_budget <= 0:
            raise ValueError("max_seconds must be positive")

        self._run_event_tasks()
        review = self._next_review()
        if review is None:
            return self.progress

        started = time.monotonic()
        self._last_batch_started_at = started
        processed = 0
        while not review.complete:
            if self._event_queue:
                self._run_event_tasks()
            if processed >= item_budget or time.monotonic() - started >= time_budget:
                break
            issue_id = review.issue_ids[review.cursor]
            self._process_review_issue(review, issue_id)
            review.cursor += 1
            processed += 1
        if review.complete:
            self._batch_queue = deque(
                version for version in self._batch_queue if version != review.trigger.rules_version
            )
        return self._progress(review)

    def run_until_idle(self) -> ShadowReviewProgress | None:
        while self._batch_queue or self._event_queue:
            self._run_event_tasks()
            before = self.progress
            after = self.run_batch()
            if after is None or after == before:
                break
        return self.progress

    def _next_review(self) -> _ShadowReviewRound | None:
        while self._batch_queue:
            review = self._rounds[self._batch_queue[0]]
            if review.complete:
                self._batch_queue.popleft()
                continue
            return review
        return None

    def _run_event_tasks(self) -> None:
        while self._event_queue:
            issue_id = self._event_queue.popleft()
            issue = self.shadow_log.get_issue(issue_id)
            self._execution_history.append(
                PipelineExecutionRecord(_utc_timestamp(), "event", issue_id)
            )
            if (
                issue.track is ShadowTrack.OPEN
                and issue.status in {ShadowStatus.OPEN, ShadowStatus.CLUSTERED}
            ):
                self.shadow_log.mine_shadow()

    def _process_review_issue(
        self, review: _ShadowReviewRound, issue_id: int
    ) -> None:
        issue = self.shadow_log.get_issue(issue_id)
        self._execution_history.append(
            PipelineExecutionRecord(_utc_timestamp(), "batch", issue_id)
        )
        if issue.track is ShadowTrack.CONTRADICTION:
            outcome = "contradiction_excluded"
            answer = None
            detail = "input contradiction is retained as review evidence, not replayed"
        elif issue.status not in self._REPLAYABLE_STATUSES:
            outcome = "already_terminal"
            answer = None
            detail = f"issue status is {issue.status.value}"
        else:
            match = self._match_review_rule(review, issue.original_text)
            if match is None:
                outcome = "unresolved"
                answer = None
                detail = "no active signed rule covers the original input"
            else:
                signed_rule, answer = match
                self.shadow_log._resolve_from_replay(
                    issue_id,
                    answer,
                    review.trigger.rules_version,
                )
                outcome = "answered"
                detail = (
                    f"matched {signed_rule.rule.rule_id}; "
                    f"rules version {review.trigger.rules_version}"
                )
        self.shadow_log._record_replay(
            ShadowReplayRecord(
                review_id=review.trigger.review_id,
                issue_id=issue_id,
                rules_version=review.trigger.rules_version,
                timestamp=_utc_timestamp(),
                track=issue.track,
                outcome=outcome,
                answer=answer,
                detail=detail,
            )
        )

    @staticmethod
    def _match_review_rule(
        review: _ShadowReviewRound, text: str
    ) -> tuple[SignedRule, str] | None:
        for signed_rule in reversed(review.rules):
            if signed_rule.status not in {RuleStatus.ACTIVE, RuleStatus.CHALLENGED}:
                continue
            answer = signed_rule.rule.evaluate(text)
            if answer is not None:
                return signed_rule, answer
        return None

    @staticmethod
    def _progress(review: _ShadowReviewRound) -> ShadowReviewProgress:
        return ShadowReviewProgress(
            review_id=review.trigger.review_id,
            rules_version=review.trigger.rules_version,
            triggered_by=review.trigger.triggered_by,
            total=len(review.issue_ids),
            processed=review.cursor,
            complete=review.complete,
        )


class ShapeAbstractor:
    """Groups ordinary shadow events by value-free semantic slot signatures."""

    def mine(
        self, shadow_log: ShadowLog, min_frequency: int = 2
    ) -> tuple[ShadowCluster, ...]:
        if min_frequency < 1:
            raise ValueError("abstract mining minimum frequency must be positive")

        grouped: dict[str, list[ShadowEvent]] = {}
        template_signatures: dict[str, list[str]] = {}
        seen_observations: set[tuple[str, str]] = set()
        for surface_cluster in shadow_log.mine_shadow(min_frequency=1):
            for event in surface_cluster.events:
                typed_signature, shape_class, _ = _abstract_shadow_shape(
                    event.original_text
                )
                parsed = InputSemanticParser().parse(event.original_text)
                semantic_signature = _abstract_rule_signature(event.original_text)
                roles_are_ambiguous = (
                    parsed.semantics.role_binding_state
                    == _RoleBindingStatus.AMBIGUOUS.value
                )
                is_registered_template = (
                    shape_class == "typed"
                    and typed_signature in CANDIDATE_TEMPLATES_BY_SIGNATURE
                    and not roles_are_ambiguous
                )
                signature = semantic_signature or (
                    typed_signature if is_registered_template else None
                )
                key = (
                    signature
                    if signature is not None
                    else f"unclassified-event:{event.issue_id}"
                )
                identity = _duplicate_input_identity(event.original_text)
                observation_key = (key, identity)
                if observation_key in seen_observations:
                    continue
                seen_observations.add(observation_key)
                grouped.setdefault(key, []).append(event)
                if is_registered_template:
                    template_signatures.setdefault(key, []).append(typed_signature)

        clusters = []
        for signature, events in sorted(grouped.items()):
            template_variants = template_signatures.get(signature, [])
            template_signature = (
                template_variants[0]
                if len(template_variants) == len(events)
                and len(set(template_variants)) == 1
                else None
            )
            shape_class = (
                "typed"
                if template_signature is not None
                else "abstract"
                if signature.startswith("abstract-shape|")
                else "unclassified"
            )
            clusters.append(
                ShadowCluster(
                    signature=signature,
                    events=tuple(events),
                    shape_class=shape_class,
                    eligible_for_proposal=len(events) >= min_frequency,
                    source_log=shadow_log,
                    template_signature=template_signature,
                )
            )
        return tuple(clusters)


def _enumerate_partial_arithmetic_hypotheses(
    cluster: ShadowCluster,
    parsed_witnesses: tuple[InputInterpretation, ...],
) -> tuple[ArithmeticHypothesis, ...]:
    slots_by_witness = tuple(parsed.slots for parsed in parsed_witnesses)
    if (
        not slots_by_witness
        or any(slots is None or len(slots) < 2 for slots in slots_by_witness)
    ):
        return ()
    concrete_slots = tuple(
        slots for slots in slots_by_witness if slots is not None
    )
    if len({len(slots) for slots in concrete_slots}) != 1:
        return ()

    all_operations = {
        CandidateOperation.ADD,
        CandidateOperation.DIVIDE,
        CandidateOperation.ABSOLUTE_DIFFERENCE,
    }
    operation_options = []
    for event in cluster.events:
        hints = set(_partial_arithmetic_operation_hints(event.original_text))
        operation_options.append(hints or all_operations)
    candidate_operations = set.intersection(*operation_options)
    if not candidate_operations:
        return ()

    signature_features = cluster.signature.split("|slots:", 1)[1].split(
        "|presentation:", 1
    )[0].split(",")
    if len(signature_features) != len(concrete_slots[0]):
        return ()
    slot_ids = tuple(
        f"slot-{_slot_label(index)}:{feature}"
        for index, feature in enumerate(signature_features)
    )
    percentage_requested = "|presentation:percentage" in cluster.signature
    hypotheses = []
    for operation in sorted(candidate_operations, key=lambda item: item.value):
        scale = (
            Decimal("100")
            if operation is CandidateOperation.DIVIDE and percentage_requested
            else Decimal("1")
        )
        binding_policy = (
            OperandBindingPolicy.UNORDERED
            if operation
            in {
                CandidateOperation.ADD,
                CandidateOperation.ABSOLUTE_DIFFERENCE,
            }
            else OperandBindingPolicy.ORDERED
        )
        left_slot = slot_ids[0]
        right_slot = slot_ids[-1] if operation is CandidateOperation.ADD else slot_ids[1]
        if operation is CandidateOperation.ADD:
            operator = " + "
            formula_slots = (
                slot_ids
                if len(slot_ids) > 2
                else (left_slot, right_slot)
            )
            formula = operator.join(formula_slots)
        elif operation is CandidateOperation.DIVIDE:
            formula = f"{left_slot} ÷ {right_slot}"
        else:
            formula = f"|{left_slot} - {right_slot}|"
        base = ArithmeticHypothesis(
            hypothesis_id=(
                f"partial:{operation.value}:"
                f"scale-{format(scale.normalize(), 'f')}"
            ),
            signature=cluster.signature,
            left_slot=left_slot,
            right_slot=right_slot,
            operation=operation,
            scale=scale,
            formula=formula,
            uncertainty=HypothesisUncertainty.UNRESOLVED,
            evidence=(
                "partial parse: numeric slots and structural units are available",
                f"operation hypothesis: {operation.value}",
                "operand roles use provisional slot order; matrix review required",
            ),
            binding_policy=binding_policy,
            operand_slots=(
                slot_ids
                if operation is CandidateOperation.ADD and len(slot_ids) > 2
                else ()
            ),
        )
        replay_examples = tuple(
            HypothesisReplay(
                input=event.original_text,
                predicted_output=_evaluate_arithmetic_hypothesis(
                    base,
                    event.original_text,
                ),
            )
            for event in cluster.events
        )
        if all(replay.predicted_output is not None for replay in replay_examples):
            hypotheses.append(replace(base, replay_examples=replay_examples))
    return tuple(hypotheses)


def _enumerate_arithmetic_hypotheses(
    cluster: ShadowCluster,
) -> tuple[ArithmeticHypothesis, ...]:
    if len(cluster.events) < 2 or "|slots:" not in cluster.signature:
        return ()

    parser = InputSemanticParser()
    parsed_witnesses = tuple(
        parser.parse(event.original_text) for event in cluster.events
    )
    if any(
        parsed.slots is None
        or _abstract_rule_signature(parsed.normalized_text) != cluster.signature
        for parsed in parsed_witnesses
    ):
        return ()
    if all(
        not parsed.semantics.assertions
        and not parsed.semantics.premise_assertions
        and parsed.semantics.role_binding_state
        == _RoleBindingStatus.UNRESOLVED.value
        for parsed in parsed_witnesses
    ):
        return _enumerate_partial_arithmetic_hypotheses(
            cluster,
            parsed_witnesses,
        )

    def semantic_assertions(parsed: InputInterpretation) -> tuple[SemanticAssertion, ...]:
        return tuple(
            dict.fromkeys(
                parsed.semantics.assertions + parsed.semantics.premise_assertions
            )
        )

    def assertion_operation(
        parsed: InputInterpretation,
    ) -> tuple[CandidateOperation, SemanticAssertion] | None:
        assertions = semantic_assertions(parsed)
        candidates: list[tuple[CandidateOperation, SemanticAssertion]] = []
        for assertion in assertions:
            if isinstance(assertion, QuantitySumAssertion):
                candidates.append((CandidateOperation.ADD, assertion))
            elif isinstance(assertion, (PartWholeAssertion, QuantityRatioAssertion)):
                candidates.append((CandidateOperation.DIVIDE, assertion))
            elif isinstance(assertion, QuantityDifferenceAssertion):
                candidates.append((CandidateOperation.ABSOLUTE_DIFFERENCE, assertion))
            elif (
                isinstance(assertion, QuantityComparisonAssertion)
                and parsed.semantics.difference_requested
            ):
                candidates.append((CandidateOperation.ABSOLUTE_DIFFERENCE, assertion))
        operations = {candidate[0] for candidate in candidates}
        if len(operations) != 1 or not candidates:
            return None
        return candidates[0]

    witness_operations = tuple(
        assertion_operation(parsed) for parsed in parsed_witnesses
    )
    if any(result is None for result in witness_operations):
        return ()
    operations = {result[0] for result in witness_operations if result is not None}
    if len(operations) != 1:
        return ()
    operation = next(iter(operations))
    assertion = witness_operations[0][1]

    if any(
        _structural_unit_pattern(
            _semantic_role_slots(semantic_assertions(parsed), parsed.slots) or (),
            parsed.unit_conversions,
        )
        == "dimension-mismatch"
        for parsed in parsed_witnesses
    ):
        return ()

    percentage_requested = "|presentation:percentage" in cluster.signature
    scale = (
        Decimal("100")
        if operation is CandidateOperation.DIVIDE and percentage_requested
        else Decimal("1")
    )
    ordered_slots = _semantic_role_slots(
        semantic_assertions(parsed_witnesses[0]),
        parsed_witnesses[0].slots,
    )
    if ordered_slots is None or len(ordered_slots) < 2:
        return ()
    role_ids = tuple(slot.slot_id for slot in ordered_slots)

    signature_features = cluster.signature.split("|slots:", 1)[1].split(",")
    if len(signature_features) != len(ordered_slots):
        return ()
    slot_ids = tuple(
        f"slot-{_slot_label(index)}:{feature}"
        for index, feature in enumerate(signature_features)
    )
    if operation is CandidateOperation.ABSOLUTE_DIFFERENCE:
        binding_policy = OperandBindingPolicy.UNORDERED
    elif operation is CandidateOperation.ADD and len(slot_ids) > 2:
        binding_policy = OperandBindingPolicy.UNORDERED
    else:
        binding_policy = OperandBindingPolicy.ORDERED
    left_slot = slot_ids[0]
    right_slot = slot_ids[-1]
    operator = {
        CandidateOperation.ADD: "+",
        CandidateOperation.DIVIDE: "÷",
        CandidateOperation.ABSOLUTE_DIFFERENCE: "−",
    }[operation]
    operand_text = (
        f" {operator} ".join(slot_ids)
        if operation is CandidateOperation.ADD and len(slot_ids) > 2
        else f"{left_slot} {operator} {right_slot}"
    )
    formula = (
        f"|{left_slot} - {right_slot}|"
        if operation is CandidateOperation.ABSOLUTE_DIFFERENCE
        else f"{operand_text} × {scale}"
        if scale != Decimal("1")
        else operand_text
    )
    evidence = (
        f"explicit assertion: {type(assertion).__name__}",
        f"semantic roles: {', '.join(role_ids)}",
        f"operation: {operation.value}",
        f"scale: {scale}; percentage presentation "
        + ("explicit" if percentage_requested else "not requested"),
        "unit compatibility: "
        + _structural_unit_pattern(
            parsed_witnesses[0].slots,
            parsed_witnesses[0].unit_conversions,
        ),
        f"binding policy: {binding_policy.value}",
    )
    base = ArithmeticHypothesis(
        hypothesis_id=(
            f"semantic:{operation.value}:scale-{format(scale.normalize(), 'f')}"
        ),
        signature=cluster.signature,
        left_slot=left_slot,
        right_slot=right_slot,
        operation=operation,
        scale=scale,
        formula=formula,
        uncertainty=HypothesisUncertainty.UNRESOLVED,
        evidence=evidence,
        binding_policy=binding_policy,
        operand_slots=(
            slot_ids
            if operation is CandidateOperation.ADD and len(slot_ids) > 2
            else ()
        ),
    )
    return (
        replace(
            base,
            replay_examples=tuple(
                HypothesisReplay(
                    input=event.original_text,
                    predicted_output=_evaluate_arithmetic_hypothesis(
                        base,
                        event.original_text,
                    ),
                )
                for event in cluster.events
            ),
        ),
    )


class CandidateGenerator:
    """Proposes typed templates or explicitly reviewed abstract arithmetic spaces."""

    SUPPORTED_SIGNATURE = CANDIDATE_TEMPLATES_BY_SHAPE[
        CandidateInputShape.VELOCITY_TIME_TO_DISTANCE
    ].signature
    FORMULA = CANDIDATE_TEMPLATES_BY_SHAPE[
        CandidateInputShape.VELOCITY_TIME_TO_DISTANCE
    ].formula
    CONSERVATIVE_SHAPES = frozenset(
        {
            CandidateInputShape.VELOCITY_TIME_TO_DISTANCE,
            CandidateInputShape.MASS_ACCELERATION_TO_FORCE,
            CandidateInputShape.DISTANCE_TIME_TO_SPEED,
            CandidateInputShape.FORCE_MASS_TO_ACCELERATION,
        }
    )

    def __init__(
        self, strategy: CandidateStrategy = CandidateStrategy.AGGRESSIVE
    ) -> None:
        self.strategy = strategy

    def generate(
        self, cluster: ShadowCluster, library: SeedLibrary, min_frequency: int = 2
    ) -> CandidateGenerationResult:
        if min_frequency < 2:
            raise ValueError("candidate generation requires min_frequency >= 2")
        if cluster.frequency < min_frequency or not cluster.eligible_for_proposal:
            return CandidateGenerationResult(
                None,
                f"频次不足：需要至少 {min_frequency} 条同形影子事件。",
            )
        if cluster.shape_class == "abstract":
            if self.strategy is CandidateStrategy.CONSERVATIVE:
                return CandidateGenerationResult(
                    None,
                    "保守策略不覆盖该抽象形状，拒绝生成提案。",
                )
            hypotheses = _enumerate_arithmetic_hypotheses(cluster)
            if not hypotheses:
                return CandidateGenerationResult(
                    None,
                    "Partial slot/unit structure did not produce any complete "
                    "replayable arithmetic hypotheses for matrix review.",
                )
            proposal = library.enqueue_generated_hypothesis_space(
                signature=cluster.signature,
                hypotheses=hypotheses,
                shadow_witnesses=cluster.events,
                shadow_log=cluster.source_log,
            )
            if proposal.candidate_address != cluster.candidate_address:
                raise RuntimeError(
                    "generated proposal lost its shadow candidate attachment"
                )
            return CandidateGenerationResult(proposal, None)
        if cluster.shape_class != "typed":
            return CandidateGenerationResult(None, "形状无计算结构，拒绝生成提案。")
        else:
            template = CANDIDATE_TEMPLATES_BY_SIGNATURE.get(
                cluster.template_signature or cluster.signature
            )
            if template is None:
                return CandidateGenerationResult(
                    None,
                    "形状未登记在模板库，拒绝生成提案。",
                )
            if (
                self.strategy is CandidateStrategy.CONSERVATIVE
                and template.input_shape not in self.CONSERVATIVE_SHAPES
            ):
                return CandidateGenerationResult(
                    None,
                    "保守策略不覆盖该已登记模板，拒绝生成提案。",
                )

            rule = CandidateRuleSpec(
                template.rule_id,
                template.formula,
                template.input_shape,
                template.operation,
            )
        replay_cases: list[ReplayCase] = []
        for event in cluster.events:
            expected = rule.evaluate(event.original_text)
            if expected is None:
                return CandidateGenerationResult(
                    None,
                    "簇内存在不能由该规则完整消费的影子原文，拒绝生成提案。",
                )
            replay_cases.append(
                ReplayCase(
                    input=event.original_text,
                    expected=expected,
                    source=ReplaySource.SHADOW_NEGATIVE_WITNESS,
                )
            )

        proposal = library.enqueue_generated(
            signature=cluster.signature,
            rule=rule,
            replay_cases=replay_cases,
            shadow_witnesses=cluster.events,
            shadow_log=cluster.source_log,
        )
        return CandidateGenerationResult(proposal, None)


_SITE_ALIASES = {
    "一号棚": "一号棚",
    "一棚": "一号棚",
    "1号棚": "一号棚",
    "二号棚": "二号棚",
    "二棚": "二号棚",
    "2号棚": "二号棚",
    "三号棚": "三号棚",
    "三棚": "三号棚",
    "3号棚": "三号棚",
    "四号棚": "四号棚",
    "四棚": "四号棚",
    "4号棚": "四号棚",
}
_SITE_PATTERN = re.compile("|".join(map(re.escape, sorted(_SITE_ALIASES, key=len, reverse=True))))
_MASS_PATTERN = re.compile(r"质量\s*[=:：]?\s*([+-]?\d+(?:\.\d+)?)\s*kg")
_ACCEL_PATTERN = re.compile(r"加速度\s*[=:：]?\s*([+-]?\d+(?:\.\d+)?)\s*m/s(?:\^?2|²)")
_VELOCITY_PATTERN = re.compile(r"速度\s*[=:：]?\s*[+-]?\d+(?:\.\d+)?\s*m/s(?!\^?2|²)")
_ACKS = {"嗯", "嗯嗯", "好", "好的", "是", "收到", "ok", "okay"}
_SAFE_PREFIXES = ("换题", "另起一道", "新话题", "帮我想一下", "我重新说一下")
_NEGATION_WORDS = ("忘掉", "不要", "取消", "不是", "不", "没")
_REBUTTAL_MARKERS = ("你答错了", "答错了", "你错了")
_QUANTITY_UPDATE_CUES = (
    "更新",
    "更正",
    "修正",
    "修订",
    "调整为",
    "改为",
    "改成",
    "覆盖",
    "重新测量",
    "再次测量",
    "复测",
    "重测",
    "新数据",
    "新记录",
    "新测量",
)


def _process_semantic_arithmetic(
    text: str,
    semantics: InputSemantics,
    slots: tuple[AbstractNumericSlot, ...] | None,
    unit_conversions: tuple[UnitConversionDeclaration, ...],
    trace: list[str],
) -> Response | None:
    if slots is None:
        return None
    slots_by_id = {slot.slot_id: slot for slot in slots}
    if any(
        isinstance(assertion, PartWholeAssertion)
        for assertion in semantics.assertions + semantics.premise_assertions
    ):
        premise_reports = PremiseTruthReporter().inspect(
            semantics,
            slots,
            unit_conversions,
        )
        part_whole_violations = tuple(
            report
            for report in premise_reports
            if report.violation_type
            in {"part_exceeds_whole", "part_sum_exceeds_whole"}
        )
        if part_whole_violations:
            trace.extend(
                (
                    "part_whole_relationship_conflict_gate",
                    "semantic_arithmetic_part_whole_guard",
                )
            )
            return Response(
                Outcome.PREMISE_CONTRADICTION,
                "The part-whole premise conflicts with the supplied quantities; ratio declined.",
                evidence=tuple(
                    report.describe() for report in part_whole_violations
                ),
                premise_reports=part_whole_violations,
            )
    part_whole = next(
        (
            assertion
            for assertion in semantics.assertions
            if isinstance(assertion, PartWholeAssertion)
        ),
        None,
    )
    ratio = next(
        (
            assertion
            for assertion in semantics.assertions
            if isinstance(assertion, QuantityRatioAssertion)
        ),
        None,
    )
    if part_whole is not None or ratio is not None:
        numerator_slot_id, denominator_slot_id = (
            (part_whole.part_slot, part_whole.whole_slot)
            if part_whole is not None
            else (ratio.numerator_slot, ratio.denominator_slot)
        )
        numerator = slots_by_id.get(numerator_slot_id)
        denominator = slots_by_id.get(denominator_slot_id)
        if numerator is None or denominator is None:
            return None
        numerator_dimension = _unit_dimension(numerator.unit)
        denominator_dimension = _unit_dimension(denominator.unit)
        if (
            numerator_dimension is None
            or denominator_dimension is None
        ) and numerator.unit != denominator.unit:
            trace.extend(("unit_compatibility_check", "unit_incompatibility"))
            return Response(
                Outcome.NO_EVIDENCE,
                "The requested ratio uses units that cannot be compared.",
                evidence=(
                    f"incompatible or unknown units: "
                    f"{numerator.unit or '(unitless)'} and "
                    f"{denominator.unit or '(unitless)'}",
                ),
            )
        normalized_denominator = _normalize_arithmetic_slot(
            denominator,
            numerator.unit,
            unit_conversions,
        )
        if normalized_denominator is None:
            trace.extend(("unit_compatibility_check", "unit_incompatibility"))
            return Response(
                Outcome.NO_EVIDENCE,
                "The requested ratio cannot be normalized.",
                evidence=(
                    f"cannot convert {denominator.unit} to {numerator.unit}",
                ),
            )
        denominator_value, _, normalization_evidence = normalized_denominator
        if denominator_value == 0:
            trace.append("semantic_ratio_zero_denominator")
            return Response(
                Outcome.NO_EVIDENCE,
                "A ratio with a zero denominator is undefined.",
                evidence=(f"denominator slot: {denominator_slot_id}",),
            )
        ratio_value = numerator.value / denominator_value
        percentage_requested = any(
            cue in text
            for cue in (
                "百分之",
                "百分比",
                "百分率",
                "百分数",
                "百分含量",
                "百分占比",
                "%",
                "％",
            )
        )
        if percentage_requested:
            ratio_value *= Decimal("100")
            output_unit = "%"
        else:
            output_unit = "倍" if ratio is not None else "无量纲"
        ratio_value = ratio_value.quantize(
            Decimal("0.001"),
            rounding=ROUND_HALF_UP,
        )
        trace.append(
            "semantic_part_whole_ratio_answer"
            if part_whole is not None
            else "semantic_ratio_answer"
        )
        return Response(
            Outcome.ANSWERED,
            f"比例={format(ratio_value, 'f')} {output_unit}",
            evidence=(
                f"ratio roles: numerator={numerator_slot_id}; "
                f"denominator={denominator_slot_id}",
                f"ratio values: {numerator.value} {numerator.unit} / "
                f"{denominator_value} {numerator.unit}",
                normalization_evidence,
            ),
        )

    summed = next(
        (
            assertion
            for assertion in semantics.assertions
            if isinstance(assertion, QuantitySumAssertion)
        ),
        None,
    )
    if summed is None:
        return None
    operands = tuple(
        slots_by_id[slot_id]
        for slot_id in summed.addend_slots
        if slot_id in slots_by_id
    )
    if len(operands) != len(summed.addend_slots) or not operands:
        return Response(
            Outcome.NO_EVIDENCE,
            "The requested sum is missing a selected quantity.",
        )
    if any(_unit_dimension(operand.unit) is None for operand in operands):
        return None

    target_unit = operands[0].unit
    total = Decimal("0")
    answer_evidence = []
    for operand in operands:
        normalized = _normalize_arithmetic_slot(
            operand,
            target_unit,
            unit_conversions,
        )
        if normalized is None:
            trace.extend(("unit_compatibility_check", "unit_incompatibility"))
            return Response(
                Outcome.NO_EVIDENCE,
                "The requested sum cannot be normalized.",
                evidence=(
                    f"cannot convert {operand.unit} to {target_unit}",
                ),
            )
        value, _, evidence = normalized
        total += value
        answer_evidence.append(evidence)
    trace.append("semantic_sum_answer")
    return Response(
        Outcome.ANSWERED,
        f"合计={format(total.normalize(), 'f')} {target_unit}".rstrip(),
        evidence=tuple(answer_evidence),
    )


def _has_unresolved_numeric_binding(
    text: str,
    slots: tuple[AbstractNumericSlot, ...] | None,
    semantics: InputSemantics,
) -> bool:
    if slots is None or len(slots) < 2:
        return False
    if semantics.role_binding_state == _RoleBindingStatus.AMBIGUOUS.value:
        return True
    binding = _resolve_semantic_role_binding(
        tuple(dict.fromkeys(semantics.assertions + semantics.premise_assertions)),
        slots,
    )
    if binding.status is _RoleBindingStatus.AMBIGUOUS:
        return True
    if binding.status is _RoleBindingStatus.BOUND:
        return False
    ratio_requested = _is_ratio_question(text)
    part_whole_requested = any(
        cue in text
        for cue in ("其中", "内含", "包含", "包括", "部分", "总量", "总数")
    )
    change_requested = any(
        cue in text
        for cue in (*_INCREASE_CUES, *_DECREASE_CUES, "变化", "净变化", "累计")
    ) and any(cue in text for cue in ("从", "由", "起初", "初始", "开始"))
    difference_requested = (
        "比" in text or any(cue in text for cue in ("相差", "差值", "差额"))
    ) and any(cue in text for cue in ("多少", "几"))
    return (
        ratio_requested
        or part_whole_requested
        or change_requested
        or difference_requested
    )


_TYPED_GENERATED_ROLE_BINDINGS = {
    CandidateInputShape.VELOCITY_TIME_TO_DISTANCE: (
        CandidateOperation.MULTIPLY,
        ("dimension:L/T", "dimension:T"),
    ),
    CandidateInputShape.DISTANCE_TIME_TO_SPEED: (
        CandidateOperation.DIVIDE,
        ("dimension:L", "dimension:T"),
    ),
    CandidateInputShape.MASS_ACCELERATION_TO_FORCE: (
        CandidateOperation.MULTIPLY,
        ("dimension:M", "dimension:L/T^2"),
    ),
    CandidateInputShape.FORCE_DISTANCE_TO_WORK: (
        CandidateOperation.MULTIPLY,
        ("dimension:M*L/T^2", "dimension:L"),
    ),
    CandidateInputShape.VOLTAGE_CURRENT_TO_POWER: (
        CandidateOperation.MULTIPLY,
        ("dimension:voltage", "dimension:current"),
    ),
    CandidateInputShape.FORCE_MASS_TO_ACCELERATION: (
        CandidateOperation.DIVIDE,
        ("dimension:M*L/T^2", "dimension:M"),
    ),
    CandidateInputShape.WORK_TIME_TO_POWER: (
        CandidateOperation.DIVIDE,
        ("dimension:energy", "dimension:T"),
    ),
    CandidateInputShape.VOLTAGE_RESISTANCE_TO_CURRENT: (
        CandidateOperation.DIVIDE,
        ("dimension:voltage", "dimension:resistance"),
    ),
}


def _has_typed_generated_role_binding(
    signed_rule: SignedRule,
    slots: tuple[AbstractNumericSlot, ...] | None,
) -> bool:
    rule = signed_rule.rule
    expected = _TYPED_GENERATED_ROLE_BINDINGS.get(rule.input_shape)
    if rule.hypothesis is not None or expected is None or slots is None:
        return False
    expected_operation, expected_features = expected
    return (
        rule.operation is expected_operation
        and len(slots) == len(expected_features)
        and tuple(slot.feature for slot in slots) == expected_features
    )


class ConversationSession:
    """A bounded-context parser and deterministic response router."""

    def __init__(
        self,
        shared: SharedMemory | None = None,
        reference_window: int = 3,
        max_reference_age: int = 8,
        premise_truth_reporter: PremiseTruthReporter | None = None,
        phase: str = "session",
        pending_clarification_window: int = 10,
    ) -> None:
        if reference_window < 1:
            raise ValueError("reference_window must be positive")
        if not phase.strip():
            raise ValueError("phase must be a non-empty audit label")
        if not 4 <= pending_clarification_window <= 20:
            raise ValueError(
                "pending_clarification_window must be between 4 and 20 turns"
            )
        self.shared = shared or SharedMemory()
        self.premise_truth_reporter = (
            premise_truth_reporter or PremiseTruthReporter()
        )
        self.input_semantic_parser = InputSemanticParser()
        self.reference_window = reference_window
        self.max_reference_age = max_reference_age
        self.pending_clarification_window = pending_clarification_window
        self.phase = phase
        self._active_input_text = ""
        self.turn = 0
        self.active_topic: str | None = None
        self.pending: dict[str, Pending] = {}
        self.pending_quantity_clarification: (
            PendingQuantityClarification | None
        ) = None
        self.closed_quantity_clarifications: list[
            PendingQuantityClarificationClosure
        ] = []
        self.references: deque[Reference] = deque(maxlen=64)
        self.quantitative_facts: list[QuantitativeFact] = []
        self._facts_by_alias: dict[str, list[QuantitativeFact]] = {}
        self._latest_fact_by_measure: dict[
            tuple[str, str, str | None], QuantitativeFact
        ] = {}
        self._quantity_topic: QuantityTopicContext | None = None
        self._quantitative_fact_positions: dict[int, int] = {}
        self._quantitative_alias_trie: dict[str, object] = {}
        self.session_aliases: dict[str, str] = {}
        self.last_trace: tuple[str, ...] = ()
        self.last_quantity_memory_diagnostics: list[dict[str, object]] = []
        self.last_semantic_diagnostics: list[str] = []
        self.last_generated_answer: tuple[str, str] | None = None
        self.last_semantic_route: SemanticRoute | None = None
        self.last_semantic_handler: str | None = None

    def process(
        self,
        text: str,
        reporter: str = "user",
        semantics: InputSemantics | None = None,
    ) -> Response:
        self.turn += 1
        self.last_quantity_memory_diagnostics = []
        self.last_semantic_diagnostics = []
        trace = [
            "data_input",
            "data_buffer",
            "fast_match",
            "manager_dispatch",
            f"session_turn:{self.turn}",
        ]
        raw = text.strip()
        self._active_input_text = raw
        self.last_semantic_route = None
        self.last_semantic_handler = None
        pending_clarification = self.pending_quantity_clarification
        if (
            pending_clarification is not None
            and self.turn - pending_clarification.created_turn
            > self.pending_clarification_window
        ):
            self._close_pending_quantity_clarification(
                "expired_by_timeout",
                trace,
            )
        if not raw:
            return self._finish(Response(Outcome.NO_EVIDENCE, "Empty input."), trace)

        if any(marker in raw for marker in _REBUTTAL_MARKERS):
            last_answer = self.last_generated_answer
            self.last_generated_answer = None
            if last_answer is None:
                self.shared.shadow.record(
                    text,
                    "explicit rebuttal without a preceding generated answer",
                )
                return self._finish(
                    Response(
                        Outcome.NOT_APPLICABLE,
                        "Rebuttal text was retained in the ordinary shadow track.",
                    ),
                    trace,
                )
            rule_id, related_input = last_answer
            issue = self.shared.seed_library.falsify(
                rule_id,
                evidence_text=text,
                reporter=reporter,
                related_input=related_input,
            )
            trace.extend(("falsification", "shadow_regression"))
            if issue.evidence_level is EvidenceLevel.BARE_CHALLENGE:
                frequency = self.shared.seed_library.challenge_frequency(rule_id)
                pending = any(
                    proposal.rule_id == rule_id
                    for proposal in self.shared.seed_library.pending_downgrade_proposals
                )
                message = (
                    "反驳已记入 regression；该规则有未决争议，仍继续服役。"
                )
                if frequency >= 2 and pending:
                    message += "争议达到门槛，降级提案等待具名审批。"
            else:
                message = (
                    "反驳证据已验证；规则已降级为 disabled_but_visible，"
                    "回归修复 replay 已排队。"
                )
            return self._finish(
                Response(
                    Outcome.NO_EVIDENCE,
                    message,
                    evidence=(
                        f"regression issue: {issue.issue_id}",
                        f"rule: {rule_id}",
                        f"evidence level: {issue.evidence_level.value}",
                        f"reporter signature: {reporter}",
                    ),
                ),
                trace,
            )

        self.last_generated_answer = None

        if raw.lower() in _ACKS:
            return self._finish(
                Response(
                    Outcome.NOT_APPLICABLE,
                    "Acknowledgement is not a slot value; pending work is unchanged.",
                ),
                trace,
            )

        if _is_cancellation_utterance(raw):
            if self.pending_quantity_clarification is not None:
                self._close_pending_quantity_clarification(
                    "cancelled",
                    trace,
                )
                return self._finish(
                    Response(
                        Outcome.ANSWERED,
                        "Cancelled the pending quantity clarification.",
                    ),
                    trace,
                )
            pending = self.pending.get(self.active_topic or "")
            if pending is None:
                return self._finish(
                    Response(Outcome.NO_EVIDENCE, "No active pending item to cancel."),
                    trace,
                )
            del self.pending[pending.topic]
            return self._finish(
                Response(Outcome.ANSWERED, f"Cancelled pending item: {pending.question}."),
                trace,
            )

        expired_choice = self._resolve_expired_quantity_choice(raw, trace)
        if expired_choice is not None:
            return self._finish(expired_choice, trace)

        if self._unsafe_prefix(raw):
            trace.extend(("syntax_analysis", "simple_match", "detailed_match"))
            return self._finish(
                Response(
                    Outcome.NO_EVIDENCE,
                    "Input was not parsed because its prefix may carry negation or state-changing meaning.",
                ),
                trace,
            )

        normalized = self._strip_safe_prefix(raw)
        trace.extend(("syntax_analysis", "simple_match", "detailed_match"))

        relation_input = _effective_revision_text(normalized)
        interpretation = (
            self.input_semantic_parser.parse(relation_input)
            if semantics is None
            else None
        )
        effective_semantics = (
            semantics
            if semantics is not None
            else interpretation.semantics
            if interpretation is not None
            else InputSemantics()
        )
        unit_conversions = (
            interpretation.unit_conversions
            if interpretation is not None
            else ()
        )
        semantic_slots = (
            interpretation.slots
            if interpretation is not None
            else _extract_abstract_slots(relation_input)
        )
        if not semantic_slots and not _is_quantitative_reference_request(
            normalized,
            tuple(
                fact.measure_label
                for fact in self.quantitative_facts
                if fact.measure_label
            ),
        ):
            clarification_response = self._resolve_pending_quantity_choice(
                normalized,
                trace,
            )
            if clarification_response is not None:
                return self._finish(clarification_response, trace)
        semantic_route = SEMANTIC_DISPATCH_TREE.route(effective_semantics)
        self.last_semantic_route = semantic_route
        for declaration in unit_conversions:
            trace.append(
                "unit_conversion_declaration:"
                f"source=text; status={declaration.status}; "
                f"{declaration.evidence}"
            )
        if interpretation is not None:
            if effective_semantics.assertions:
                trace.append("semantic_assertion_extracted")
                interpreted_slots = {
                    slot.slot_id: slot for slot in interpretation.slots
                }
                if effective_semantics.selected_slot_ids:
                    trace.append(
                        "slot_selection_rule:nearest_entity_and_shared_feature"
                    )
                for slot_id in effective_semantics.selected_slot_ids:
                    slot = interpreted_slots[slot_id]
                    trace.append(
                        f"slot_selected:{slot_id}={slot.value} {slot.unit}"
                    )
                for slot_id in effective_semantics.excluded_slot_ids:
                    slot = interpreted_slots[slot_id]
                    trace.append(
                        f"slot_excluded:{slot_id}={slot.value} {slot.unit}"
                    )
            elif interpretation.slots:
                trace.extend(
                    (
                        "semantic_fallback:unresolved-quantity-structure",
                        "unresolved_numeric_slots:"
                        + ",".join(slot.slot_id for slot in interpretation.slots),
                    )
                )
        for evidence in effective_semantics.resolution_evidence:
            trace.append(f"semantic_resolution:{evidence}")
        if (
            "change_sequence_unresolved"
            in effective_semantics.resolution_evidence
        ):
            trace.append("change_sequence_incomplete")
            return self._finish(
                Response(
                    Outcome.NEED_INPUT,
                    "The change sequence does not bind every directional delta; provide an ordered baseline and signed changes.",
                    missing=("ordered baseline and directional changes",),
                    evidence=(
                        "change semantics: an unresolved sequence was not summed positionally",
                    ),
                ),
                trace,
            )

        assertions = list(effective_semantics.premise_assertions)
        assertions.extend(
            assertion
            for assertion in effective_semantics.assertions
            if assertion not in assertions
        )
        if (
            assertions
        ):
            trace.append("premise_truth_check")
            if semantic_slots is None:
                raise ValueError(
                    "semantic assertions require fully extracted numeric slots"
                )
            normalization_audits, unit_issues = _unit_normalization_audits(
                effective_semantics,
                semantic_slots,
                unit_conversions,
            )
            trace.append("unit_compatibility_check")
            for audit in normalization_audits:
                trace.append(
                    "unit_normalization:"
                    f"{audit.slot_id}; {audit.source_value} "
                    f"{audit.source_unit} -> {audit.normalized_value} "
                    f"{audit.target_unit}; factor={audit.factor}; "
                    f"source={audit.source}; {audit.evidence}"
                )
            premise_reports = self.premise_truth_reporter.inspect(
                effective_semantics,
                semantic_slots,
                unit_conversions,
            )
            net_change_assertion = next(
                (
                    assertion
                    for assertion in effective_semantics.assertions
                    if isinstance(assertion, ChangeDirectionAssertion)
                    and assertion.is_delta_sequence
                    and assertion.measure is ChangeMeasure.NET
                    and assertion.requested_direction is not None
                ),
                None,
            )
            if net_change_assertion is not None:
                slots_by_id = {
                    slot.slot_id: slot for slot in semantic_slots
                }
                path = net_change_assertion.waypoint_slots
                baseline = slots_by_id[path[0]]
                signed_net = Decimal("0")
                net_resolved = True
                for slot_id, direction in zip(
                    path[1:],
                    net_change_assertion.leg_directions,
                    strict=True,
                ):
                    normalized = _normalize_arithmetic_slot(
                        slots_by_id[slot_id],
                        baseline.unit,
                        unit_conversions,
                    )
                    if normalized is None:
                        net_resolved = False
                        break
                    amount = normalized[0]
                    signed_net += (
                        amount
                        if direction is ChangeDirection.INCREASE
                        else -amount
                    )
                if net_resolved:
                    conflict = any(
                        report.violation_type == "change_query_direction"
                        for report in premise_reports
                    )
                    self.last_semantic_diagnostics.append(
                        "change_premise_evaluation:"
                        f"requested={net_change_assertion.requested_direction.value};"
                        f"signed_net={format(signed_net.normalize(), 'f')} "
                        f"{baseline.unit};"
                        f"outcome={'conflict' if conflict else 'pass'}"
                    )
            if premise_reports:
                details = tuple(report.describe() for report in premise_reports)
                issue = self.shared.shadow.record_contradiction(
                    text,
                    "; ".join(details),
                )
                trace.extend(
                    ("premise_truth_report", "contradiction_detection", "shadow_contradiction")
                )
                if any(
                    report.violation_type
                    in {"part_exceeds_whole", "part_sum_exceeds_whole"}
                    for report in premise_reports
                ):
                    trace.append("part_whole_relationship_conflict_gate")
                if any(
                    report.violation_type == "part_sum_exceeds_whole"
                    for report in premise_reports
                ):
                    trace.append("multi_sum_part_whole_conflict_gate")
                return self._finish(
                    Response(
                        Outcome.PREMISE_CONTRADICTION,
                        "Input assertion conflicts with supplied quantities; calculation declined.",
                        evidence=(
                            f"premise contradiction issue: {issue.issue_id}",
                            *details,
                        ),
                        premise_reports=premise_reports,
                    ),
                    trace,
                )
            if (
                unit_issues
                and any(
                    isinstance(assertion, PartWholeAssertion)
                    for assertion in assertions
                )
                and {slot.feature for slot in semantic_slots}
                == {"dimension:L", "dimension:T"}
                and re.search(
                    r"速度|速率|speed|velocity",
                    normalized,
                    re.IGNORECASE,
                )
            ):
                kinematics_trace: list[str] = []
                kinematics_response = self._process_seed_relation(
                    relation_input,
                    kinematics_trace,
                    (),
                )
                if (
                    kinematics_response is not None
                    and kinematics_response.outcome is Outcome.ANSWERED
                ):
                    trace.extend(kinematics_trace)
                    return self._finish(kinematics_response, trace)
            if unit_issues:
                trace.append("unit_incompatibility")
                return self._finish(
                    Response(
                        Outcome.NO_EVIDENCE,
                        "The requested operation is not supported for these units.",
                        evidence=unit_issues,
                    ),
                    trace,
                )
        arithmetic_request = any(
            isinstance(
                assertion,
                (
                    PartWholeAssertion,
                    QuantityRatioAssertion,
                    QuantitySumAssertion,
                ),
            )
            or (
                isinstance(assertion, ChangeDirectionAssertion)
                and (
                    assertion.magnitude_requested
                    or assertion.final_value_requested
                )
            )
            or (
                isinstance(assertion, QuantityComparisonAssertion)
                and effective_semantics.difference_requested
            )
            or isinstance(assertion, QuantityDifferenceAssertion)
            for assertion in effective_semantics.assertions
        )
        unresolved_numeric_binding = _has_unresolved_numeric_binding(
            relation_input,
            semantic_slots,
            effective_semantics,
        )
        operation_prompt = _is_quantity_operation_prompt(relation_input)
        declared_prefix = (
            _declared_fact_prefix_before_question(relation_input)
            if operation_prompt
            else None
        )
        declaration_slot_ids = effective_semantics.declaration_slot_ids
        if not declaration_slot_ids:
            declaration_slot_ids = _declarative_observation_slot_ids(
                relation_input,
                semantic_slots or (),
                effective_semantics.assertions,
                effective_semantics.difference_requested,
            )
        if (
            not _contradictory_quantity_details(relation_input)
            and (
                not self._contains_unsupported_negation(normalized)
                or _is_structured_quantity_correction(normalized)
            )
        ):
            if declared_prefix is not None:
                declaration = self.input_semantic_parser.parse(declared_prefix)
                self._remember_quantitative_facts(
                    declared_prefix,
                    declaration.slots,
                    declaration.semantics,
                    declaration.unit_conversions,
                    trace,
                )
                trace.append("quantity_fact_write_scope:explicit_declaration_clause")
            elif declaration_slot_ids:
                declaration_slots = tuple(
                    slot
                    for slot in semantic_slots or ()
                    if slot.slot_id in declaration_slot_ids
                )
                self._remember_quantitative_facts(
                    relation_input,
                    declaration_slots,
                    InputSemantics(),
                    unit_conversions,
                    trace,
                )
                trace.append(
                    "quantity_fact_write_scope:declarative_clause_slots="
                    + ",".join(declaration_slot_ids)
                )
            elif (
                not arithmetic_request
                and not unresolved_numeric_binding
                and not operation_prompt
            ):
                non_declarative_slot_ids = _non_declarative_quantity_slot_ids(
                    relation_input,
                    semantic_slots or (),
                )
                self._remember_quantitative_facts(
                    relation_input,
                    semantic_slots,
                    effective_semantics,
                    unit_conversions,
                    trace,
                    excluded_slot_ids=non_declarative_slot_ids,
                )
            elif semantic_slots and operation_prompt and not arithmetic_request:
                self._remember_quantitative_facts(
                    relation_input,
                    semantic_slots,
                    effective_semantics,
                    unit_conversions,
                    trace,
                    write_allowed=False,
                )
        contradictions = _contradictory_quantity_details(relation_input)
        if contradictions:
            issue = self.shared.shadow.record_contradiction(
                text,
                "; ".join(contradictions),
            )
            trace.extend(("contradiction_detection", "shadow_contradiction"))
            return self._finish(
                Response(
                    Outcome.NOT_APPLICABLE,
                    "Contradiction detected in quantities; request declined and isolated from mining.",
                    evidence=(
                        f"contradiction issue: {issue.issue_id}",
                        *contradictions,
                    ),
                ),
                trace,
            )

        def dispatch_signed_generated_rule(
            signed_result: tuple[SignedRule, str, tuple[str, ...]],
        ) -> Response:
            signed_rule, answer, generated_evaluation_evidence = signed_result
            self.last_semantic_handler = "approved_expansion"
            if (
                signed_rule.rule.hypothesis is not None
                and signed_rule.rule.hypothesis.operation
                is CandidateOperation.ABSOLUTE_DIFFERENCE
                and effective_semantics.difference_requested
            ):
                result_evidence = next(
                    (
                        item
                        for item in generated_evaluation_evidence
                        if item.startswith("generated result:")
                    ),
                    None,
                )
                if result_evidence is not None:
                    result_match = re.match(
                        r"generated result:\s*(?P<value>\S+)\s+"
                        r"(?P<unit>[^;]+);",
                        result_evidence,
                    )
                    if result_match is not None:
                        unit = result_match.group("unit").strip()
                        answer = (
                            f"差值={result_match.group('value')} {unit}"
                            if unit != "(unitless)"
                            else f"差值={result_match.group('value')}"
                        )
            self.active_topic = "physics.distance"
            self.last_generated_answer = (signed_rule.rule.rule_id, text)
            disputed = signed_rule.status is RuleStatus.CHALLENGED
            automatic_issues = self.shared.seed_library.observe_generated_answer(
                text,
                signed_rule,
                answer,
            )
            answer_evidence = tuple(
                f"automatic regression issue: {issue.issue_id}"
                for issue in automatic_issues
            )
            return self._finish(
                Response(
                    Outcome.ANSWERED,
                    (
                        f"{answer}（该规则有未决争议）"
                        if disputed
                        else answer
                    ),
                    evidence=(
                        f"signed rule: {signed_rule.rule.rule_id}",
                        f"approved by: {signed_rule.reviewer}",
                        f"generated lineage: {signed_rule.origin_lineage.value}",
                        f"candidate formula: {signed_rule.rule.formula}",
                        *generated_evaluation_evidence,
                        *(
                            (
                                "semantic role cues: "
                                f"left={','.join(signed_rule.rule.hypothesis.left_role_markers)}; "
                                f"right={','.join(signed_rule.rule.hypothesis.right_role_markers)}",
                            )
                            if signed_rule.rule.hypothesis is not None
                            and signed_rule.rule.hypothesis.left_role_markers
                            else ()
                        ),
                        *(
                            ("rule status: challenged",)
                            if disputed
                            else ()
                        ),
                        *answer_evidence,
                    ),
                ),
                trace,
            )

        if unresolved_numeric_binding:
            trace.append("semantic_binding_unresolved:refuse_positional_fallback")
            return self._finish(
                Response(
                    Outcome.NEED_INPUT,
                    "The numeric roles are ambiguous; identify which quantities fill each role.",
                    missing=("unambiguous quantity-role binding",),
                    evidence=(
                        "no numeric value was selected by position or ordinal fallback",
                    ),
                ),
                trace,
            )

        change = next(
            (
                assertion
                for assertion in effective_semantics.assertions
                if isinstance(assertion, ChangeDirectionAssertion)
            ),
            None,
        )
        if (
            change is not None
            and semantic_route is not None
            and semantic_route.species
            in {
                SemanticSpecies.CHANGE_NET,
                SemanticSpecies.CHANGE_CUMULATIVE,
            }
        ):
            self.last_semantic_handler = semantic_route.path[-1]
        if (
            change is not None
            and semantic_route is not None
            and semantic_route.species
            in {
                SemanticSpecies.CHANGE_NET,
                SemanticSpecies.CHANGE_CUMULATIVE,
            }
        ):
            if semantic_slots is None:
                trace.append("semantic_change_sequence_unresolved:missing_slots")
                return self._finish(
                    Response(
                        Outcome.NEED_INPUT,
                        "The change operation has no bound quantity sequence.",
                        missing=("ordered quantity sequence",),
                    ),
                    trace,
                )
            if not change.magnitude_requested and not change.final_value_requested:
                trace.append(
                    "semantic_change_sequence_evaluation:"
                    f"route={semantic_route.species.value};"
                    f"measure={change.measure.value};intent=missing"
                )
                return self._finish(
                    Response(
                        Outcome.NEED_INPUT,
                        "Specify whether to report the final value or a change amount.",
                        missing=("change query intent",),
                        evidence=(
                            "the quantity sequence is bound but the requested change operation is unresolved",
                        ),
                    ),
                    trace,
                )
            slots_by_id = {slot.slot_id: slot for slot in semantic_slots}
            path_ids = change.waypoint_slots or (
                change.before_slot,
                change.after_slot,
            )
            path = tuple(
                slots_by_id.get(slot_id) for slot_id in path_ids
            )
            if not all(slot is not None for slot in path):
                trace.append("semantic_change_sequence_unresolved:unbound_waypoint")
                return self._finish(
                    Response(
                        Outcome.NEED_INPUT,
                        "The change operation does not bind every quantity in its sequence.",
                        missing=("bound change-sequence quantities",),
                    ),
                    trace,
                )
            concrete_path = tuple(
                slot for slot in path if slot is not None
            )
            if concrete_path:
                before_slot = concrete_path[0]
                after_slot = concrete_path[-1]
                if len(concrete_path) > 2 or change.is_delta_sequence:
                    normalized_values = []
                    answer_evidence = [
                        "change path: "
                        + " -> ".join(slot.slot_id for slot in concrete_path),
                        f"change measure: {change.measure.value}",
                        f"answer unit: {before_slot.unit}",
                    ]
                    for slot in concrete_path:
                        normalized = _normalize_arithmetic_slot(
                            slot,
                            before_slot.unit,
                            unit_conversions,
                        )
                        if normalized is None:
                            trace.extend(
                                ("unit_compatibility_check", "unit_incompatibility")
                            )
                            return self._finish(
                                Response(
                                    Outcome.NO_EVIDENCE,
                                    "The requested change magnitude cannot be normalized.",
                                    evidence=(
                                        f"no valid conversion from {slot.unit} to "
                                        f"{before_slot.unit}",
                                    ),
                                ),
                                trace,
                            )
                        value, source, normalization_evidence = normalized
                        normalized_values.append(value)
                        answer_evidence.append(normalization_evidence)
                        if source != "identity":
                            trace.append(
                                f"unit_normalization:{normalization_evidence}"
                            )
                    delta_values = (
                        tuple(normalized_values[1:])
                        if change.is_delta_sequence
                        else tuple(
                            after - before
                            for before, after in zip(
                                normalized_values,
                                normalized_values[1:],
                            )
                        )
                    )
                    delta_directions = (
                        change.leg_directions
                        if change.is_delta_sequence
                        else tuple(
                            ChangeDirection.INCREASE
                            if delta > 0
                            else ChangeDirection.DECREASE
                            for delta in delta_values
                        )
                    )
                    delta_role_evidence = []
                    for index, (slot, direction, value) in enumerate(
                        zip(
                            concrete_path[1:],
                            delta_directions,
                            delta_values,
                            strict=True,
                        ),
                        start=1,
                    ):
                        signed_value = (
                            value
                            if direction is ChangeDirection.INCREASE
                            else -value
                        )
                        signed_text = format(signed_value.normalize(), "f")
                        if signed_value > 0:
                            signed_text = "+" + signed_text
                        delta_role_evidence.append(
                            f"delta-{index}={slot.slot_id}:"
                            f"{direction.value}:"
                            f"{format(abs(value).normalize(), 'f')};"
                            f"signed_delta={signed_text};"
                            f"delta_unit={before_slot.unit}"
                        )
                    self.last_semantic_diagnostics.append(
                        "change sequence roles: baseline="
                        f"{concrete_path[0].slot_id};"
                        f"baseline_value="
                        f"{format(normalized_values[0].normalize(), 'f')};"
                        f"baseline_unit={before_slot.unit};"
                        + ";".join(delta_role_evidence)
                    )
                    aggregate_semantics = (
                        "baseline_plus_signed_deltas"
                        if change.final_value_requested
                        else (
                            "sum_positive_delta_magnitudes"
                            if change.requested_direction
                            is ChangeDirection.INCREASE
                            else "sum_negative_delta_magnitudes"
                        )
                        if change.measure
                        is ChangeMeasure.CUMULATIVE_DIRECTIONAL
                        else "signed_delta_sum"
                    )
                    self.last_semantic_diagnostics.append(
                        f"change aggregate semantics: {aggregate_semantics}"
                    )
                    if change.is_delta_sequence:
                        if change.final_value_requested:
                            net_change = sum(
                                (
                                    value
                                    if direction is ChangeDirection.INCREASE
                                    else -value
                                )
                                for value, direction in zip(
                                    normalized_values[1:],
                                    change.leg_directions,
                                )
                            )
                            final_value = normalized_values[0] + net_change
                            label = "最终值"
                            answer_value = format(final_value.normalize(), "f")
                        elif change.measure is ChangeMeasure.CUMULATIVE_DIRECTIONAL:
                            direction = change.requested_direction
                            if direction is None:
                                return self._finish(
                                    Response(
                                        Outcome.NO_EVIDENCE,
                                        "A cumulative change needs an explicit direction.",
                                        evidence=tuple(answer_evidence),
                                    ),
                                    trace,
                                )
                            magnitude = sum(
                                value
                                for value, leg_direction in zip(
                                    normalized_values[1:],
                                    change.leg_directions,
                                )
                                if leg_direction is direction
                            )
                            label = (
                                "累计增加幅度"
                                if direction is ChangeDirection.INCREASE
                                else "累计下降幅度"
                            )
                            answer_value = format(magnitude.normalize(), "f")
                        else:
                            net_change = sum(
                                (
                                    value
                                    if direction is ChangeDirection.INCREASE
                                    else -value
                                )
                                for value, direction in zip(
                                    normalized_values[1:],
                                    change.leg_directions,
                                )
                            )
                            endpoint_direction = _endpoint_comparison_direction(text)
                            if endpoint_direction is ChangeDirection.INCREASE:
                                label = "增加幅度"
                                answer_value = format(net_change.normalize(), "f")
                            elif endpoint_direction is ChangeDirection.DECREASE:
                                label = "下降幅度"
                                answer_value = format(abs(net_change).normalize(), "f")
                            else:
                                label = "净变化"
                                answer_value = (
                                    f"+{format(net_change.normalize(), 'f')}"
                                    if net_change > 0
                                    else format(net_change.normalize(), "f")
                                )
                    elif change.final_value_requested:
                        label = "最终值"
                        answer_value = format(
                            normalized_values[-1].normalize(),
                            "f",
                        )
                    elif change.measure is ChangeMeasure.CUMULATIVE_DIRECTIONAL:
                        direction = change.requested_direction
                        if direction is None:
                            return self._finish(
                                Response(
                                    Outcome.NO_EVIDENCE,
                                    "A cumulative change needs an explicit direction.",
                                    evidence=tuple(answer_evidence),
                                ),
                                trace,
                            )
                        deltas = tuple(
                            after - before
                            for before, after in zip(
                                normalized_values,
                                normalized_values[1:],
                            )
                        )
                        magnitude = sum(
                            (
                                delta
                                if direction is ChangeDirection.INCREASE
                                else -delta
                            )
                            for delta in deltas
                            if (
                                delta > 0
                                if direction is ChangeDirection.INCREASE
                                else delta < 0
                            )
                        )
                        label = (
                            "累计增加幅度"
                            if direction is ChangeDirection.INCREASE
                            else "累计下降幅度"
                        )
                        answer_value = format(magnitude.normalize(), "f")
                    else:
                        net_change = normalized_values[-1] - normalized_values[0]
                        label = "净变化"
                        answer_value = (
                            f"+{format(net_change.normalize(), 'f')}"
                            if net_change > 0
                            else format(net_change.normalize(), "f")
                        )
                    trace.append("change_sequence_answer")
                    return self._finish(
                        Response(
                            Outcome.ANSWERED,
                            f"{label}={answer_value} {before_slot.unit}",
                            evidence=tuple(answer_evidence),
                        ),
                        trace,
                    )

                before_slot, after_slot = concrete_path
                factor, source, error, conversion_evidence = (
                    _conversion_resolution(
                        after_slot.unit,
                        before_slot.unit,
                        unit_conversions,
                    )
                )
                if error is not None or factor is None:
                    trace.extend(("unit_compatibility_check", "unit_incompatibility"))
                    return self._finish(
                        Response(
                            Outcome.NO_EVIDENCE,
                            "The requested change magnitude cannot be normalized.",
                            evidence=(error or "conversion unavailable",),
                        ),
                        trace,
                    )
                normalized_after = after_slot.value * factor
                if change.final_value_requested:
                    trace.append("change_final_value_answer")
                    return self._finish(
                        Response(
                            Outcome.ANSWERED,
                            f"最终值={format(normalized_after.normalize(), 'f')} "
                            f"{before_slot.unit}",
                            evidence=(
                                f"change roles: before={before_slot.slot_id}; "
                                f"after={after_slot.slot_id}",
                                f"answer unit: {before_slot.unit}",
                            ),
                        ),
                        trace,
                    )
                magnitude = (
                    normalized_after - before_slot.value
                    if change.direction is ChangeDirection.INCREASE
                    else before_slot.value - normalized_after
                )
                if magnitude < 0:
                    raise ValueError(
                        "change magnitude reached answer path despite a failed premise check"
                    )
                label = (
                    "增加幅度"
                    if change.direction is ChangeDirection.INCREASE
                    else "下降幅度"
                )
                answer_evidence = [
                    f"change roles: before={before_slot.slot_id}; "
                    f"after={after_slot.slot_id}",
                    f"answer unit: {before_slot.unit}",
                ]
                if source != "identity":
                    answer_evidence.append(
                        "unit normalization: "
                        f"{after_slot.value} {after_slot.unit} -> "
                        f"{normalized_after} {before_slot.unit}; "
                        f"factor={factor}; source={source}; "
                        f"{conversion_evidence or ''}"
                    )
                trace.append("change_magnitude_answer")
                return self._finish(
                    Response(
                        Outcome.ANSWERED,
                        f"{label}={format(magnitude.normalize(), 'f')} "
                        f"{before_slot.unit}",
                        evidence=tuple(answer_evidence),
                    ),
                    trace,
                )

        comparison = next(
            (
                assertion
                for assertion in effective_semantics.assertions
                if isinstance(assertion, QuantityComparisonAssertion)
            ),
            None,
        )
        difference = next(
            (
                assertion
                for assertion in effective_semantics.assertions
                if isinstance(assertion, QuantityDifferenceAssertion)
            ),
            None,
        )
        if effective_semantics.difference_requested or difference is not None:
            if (
                semantic_route is not None
                and semantic_route.species is SemanticSpecies.DIFFERENCE
            ):
                self.last_semantic_handler = "builtin.difference"
            if (
                (comparison is not None or difference is not None)
                and semantic_route is not None
                and semantic_route.species is SemanticSpecies.DIFFERENCE
                and semantic_slots is not None
            ):
                slots_by_id = {
                    slot.slot_id: slot for slot in semantic_slots
                }
                left_slot_id = (
                    comparison.left_slot
                    if comparison is not None
                    else difference.left_slot
                )
                right_slot_id = (
                    comparison.right_slot
                    if comparison is not None
                    else difference.right_slot
                )
                left_slot = slots_by_id.get(left_slot_id)
                right_slot = slots_by_id.get(right_slot_id)
                if (
                    left_slot is not None
                    and right_slot is not None
                    and left_slot.feature == right_slot.feature
                ):
                    factor, source, error, conversion_evidence = (
                        _conversion_resolution(
                            right_slot.unit,
                            left_slot.unit,
                            unit_conversions,
                        )
                    )
                    if error is not None or factor is None:
                        trace.extend(
                            ("unit_compatibility_check", "unit_incompatibility")
                        )
                        return self._finish(
                            Response(
                                Outcome.NO_EVIDENCE,
                                "The requested difference cannot be normalized.",
                                evidence=(error or "conversion unavailable",),
                            ),
                            trace,
                        )
                    normalized_right = right_slot.value * factor
                    if comparison is not None and (
                        (
                            comparison.relation is ComparisonRelation.GREATER_THAN
                            and left_slot.value <= normalized_right
                        )
                        or (
                            comparison.relation is ComparisonRelation.LESS_THAN
                            and left_slot.value >= normalized_right
                        )
                    ):
                        trace.append("comparison_difference_polarity_conflict")
                        return self._finish(
                            Response(
                                Outcome.PREMISE_CONTRADICTION,
                                "The directional comparison premise conflicts with the supplied values; no difference was produced.",
                                evidence=(
                                    "directed comparison polarity check failed",
                                ),
                            ),
                            trace,
                        )
                    difference = abs(left_slot.value - normalized_right)
                    trace.append("comparison_difference_answer")
                    normalization = (
                        None
                        if source == "identity"
                        else UnitNormalizationAudit(
                            slot_id=right_slot.slot_id,
                            source_value=right_slot.value,
                            source_unit=right_slot.unit,
                            normalized_value=normalized_right,
                            target_unit=left_slot.unit,
                            factor=factor,
                            source=source,
                            evidence=conversion_evidence or "",
                        )
                    )
                    answer_evidence = [
                        f"selected slots: {left_slot.slot_id}, "
                        f"{right_slot.slot_id}",
                        f"excluded slots: "
                        f"{', '.join(effective_semantics.excluded_slot_ids)}",
                        "comparison difference is symmetric",
                        f"answer unit: {left_slot.unit}",
                    ]
                    if normalization is not None:
                        answer_evidence.append(
                            "unit normalization: "
                            f"{normalization.source_value} "
                            f"{normalization.source_unit} -> "
                            f"{normalization.normalized_value} "
                            f"{normalization.target_unit}; "
                            f"factor={normalization.factor}; "
                            f"source={normalization.source}; "
                            f"{normalization.evidence}"
                        )
                    return self._finish(
                        Response(
                            Outcome.ANSWERED,
                            f"差值={format(difference.normalize(), 'f')} "
                            f"{left_slot.unit}",
                            evidence=tuple(answer_evidence),
                        ),
                        trace,
                    )
        if (
            comparison is not None
            and not effective_semantics.difference_requested
            and semantic_slots is not None
        ):
            slots_by_id = {
                slot.slot_id: slot for slot in semantic_slots
            }
            left_slot = slots_by_id.get(comparison.left_slot)
            right_slot = slots_by_id.get(comparison.right_slot)
            if (
                left_slot is not None
                and right_slot is not None
                and left_slot.unit != right_slot.unit
            ):
                factor, source, error, conversion_evidence = (
                    _conversion_resolution(
                        right_slot.unit,
                        left_slot.unit,
                        unit_conversions,
                    )
                )
                if error is None and factor is not None:
                    normalized_right = right_slot.value * factor
                    order = (
                        QuantityOrder.GREATER_THAN
                        if left_slot.value > normalized_right
                        else QuantityOrder.LESS_THAN
                        if left_slot.value < normalized_right
                        else QuantityOrder.EQUAL
                    )
                    trace.append("cross_unit_comparison_answer")
                    return self._finish(
                        Response(
                            Outcome.ANSWERED,
                            "比较结果="
                            + {
                                QuantityOrder.GREATER_THAN: "左侧量更大",
                                QuantityOrder.LESS_THAN: "左侧量更小",
                                QuantityOrder.EQUAL: "两量相等",
                            }[order],
                            evidence=(
                                f"normalized comparison: {left_slot.value} "
                                f"{left_slot.unit} vs {normalized_right} "
                                f"{left_slot.unit}",
                                f"conversion source={source}; "
                                f"{conversion_evidence}",
                            ),
                        ),
                        trace,
                    )

        if self._is_compound_action(normalized):
            self.active_topic = "compound"
            return self._finish(
                Response(
                    Outcome.NO_EVIDENCE,
                    "Compound intent is recognized but unsupported; no component was executed.",
                ),
                trace,
            )

        if self._is_weather_query(normalized):
            self.active_topic = "weather"
            trace.append("noise_rejection")
            return self._finish(
                Response(Outcome.NOT_APPLICABLE, "No weather handler is configured."),
                trace,
            )

        if not semantic_slots:
            reference_response = self._process_quantitative_reference(
                normalized,
                trace,
                unit_conversions,
            )
            if reference_response is not None:
                return self._finish(reference_response, trace)

        site = self._find_site(normalized)
        if self._is_metric_query(normalized):
            metric = "humidity" if "湿度" in normalized else "temperature"
            topic = f"greenhouse.{metric}"
            self.active_topic = topic
            if site:
                self._mention(site, topic)
                return self._finish(
                    Response(
                        Outcome.NO_EVIDENCE,
                        f"{site} {metric} is recognized, but no reading is available.",
                        evidence=(f"explicit site: {site}",),
                    ),
                    trace,
                )
            self.pending[topic] = Pending(
                topic=topic,
                question=raw,
                missing=("site",),
            )
            return self._finish(
                Response(
                    Outcome.NEED_INPUT,
                    f"To look up {metric}, provide the greenhouse.",
                    missing=("site",),
                ),
                trace,
            )

        pending_site = site or self._find_bare_site(normalized)
        if pending_site and self.active_topic in self.pending:
            pending = self.pending[self.active_topic]
            if "site" in pending.missing:
                pending.bound["site"] = pending_site
                pending.missing = tuple(slot for slot in pending.missing if slot != "site")
                self._mention(pending_site, pending.topic)
                del self.pending[pending.topic]
                metric = pending.topic.rsplit(".", 1)[-1]
                return self._finish(
                    Response(
                        Outcome.NO_EVIDENCE,
                        f"{pending_site} {metric} is identified, but no reading is available.",
                        evidence=(f"slot site={pending_site}",),
                    ),
                    trace,
                )

        if self._is_implicit_reference(normalized):
            entity, error = self.resolve_reference()
            if error:
                return self._finish(
                    Response(
                        Outcome.NEED_INPUT,
                        error,
                        missing=("which greenhouse",),
                    ),
                    trace,
                )
            return self._finish(
                Response(
                    Outcome.NO_EVIDENCE,
                    f"Reference resolved to {entity}; no measurement is available.",
                    evidence=(f"bounded reference: {entity}",),
                ),
                trace,
            )

        if (
            self._contains_unsupported_negation(normalized)
            and not _is_structured_quantity_correction(normalized)
        ):
            return self._finish(
                Response(Outcome.NO_EVIDENCE, "Negated or unparsed input was not partially consumed."),
                trace,
            )

        unresolved_quantity_structure = bool(semantic_slots) and not (
            effective_semantics.assertions
            or effective_semantics.premise_assertions
        )
        difference_surface_requested = (
            _has_absolute_difference_request(normalized)
            or _has_pairwise_difference_request(normalized)
        )
        difference_binding = next(
            (
                assertion
                for assertion in effective_semantics.assertions
                if isinstance(assertion, QuantityDifferenceAssertion)
            ),
            None,
        )
        comparison_binding = next(
            (
                assertion
                for assertion in effective_semantics.assertions
                if isinstance(assertion, QuantityComparisonAssertion)
            ),
            None,
        )
        difference_slot_ids = (
            (
                difference_binding.left_slot,
                difference_binding.right_slot,
            )
            if difference_binding is not None
            else (
                (
                    comparison_binding.left_slot,
                    comparison_binding.right_slot,
                )
                if comparison_binding is not None
                and effective_semantics.difference_requested
                else ()
            )
        )
        difference_slots = (
            {slot.slot_id: slot for slot in semantic_slots}
            if semantic_slots is not None
            else {}
        )
        valid_difference_binding = (
            len(difference_slot_ids) == 2
            and all(slot_id in difference_slots for slot_id in difference_slot_ids)
            and difference_slots[difference_slot_ids[0]].feature
            == difference_slots[difference_slot_ids[1]].feature
        )
        if difference_surface_requested and (
            semantic_route is None
            or semantic_route.species is not SemanticSpecies.DIFFERENCE
            or not valid_difference_binding
        ):
            trace.append(
                "semantic_difference_declined:unresolved_or_incompatible_operands"
            )
            has_two_slots = semantic_slots is not None and len(semantic_slots) >= 2
            same_dimension_pair = (
                has_two_slots
                and len(semantic_slots) == 2
                and semantic_slots[0].feature == semantic_slots[1].feature
            )
            if not has_two_slots or same_dimension_pair:
                return self._finish(
                    Response(
                        Outcome.NEED_INPUT,
                        "The requested difference needs two clearly bound quantities.",
                        missing=("operands",),
                        evidence=(
                            "difference operand binding is incomplete",
                        ),
                    ),
                    trace,
                )
            return self._finish(
                Response(
                    Outcome.NO_EVIDENCE,
                    "The requested difference needs two semantically compatible quantities.",
                    evidence=(
                        "difference operands were not bound to a compatible dimension and role",
                    ),
                ),
                trace,
            )
        signed_result = self.shared.seed_library.evaluate_signed_generated_rule(
            normalized
        )
        if signed_result is not None:
            signed_rule = signed_result[0]
            hypothesis = signed_rule.rule.hypothesis
            if unresolved_quantity_structure:
                if _has_typed_generated_role_binding(
                    signed_rule,
                    semantic_slots,
                ):
                    trace[:] = [
                        item
                        for item in trace
                        if not item.startswith(
                            (
                                "semantic_fallback:unresolved-quantity-structure",
                                "unresolved_numeric_slots:",
                            )
                        )
                    ]
                    trace.append(
                        "semantic_binding_typed_generated_template:"
                        f"{signed_rule.rule.input_shape.value}"
                    )
                    return dispatch_signed_generated_rule(signed_result)
            elif (
                hypothesis is None
                or hypothesis.operation
                is not CandidateOperation.ABSOLUTE_DIFFERENCE
            ):
                return dispatch_signed_generated_rule(signed_result)
            trace.append(
                "generated_rule_declined:semantic_difference_requires_builtin_binding"
            )

        semantic_arithmetic = _process_semantic_arithmetic(
            text,
            effective_semantics,
            semantic_slots,
            unit_conversions,
            trace,
        ) if (
            semantic_route is not None
            and semantic_route.species
            in {
                SemanticSpecies.PART_WHOLE,
                SemanticSpecies.RATIO,
                SemanticSpecies.MULTI_SUM,
            }
        ) else None
        if semantic_arithmetic is not None:
            assert semantic_route is not None
            self.last_semantic_handler = semantic_route.path[-1]
            return self._finish(semantic_arithmetic, trace)

        complete_difference_route = (
            semantic_route is not None
            and semantic_route.species is SemanticSpecies.DIFFERENCE
            and valid_difference_binding
        )
        if complete_difference_route:
            trace.append("semantic_difference_evaluation_fallthrough")
            return self._finish(
                Response(
                    Outcome.NEED_INPUT,
                    "The bound difference could not be evaluated; no seed relation was substituted.",
                    missing=("difference evaluation",),
                ),
                trace,
            )
        seed_relation = self._process_seed_relation(
            relation_input,
            trace,
            effective_semantics.assertions,
        )
        if seed_relation is not None:
            if (
                seed_relation.outcome is Outcome.NEED_INPUT
                and "seed_rule_solve" in trace
                and any(
                    entry.startswith("unresolved_numeric_slots:")
                    for entry in trace
                )
            ):
                self.shared_shadow_record(
                    raw,
                    "unclaimed seed relation could not bind supplied quantities",
                )
            return self._finish(seed_relation, trace)

        physics = self._process_physics(
            raw,
            relation_input,
            effective_semantics.assertions,
            trace,
        )
        if physics is not None:
            return self._finish(physics, trace)

        _, requests_change_magnitude = _change_query_intent(normalized)
        requests_change_without_series = any(
            cue in normalized
            for cue in (
                *_INCREASE_CUES,
                *_DECREASE_CUES,
                "变化",
                "变动",
                "变了",
                "改变",
                "累计",
            )
        )
        is_arithmetic_expression = re.search(
            r"\d\s*[+\-*/÷×]\s*\d",
            normalized,
        ) is not None
        if (
            requests_change_magnitude
            and requests_change_without_series
            and not is_arithmetic_expression
            and not semantic_slots
        ):
            trace.append(
                "reference_change_unresolved:non_temporal_observations"
            )
            return self._finish(
                Response(
                    Outcome.NEED_INPUT,
                    "No ordered measurement series is available; provide named earlier and later timepoints.",
                    missing=("ordered time-series measurements",),
                    evidence=(
                        "reference change: no distinct temporal measurements",
                    ),
                ),
                trace,
            )

        if not _has_quantitative_signal(raw):
            trace.append("noise_rejection")
            return self._finish(
                Response(
                    Outcome.NOT_APPLICABLE,
                    "Unrecognized non-quantitative input was rejected without rule inference.",
                ),
                trace,
            )

        if not effective_semantics.assertions and _has_reference_aggregate_cue(
            normalized
        ):
            trace.append("reference_unresolved:no_prior_quantity_match")
            return self._finish(
                Response(
                    Outcome.NEED_INPUT,
                    "No compatible source quantities are bound for this total; provide the quantities to combine.",
                    missing=("entity or quantity",),
                    evidence=("quantity resolution: no bound aggregation sources",),
                ),
                trace,
            )

        self.shared_shadow_record(raw, "no matching rule")
        return self._finish(
            Response(
                Outcome.NO_EVIDENCE,
                "Quantitative input was retained, but no supported operation or source binding was identified.",
                evidence=(
                    "quantitative request unresolved: no supported semantic handler",
                ),
            ),
            trace,
        )

    def resolve_reference(self) -> tuple[str | None, str | None]:
        recent = list(self.references)[-self.reference_window :]
        if not recent or self.turn - recent[-1].turn > self.max_reference_age:
            return None, "Which greenhouse do you mean? Please name it again."
        distinct = {item.entity for item in recent}
        if len(distinct) >= 3:
            return None, "Which greenhouse do you mean? Recent candidates are ambiguous."
        latest = recent[-1]
        return latest.entity, None

    def set_session_alias(self, alias: str, entity: str) -> None:
        if entity not in set(_SITE_ALIASES.values()):
            raise ValueError(f"unsupported greenhouse: {entity}")
        self.session_aliases[alias] = entity

    def revoke_session_alias(self, alias: str) -> Receipt:
        value = self.session_aliases.pop(alias, None)
        if value is None:
            return Receipt(False, f"state unchanged: no session alias {alias}")
        return Receipt(True, f"revoked session alias {alias} (was {value}); long-term state unchanged")

    def lookup_alias(self, alias: str) -> str | None:
        return self.session_aliases.get(alias)

    def _remember_quantitative_facts(
        self,
        text: str,
        slots: tuple[AbstractNumericSlot, ...] | None,
        semantics: InputSemantics,
        unit_conversions: tuple[UnitConversionDeclaration, ...],
        trace: list[str],
        write_allowed: bool = True,
        excluded_slot_ids: frozenset[str] = frozenset(),
    ) -> None:
        if not slots:
            return
        explicit_update = any(
            cue in text for cue in _QUANTITY_UPDATE_CUES
        ) or _is_structured_quantity_correction(self._active_input_text)
        timepoint_rank = _measurement_timepoint_rank(text)
        topic_candidates: list[QuantitativeFact] = []
        for slot in slots:
            entity, measure_label = _quantity_entity_and_measure_label(
                text, slot, slots
            )
            topic = self._quantity_topic
            inherited_entity = False
            inherited_measure = False
            if not entity and topic is not None and len(slots) == 1:
                if measure_label:
                    entity = topic.entity
                    inherited_entity = True
                elif explicit_update and slot.feature == topic.feature:
                    factor, _, error, _ = _conversion_resolution(
                        topic.unit,
                        slot.unit,
                        (*unit_conversions, *topic.unit_conversions),
                    )
                    if factor is not None and error is None:
                        entity = topic.entity
                        measure_label = topic.measure_label
                        inherited_entity = True
                        inherited_measure = True
            spans = _quantity_surface_spans(
                text,
                slot,
                entity,
                measure_label,
            )
            canonical_measure = (
                _canonical_quantity_measure_label(measure_label)
                if measure_label
                else None
            )
            unit_feature_binding = (
                not measure_label
                and write_allowed
                and bool(slot.unit and slot.feature)
                and _abstract_unit_feature(slot.unit) == slot.feature
            )
            measure_binding_source = (
                "explicit_label"
                if measure_label
                else "unit_feature"
                if unit_feature_binding
                else None
            )
            canonical_measure_key = (
                canonical_measure
                if canonical_measure is not None
                else f"unit_feature:{slot.feature}"
                if unit_feature_binding
                else None
            )
            duplicate_suppression_decision = "not_evaluated"
            ordering_diagnostics: dict[str, int | None] = {
                "turn": self.turn,
                "latest_turn_before_write": None,
                "supersedes_turn": None,
                "latest_turn_after_write": None,
                "duplicate_match_turn": None,
            }

            def record_diagnostic(
                written: bool,
                skip_reason: str | None,
            ) -> None:
                evidence = {
                    **spans,
                    "slot_id": slot.slot_id,
                    "source_turn": self.turn,
                    "canonical_entity_alias": entity,
                    "raw_measure_label": measure_label,
                    "canonical_measure_key": canonical_measure_key,
                    "value": str(slot.value),
                    "unit": slot.unit,
                    "feature": slot.feature,
                    "explicit_update": explicit_update,
                    "duplicate_suppression_decision": (
                        duplicate_suppression_decision
                    ),
                    "turn_ordering": dict(ordering_diagnostics),
                    "written": written,
                    "skip_reason": skip_reason,
                }
                if measure_binding_source == "unit_feature":
                    evidence["measure_binding_source"] = measure_binding_source
                    evidence["measure_feature"] = slot.feature
                self.last_quantity_memory_diagnostics.append(evidence)

            if semantics.assertions and not semantics.selected_slot_ids:
                record_diagnostic(False, "unselected_semantic_slots")
                continue
            if not measure_label and (
                not slot.unit
                or not slot.feature
                or _abstract_unit_feature(slot.unit) != slot.feature
                or not write_allowed
            ):
                trace.append(
                    f"quantity_fact_skipped:missing_measure_binding;"
                    f"turn={self.turn};slot={slot.slot_id}"
                )
                record_diagnostic(False, "missing_measure_binding")
                continue
            canonical_measure = (
                _canonical_quantity_measure_label(measure_label)
                if measure_label
                else None
            )
            if (
                measure_label
                and not inherited_measure
                and not spans["measure_span_matches_label"]
            ):
                trace.append(
                    f"quantity_fact_skipped:measure_surface_mismatch;"
                    f"turn={self.turn};slot={slot.slot_id};"
                    f"measure={measure_label}"
                )
                record_diagnostic(False, "measure_surface_mismatch")
                continue
            if not entity:
                trace.append(
                    f"quantity_fact_skipped:missing_entity_binding;"
                    f"turn={self.turn};slot={slot.slot_id};"
                    f"measure={canonical_measure}"
                )
                record_diagnostic(False, "missing_entity_binding")
                continue
            if not inherited_entity and not spans["entity_span_matches_alias"]:
                trace.append(
                    f"quantity_fact_skipped:entity_surface_mismatch;"
                    f"turn={self.turn};slot={slot.slot_id};"
                    f"alias={entity}"
                )
                record_diagnostic(False, "entity_surface_mismatch")
                continue
            if not measure_label and re.search(
                r"(?:的|在|处于|情况下|条件下|标准大气压)",
                entity,
            ):
                trace.append(
                    f"quantity_fact_skipped:missing_measure_binding;"
                    f"turn={self.turn};slot={slot.slot_id}"
                )
                record_diagnostic(False, "ambiguous_implicit_entity")
                continue
            allowed_features = _MEASURE_FEATURE_CONSTRAINTS.get(
                canonical_measure
            )
            if allowed_features is not None and slot.feature not in allowed_features:
                trace.append(
                    f"quantity_fact_skipped:measure_unit_mismatch;"
                    f"turn={self.turn};slot={slot.slot_id};"
                    f"measure={canonical_measure};feature={slot.feature}"
                )
                record_diagnostic(False, "measure_unit_mismatch")
                continue
            if not write_allowed:
                trace.append(
                    f"quantity_fact_skipped:question_operand_not_declaration;"
                    f"turn={self.turn};slot={slot.slot_id}"
                )
                record_diagnostic(False, "question_operand_not_declaration")
                continue
            if slot.slot_id in excluded_slot_ids:
                trace.append(
                    f"quantity_fact_skipped:question_operand_not_declaration;"
                    f"turn={self.turn};slot={slot.slot_id}"
                )
                record_diagnostic(False, "question_operand_not_declaration")
                continue
            aliases = (entity,) if entity else ()
            if not aliases:
                trace.append(
                    f"quantity_fact_skipped:missing_entity_binding;"
                    f"turn={self.turn};slot={slot.slot_id};"
                    f"measure={canonical_measure}"
                )
                record_diagnostic(False, "missing_entity_binding")
                continue
            if explicit_update:
                prior_aliases = {
                    alias
                    for previous in self.quantitative_facts
                    if previous.feature == slot.feature
                    for alias in previous.aliases
                    if _entity_alias_is_mentioned(text, alias)
                }
                if len(prior_aliases) == 1:
                    aliases = (next(iter(prior_aliases)),)
            measure_key = (
                aliases[0],
                slot.feature,
                _canonical_quantity_measure_label(measure_label)
                if measure_label
                else None,
            )
            previous = self._latest_fact_by_measure.get(measure_key)
            ordering_diagnostics["latest_turn_before_write"] = (
                previous.turn if previous is not None else None
            )

            def is_same_observation(previous_fact: QuantitativeFact) -> bool:
                if (
                    previous_fact.aliases != aliases
                    or previous_fact.feature != slot.feature
                    or _canonical_quantity_measure_label(
                        previous_fact.measure_label or ""
                    )
                    != _canonical_quantity_measure_label(
                        measure_label or ""
                    )
                    or previous_fact.timepoint_rank != timepoint_rank
                ):
                    return False
                factor, _, error, _ = _conversion_resolution(
                    previous_fact.unit,
                    slot.unit,
                    (*unit_conversions, *previous_fact.unit_conversions),
                )
                return (
                    factor is not None
                    and error is None
                    and previous_fact.value * factor == slot.value
                )

            duplicate = (
                previous
                if previous is not None
                and is_same_observation(previous)
                else None
            )
            if duplicate is not None:
                duplicate_suppression_decision = (
                    "suppressed_semantic_duplicate"
                )
                ordering_diagnostics["duplicate_match_turn"] = duplicate.turn
                ordering_diagnostics["latest_turn_after_write"] = (
                    previous.turn if previous is not None else None
                )
                trace.append(
                    f"duplicate_quantity_observation_suppressed:"
                    f"source_turn={duplicate.turn};slot={slot.slot_id}"
                )
                topic_candidates.append(duplicate)
                record_diagnostic(False, "duplicate_observation")
                continue
            duplicate_suppression_decision = "not_suppressed"
            supersedes_turn = previous.turn if previous is not None else None
            ordering_diagnostics["supersedes_turn"] = supersedes_turn
            fact = QuantitativeFact(
                aliases=aliases,
                slot_id=slot.slot_id,
                value=slot.value,
                unit=slot.unit,
                feature=slot.feature,
                turn=self.turn,
                source_text=text,
                unit_conversions=unit_conversions,
                supersedes_turn=supersedes_turn,
                measure_label=measure_label,
                timepoint_rank=timepoint_rank,
                explicit_update=explicit_update,
            )
            self._index_quantitative_fact(fact)
            self.quantitative_facts.append(fact)
            topic_candidates.append(fact)
            pending_clarification = self.pending_quantity_clarification
            if (
                pending_clarification is not None
                and fact.measure_label is not None
                and _canonical_quantity_measure_label(fact.measure_label)
                == pending_clarification.measure_key
            ):
                self._close_pending_quantity_clarification(
                    "replaced_by_commitment",
                    trace,
                )
            ordering_diagnostics["latest_turn_after_write"] = fact.turn
            trace.append(
                f"quantity_fact_recorded:turn={self.turn};"
                f"slot={slot.slot_id};aliases={','.join(aliases)};"
                f"value={slot.value} {slot.unit};feature={slot.feature};"
                f"measure_label={measure_label or ''};"
                f"explicit_update={str(explicit_update).lower()}"
            )
            record_diagnostic(True, None)
        if len(topic_candidates) == 1:
            self._update_quantity_topic(topic_candidates[0])

    def _resolve_pending_quantity_choice(
        self,
        text: str,
        trace: list[str],
    ) -> Response | None:
        pending = self.pending_quantity_clarification
        if pending is None:
            return None
        normalized = re.sub(r"[\s。.!！?？]+", "", text)
        known_measure_labels = tuple(
            fact.measure_label
            for fact in self.quantitative_facts
            if fact.measure_label
        )
        mentioned_measure_keys = {
            _canonical_quantity_measure_label(label)
            for label in _quantity_measure_labels(
                normalized,
                known_measure_labels,
            )
            if label and label in normalized
        }
        if mentioned_measure_keys and mentioned_measure_keys != {
            pending.measure_key
        }:
            trace.append(
                "quantity_clarification_choice:measure_mismatch"
            )
            return None

        selected_aliases = tuple(
            alias
            for alias in pending.candidates
            if _entity_alias_is_mentioned(
                normalized,
                alias,
                allow_unlisted_left_context=True,
            )
        )
        ordinal_alias = self._quantity_choice_by_ordinal(
            normalized,
            pending.candidates,
        )
        is_ordinal_choice = not selected_aliases and ordinal_alias is not None
        if not selected_aliases and ordinal_alias is not None:
            selected_aliases = (ordinal_alias,)
        if not selected_aliases:
            return None
        if (
            not is_ordinal_choice
            and not self._is_quantity_choice_utterance(
                normalized,
                selected_aliases,
            )
        ):
            if selected_aliases:
                trace.append(
                    "quantity_clarification_choice:non_response_input"
                )
            return None
        if len(selected_aliases) > 1:
            trace.append("quantity_clarification_choice:ambiguous")
            return Response(
                Outcome.NEED_INPUT,
                "The clarification names multiple candidates; select one entity.",
                missing=("one candidate entity",),
                evidence=tuple(
                    f"reference candidate: {alias}"
                    for alias in selected_aliases
                ),
            )
        if not selected_aliases:
            return None

        alias = selected_aliases[0]
        matching_facts = [
            fact
            for fact in self.quantitative_facts
            if alias in fact.aliases
            and fact.measure_label is not None
            and _canonical_quantity_measure_label(fact.measure_label)
            == pending.measure_key
        ]
        if not matching_facts:
            trace.append("quantity_clarification_choice:fact_unavailable")
            return Response(
                Outcome.NEED_INPUT,
                "The selected entity no longer has a compatible remembered quantity.",
                missing=("compatible quantity",),
            )

        selected = max(matching_facts, key=lambda fact: fact.turn)
        self._close_pending_quantity_clarification(
            "answered_by_selection",
            trace,
        )
        trace.append(
            f"reference_bind:{alias};source_turn={selected.turn};"
            f"slot={selected.slot_id};clarification=true"
        )
        return Response(
            Outcome.ANSWERED,
            f"{format(selected.value.normalize(), 'f')} {selected.unit}".strip(),
            evidence=(
                f"reference binding: {alias}; source turn={selected.turn}; "
                f"slot={selected.slot_id}",
                f"measure: {selected.measure_label or ''}",
                f"clarification for: {pending.question}",
            ),
        )

    def _close_pending_quantity_clarification(
        self,
        reason: str,
        trace: list[str],
    ) -> PendingQuantityClarificationClosure | None:
        pending = self.pending_quantity_clarification
        if pending is None:
            return None
        closure = PendingQuantityClarificationClosure(
            question=pending.question,
            measure_key=pending.measure_key,
            candidates=pending.candidates,
            created_turn=pending.created_turn,
            closed_turn=self.turn,
            reason=reason,
        )
        self.closed_quantity_clarifications.append(closure)
        self.pending_quantity_clarification = None
        if reason == "expired_by_timeout":
            trace.append(
                "quantity_clarification_expired:"
                f"created_turn={pending.created_turn};"
                f"current_turn={self.turn}"
            )
        else:
            legacy_reason = {
                "answered_by_selection": "answered",
                "replaced_by_commitment": "replaced_by_commitment",
                "replaced_by_clarification": "replaced_by_clarification",
                "cancelled": "cancelled",
            }[reason]
            trace.append(
                f"quantity_clarification_closed:{legacy_reason}"
            )
        trace.append(
            "quantity_clarification_closure_audit:"
            f"reason={reason};created_turn={pending.created_turn};"
            f"closed_turn={self.turn};measure={pending.measure_key};"
            f"candidate_count={len(pending.candidates)}"
        )
        return closure

    def _resolve_expired_quantity_choice(
        self,
        text: str,
        trace: list[str],
    ) -> Response | None:
        if self.pending_quantity_clarification is not None:
            return None
        normalized = re.sub(r"[\s。.!！?？]+", "", text)
        known_measure_labels = tuple(
            fact.measure_label
            for fact in self.quantitative_facts
            if fact.measure_label
        )
        mentioned_measure_keys = {
            _canonical_quantity_measure_label(label)
            for label in _quantity_measure_labels(
                normalized,
                known_measure_labels,
            )
            if label and label in normalized
        }
        for closure in reversed(self.closed_quantity_clarifications):
            if closure.reason != "expired_by_timeout":
                continue
            if mentioned_measure_keys and mentioned_measure_keys != {
                closure.measure_key
            }:
                continue
            selected_aliases = tuple(
                alias
                for alias in closure.candidates
                if _entity_alias_is_mentioned(
                    normalized,
                    alias,
                    allow_unlisted_left_context=True,
                )
            )
            ordinal_alias = self._quantity_choice_by_ordinal(
                normalized,
                closure.candidates,
            )
            is_choice = (
                ordinal_alias is not None
                and not selected_aliases
            ) or (
                len(selected_aliases) == 1
                and self._is_quantity_choice_utterance(
                    normalized,
                    selected_aliases,
                )
            )
            if not is_choice:
                continue
            trace.append(
                "quantity_clarification_late_choice_rejected:"
                f"created_turn={closure.created_turn};"
                f"closed_turn={closure.closed_turn}"
            )
            return Response(
                Outcome.NEED_INPUT,
                "That clarification has expired. Please ask the quantity question again.",
                missing=("a current quantity clarification",),
                evidence=(
                    f"expired clarification: created turn={closure.created_turn}; "
                    f"closed turn={closure.closed_turn}",
                    f"expiration reason: {closure.reason}",
                ),
            )
        return None

    @staticmethod
    def _is_quantity_choice_utterance(
        text: str,
        selected_aliases: tuple[str, ...],
    ) -> bool:
        if _is_cancellation_utterance(text):
            return False
        for alias in selected_aliases:
            if text == alias or text == f"{alias}的":
                return True
            escaped_alias = re.escape(alias)
            if re.fullmatch(
                rf"(?:我是)?(?:问|指|说)(?:的是)?{escaped_alias}(?:的)?",
                text,
            ) or re.fullmatch(
                rf"(?:是|确认是|对，是){escaped_alias}(?:的)?",
                text,
            ):
                return True
            if re.fullmatch(
                rf"(?:选择|选|就选|用|查|看){escaped_alias}(?:的)?",
                text,
            ):
                return True
        return False

    @staticmethod
    def _quantity_choice_by_ordinal(
        text: str,
        candidates: tuple[str, ...],
    ) -> str | None:
        match = re.fullmatch(
            r"第(?P<ordinal>[一二三四五六七八九十\d]+)"
            r"(?:个|位|项|名|个候选)?",
            text,
        )
        if match is None:
            return None
        token = match.group("ordinal")
        if token.isdigit():
            index = int(token)
        else:
            chinese_values = {
                "一": 1,
                "二": 2,
                "三": 3,
                "四": 4,
                "五": 5,
                "六": 6,
                "七": 7,
                "八": 8,
                "九": 9,
                "十": 10,
            }
            index = chinese_values.get(token, 0)
        if index < 1 or index > len(candidates):
            return None
        return candidates[index - 1]

    def _update_quantity_topic(self, fact: QuantitativeFact) -> None:
        if not fact.aliases or not fact.measure_label:
            return
        self._quantity_topic = QuantityTopicContext(
            entity=fact.aliases[0],
            measure_label=fact.measure_label,
            feature=fact.feature,
            unit=fact.unit,
            source_turn=fact.turn,
            unit_conversions=fact.unit_conversions,
        )

    def _index_quantitative_fact(self, fact: QuantitativeFact) -> None:
        self._quantitative_fact_positions[id(fact)] = len(
            self.quantitative_facts
        )
        for alias in fact.aliases:
            facts = self._facts_by_alias.setdefault(alias, [])
            facts.append(fact)
            node = self._quantitative_alias_trie
            for character in alias:
                child = node.get(character)
                if not isinstance(child, dict):
                    child = {}
                    node[character] = child
                node = child
            node[""] = alias
            key = (
                alias,
                fact.feature,
                _canonical_quantity_measure_label(fact.measure_label)
                if fact.measure_label
                else None,
            )
            previous = self._latest_fact_by_measure.get(key)
            if previous is None or fact.turn >= previous.turn:
                self._latest_fact_by_measure[key] = fact

    def _find_mentioned_aliases(self, text: str) -> set[str]:
        is_request = _is_reference_request_shape(text)
        spans_by_alias: dict[str, tuple[tuple[int, int], ...]] = {}
        for alias in self._facts_by_alias:
            is_mentioned = _entity_alias_is_mentioned(text, alias) or (
                is_request
                and _entity_alias_is_mentioned(
                    text,
                    alias,
                    allow_unlisted_left_context=True,
                )
            )
            if is_mentioned:
                spans_by_alias[alias] = tuple(
                    match.span()
                    for match in re.finditer(re.escape(alias), text)
                )

        mentioned: set[str] = set()
        for alias, spans in spans_by_alias.items():
            has_unembedded_match = any(
                not any(
                    longer_start <= start and end <= longer_end
                    for longer, longer_spans in spans_by_alias.items()
                    if len(longer) > len(alias) and alias in longer
                    for longer_start, longer_end in longer_spans
                )
                for start, end in spans
            )
            if has_unembedded_match:
                mentioned.add(alias)

        aliases_by_context_head: dict[str, set[str]] = {}
        for alias in self._facts_by_alias:
            match = re.fullmatch(
                rf"[{_CJK_CODEPOINT_RANGES}]+?"
                rf"(?:中|内|上|下|里|处)"
                rf"(?P<head>[{_CJK_CODEPOINT_RANGES}]{{2,}})",
                alias,
            )
            if match is not None:
                aliases_by_context_head.setdefault(
                    match.group("head"),
                    set(),
                ).add(alias)
        for head, contextual_aliases in aliases_by_context_head.items():
            if (
                len(contextual_aliases) == 1
                and head not in self._facts_by_alias
                and _entity_alias_is_mentioned(
                    text,
                    head,
                    allow_unlisted_left_context=True,
                )
            ):
                mentioned.update(contextual_aliases)
        return mentioned

    def _process_implicit_quantitative_reference(
        self,
        text: str,
        trace: list[str],
    ) -> Response:
        recent_facts = [
            fact
            for fact in self.quantitative_facts
            if 0 < self.turn - fact.turn <= self.max_reference_age
        ]
        known_labels = tuple(
            fact.measure_label for fact in recent_facts if fact.measure_label
        )
        requested_labels = {
            _canonical_quantity_measure_label(label)
            for label in (*_QUANTITY_MEASURE_LABELS, *known_labels)
            if label
            and label not in _GENERIC_QUANTITY_MEASURE_LABELS
            and label in text
        }
        feature_filter = _reference_feature_filter(text)
        candidates: list[QuantitativeFact] = []
        for fact in recent_facts:
            label_matches = (
                fact.measure_label is not None
                and _canonical_quantity_measure_label(fact.measure_label)
                in requested_labels
            )
            feature_matches = (
                fact.measure_label is None
                and feature_filter is not None
                and fact.feature
                in {
                    feature_filter,
                    "mass"
                    if feature_filter == "dimension:M"
                    else f"dimension:{feature_filter.removeprefix('dimension:')}",
                }
            )
            if requested_labels and not (label_matches or feature_matches):
                continue
            if not requested_labels and feature_filter and not feature_matches:
                continue
            candidates.append(fact)

        if not candidates:
            trace.append("reference_unresolved:no_compatible_prior_quantity")
            return Response(
                Outcome.NEED_INPUT,
                "No recent compatible quantity is bound to the implicit reference; name the entity and measure.",
                missing=("entity and measure",),
                evidence=("implicit reference resolution: no compatible binding",),
            )

        latest_by_binding: dict[
            tuple[str, str, str | None], list[QuantitativeFact]
        ] = {}
        for fact in candidates:
            for alias in fact.aliases:
                key = (
                    alias,
                    fact.feature,
                    _canonical_quantity_measure_label(fact.measure_label)
                    if fact.measure_label
                    else None,
                )
                previous = latest_by_binding.get(key, [])
                if not previous or fact.turn > previous[0].turn:
                    latest_by_binding[key] = [fact]
                elif fact.turn == previous[0].turn:
                    previous.append(fact)

        latest_turn = max(
            fact.turn
            for facts in latest_by_binding.values()
            for fact in facts
        )
        latest_facts = [
            facts[0]
            for facts in latest_by_binding.values()
            if facts[0].turn == latest_turn
        ]
        if any(
            len(facts) > 1 and facts[0].turn == latest_turn
            for facts in latest_by_binding.values()
        ):
            trace.append("reference_ambiguous:implicit_same_turn_conflict")
            return Response(
                Outcome.NEED_INPUT,
                "The latest implicit reference contains conflicting values; name the entity and value to use.",
                missing=("unambiguous latest value",),
                evidence=("implicit reference resolution: conflicting same-turn values",),
            )

        aliases = {
            alias
            for fact in latest_facts
            for alias in fact.aliases
        }
        is_plural = any(
            cue in text
            for cue in (
                "它们",
                "它俩",
                "这些",
                "上述",
                "前述",
            )
        )
        is_aggregate = _has_reference_aggregate_cue(text)
        if is_plural and is_aggregate:
            aggregate_facts = [
                fact for fact in latest_facts if fact.turn == latest_turn
            ]
            if (
                len(aliases) < 2
                or len({fact.feature for fact in aggregate_facts}) != 1
            ):
                trace.append("reference_ambiguous:implicit_aggregate_sources")
                return Response(
                    Outcome.NEED_INPUT,
                    "The implicit aggregate does not identify multiple compatible sources; name each entity.",
                    missing=("explicit compatible source entities",),
                    evidence=("implicit aggregate resolution: source set is ambiguous",),
                )
            target_unit = aggregate_facts[0].unit
            total = Decimal("0")
            evidence = ["implicit aggregate: most recent shared source turn"]
            for fact in aggregate_facts:
                declarations = fact.unit_conversions
                factor, source, error, conversion_evidence = (
                    _conversion_resolution(
                        fact.unit,
                        target_unit,
                        declarations,
                    )
                )
                if error is not None or factor is None:
                    trace.append("reference_aggregate_unit_incompatibility")
                    return Response(
                        Outcome.NEED_INPUT,
                        "The implicitly referenced source units cannot be combined; name the sources and provide a conversion.",
                        missing=("compatible source units",),
                        evidence=(error or "conversion unavailable",),
                    )
                normalized = fact.value * factor
                total += normalized
                alias = fact.aliases[0]
                trace.append(
                    f"reference_bind:{alias};source_turn={fact.turn};"
                    f"slot={fact.slot_id};implicit=true;"
                    f"normalized={normalized} {target_unit}"
                )
                evidence.append(
                    f"reference binding: {alias}; source turn={fact.turn}; "
                    f"slot={fact.slot_id}"
                )
                if source != "identity":
                    evidence.append(
                        f"reference normalization: {fact.value} {fact.unit} -> "
                        f"{normalized} {target_unit}; "
                        f"{conversion_evidence or ''}"
                    )
            trace.append("reference_aggregate_answer")
            return Response(
                Outcome.ANSWERED,
                f"合计={format(total.normalize(), 'f')} {target_unit}".strip(),
                evidence=tuple(evidence),
            )

        if is_plural or len(latest_facts) != 1 or len(aliases) != 1:
            trace.append("reference_ambiguous:implicit_candidates")
            return Response(
                Outcome.NEED_INPUT,
                "The implicit reference has multiple recent entity or measure bindings; name the intended entity.",
                missing=("unambiguous entity and measure",),
                evidence=tuple(
                    f"reference candidate: {fact.aliases[0]}"
                    for fact in latest_facts
                    if fact.aliases
                ),
            )

        selected = latest_facts[0]
        alias = selected.aliases[0]
        trace.append(
            f"reference_bind:{alias};source_turn={selected.turn};"
            f"slot={selected.slot_id};implicit=true"
        )
        return Response(
            Outcome.ANSWERED,
            f"{format(selected.value.normalize(), 'f')} {selected.unit}".strip(),
            evidence=(
                f"reference binding: {alias}; source turn={selected.turn}; "
                f"slot={selected.slot_id}; implicit reference",
                f"measure: {selected.measure_label or ''}",
            ),
        )

    def _process_omitted_entity_measure_reference(
        self,
        text: str,
        trace: list[str],
    ) -> Response | None:
        if any(cue in text for cue in ("它", "此", "该", "那", "这", "上述", "前述")):
            return None
        known_labels = tuple(
            fact.measure_label
            for fact in self.quantitative_facts
            if fact.measure_label
        )
        requested_labels = {
            _canonical_quantity_measure_label(label)
            for label in _quantity_measure_labels(text, known_labels)
            if label
            and label not in _GENERIC_QUANTITY_MEASURE_LABELS
            and label in text
        }
        if not requested_labels:
            return None
        text_labels = [
            label
            for label in _quantity_measure_labels(text, known_labels)
            if label and label in text
        ]
        measure_start = min(text.find(label) for label in text_labels)
        request_prefix = text[:measure_start]
        request_prefix = re.sub(
            r"^(?:请问|麻烦|请|帮我|查询|查阅|调取|读取|报告|回报|告诉我|"
            r"测一下|查一下|看一下|的|关于|至于|当前|现在|该)?",
            "",
            request_prefix,
        )
        if request_prefix.strip(" \t：:,，"):
            return None

        latest_by_binding: dict[
            tuple[str, str, str | None], list[QuantitativeFact]
        ] = {}
        feature_filter = _reference_feature_filter(text)
        for fact in self.quantitative_facts:
            measure = (
                _canonical_quantity_measure_label(fact.measure_label)
                if fact.measure_label
                else None
            )
            if measure not in requested_labels:
                continue
            if feature_filter is not None and fact.feature not in {
                feature_filter,
                "mass"
                if feature_filter == "dimension:M"
                else f"dimension:{feature_filter.removeprefix('dimension:')}",
            }:
                continue
            for alias in fact.aliases:
                key = (alias, fact.feature, measure)
                previous = latest_by_binding.get(key, [])
                if not previous or fact.turn > previous[0].turn:
                    latest_by_binding[key] = [fact]
                elif fact.turn == previous[0].turn:
                    previous.append(fact)

        candidates = [
            fact
            for facts in latest_by_binding.values()
            for fact in facts
        ]
        if not candidates:
            return None
        candidate_entities = {
            alias for alias, _, _ in latest_by_binding
        }
        if len(candidate_entities) != 1 or len(candidates) != 1:
            trace.append("reference_ambiguous:omitted_entity_measure")
            if len(requested_labels) == 1 and len(candidate_entities) > 1:
                measure_key = next(iter(requested_labels))
                if self.pending_quantity_clarification is not None:
                    self._close_pending_quantity_clarification(
                        "replaced_by_clarification",
                        trace,
                    )
                self.pending_quantity_clarification = (
                    PendingQuantityClarification(
                        question=text,
                        measure_key=measure_key,
                        candidates=tuple(sorted(candidate_entities)),
                        created_turn=self.turn,
                    )
                )
                trace.append(
                    "quantity_clarification_opened:"
                    f"turn={self.turn};measure={measure_key};"
                    f"candidate_count={len(candidate_entities)}"
                )
            ordered_candidates = tuple(sorted(candidate_entities))
            if len(ordered_candidates) > 1:
                candidate_options = "; ".join(
                    f"{index}. {alias}"
                    for index, alias in enumerate(
                        ordered_candidates,
                        start=1,
                    )
                )
                clarification_message = (
                    "The omitted entity has multiple compatible quantity "
                    f"bindings. Candidates in order: {candidate_options}. "
                    "Choose one by name or number."
                )
            else:
                clarification_message = (
                    "The omitted entity has multiple compatible quantity "
                    "bindings; name the intended entity."
                )
            return Response(
                Outcome.NEED_INPUT,
                clarification_message,
                missing=("unambiguous entity",),
                evidence=tuple(
                    f"reference candidate: {alias}"
                    for alias in ordered_candidates
                ),
            )

        selected = candidates[0]
        topic = self._quantity_topic
        if topic is None or selected.aliases[0] != topic.entity:
            trace.append("reference_unresolved:omitted_entity_outside_current_topic")
            return Response(
                Outcome.NEED_INPUT,
                "The current topic does not bind this measure; name the entity.",
                missing=("entity",),
                evidence=("omitted-entity resolution: no current-topic binding",),
            )

        trace.append(
            f"reference_bind:{selected.aliases[0]};source_turn={selected.turn};"
            f"slot={selected.slot_id};implicit=true;topic=true"
        )
        return Response(
            Outcome.ANSWERED,
            f"{format(selected.value.normalize(), 'f')} {selected.unit}".strip(),
            evidence=(
                f"reference binding: {selected.aliases[0]}; "
                f"source turn={selected.turn}; slot={selected.slot_id}; "
                "current topic",
                f"measure: {selected.measure_label or ''}",
            ),
        )

    def _process_quantitative_reference(
        self,
        text: str,
        trace: list[str],
        current_conversions: tuple[UnitConversionDeclaration, ...] = (),
    ) -> Response | None:
        matched_aliases = self._find_mentioned_aliases(text)
        known_measure_labels = tuple(
            fact.measure_label
            for fact in self.quantitative_facts
            if fact.measure_label
        )
        if not _is_quantitative_reference_request(text, known_measure_labels):
            return None

        is_aggregate = _has_reference_aggregate_cue(text)
        if not matched_aliases:
            if not is_aggregate:
                omitted_entity_response = (
                    self._process_omitted_entity_measure_reference(
                        text,
                        trace,
                    )
                )
                if omitted_entity_response is not None:
                    return omitted_entity_response
            if _is_implicit_quantitative_reference(text, known_measure_labels):
                return self._process_implicit_quantitative_reference(
                    text,
                    trace,
                )
            if re.search(r"那|该|此|它", text):
                trace.append("reference_unresolved:no_prior_entity_match")
                return Response(
                    Outcome.NEED_INPUT,
                    "No prior quantity is bound to the referenced entity; identify it or provide its value.",
                    missing=("entity or quantity",),
                    evidence=("reference resolution: no matching prior entity",),
                )
            if not self._is_metric_query(text) or re.search(
                r"此前|之前|前面|上次|前文",
                text,
            ):
                trace.append("reference_unresolved:no_prior_quantity_match")
                return Response(
                    Outcome.NEED_INPUT,
                    "No prior quantity matches this request; identify a source entity or provide the value.",
                    missing=("entity or quantity",),
                    evidence=("quantity resolution: no matching prior fact",),
                )
            return None

        explicit_entities = _explicit_aggregate_entities(text)
        if is_aggregate and len(explicit_entities) < 2:
            measure_positions = tuple(
                re.finditer(
                    _quantity_measure_pattern(text, known_measure_labels),
                    text,
                )
            )
            entity_scope = (
                text[: measure_positions[-1].start()]
                if measure_positions
                else ""
            )
            if re.search(r"以及|和|与|及|、|[,，]", entity_scope):
                trace.append(
                    "reference_unresolved:aggregate_operand_list_unresolved"
                )
                return Response(
                    Outcome.NEED_INPUT,
                    "The aggregate source list could not be resolved completely; name each source entity.",
                    missing=("explicit source entities",),
                    evidence=(
                        "aggregate completeness: coordinated source list did not yield two canonical entities",
                    ),
                )
        missing_aggregate_entities = set(explicit_entities) - matched_aliases
        if (
            is_aggregate
            and len(explicit_entities) > 1
            and missing_aggregate_entities
        ):
            trace.append(
                "reference_unresolved:missing_aggregate_entity_memory"
            )
            return Response(
                Outcome.NEED_INPUT,
                "Every named source in this aggregate needs a remembered quantity; provide the missing source quantity.",
                missing=("quantity for each named entity",),
                evidence=(
                    "reference resolution: at least one named aggregate source has no matching prior entity",
                ),
            )

        aliases_by_length = sorted(
            matched_aliases,
            key=lambda alias: (-len(alias), alias),
        )
        matching_facts: dict[int, QuantitativeFact] = {}
        for alias in aliases_by_length:
            for fact in self._facts_by_alias.get(alias, ()):
                matching_facts[id(fact)] = fact
        candidate_facts = sorted(
            matching_facts.values(),
            key=lambda fact: self._quantitative_fact_positions[id(fact)],
        )
        requested_measure_labels = {
            _canonical_quantity_measure_label(label)
            for label in _quantity_measure_labels(text, known_measure_labels)
            if label and label not in _GENERIC_QUANTITY_MEASURE_LABELS
            if label in text
        }
        matched_measure_labels = {
            fact.measure_label
            for fact in candidate_facts
            if fact.measure_label
            and _canonical_quantity_measure_label(fact.measure_label)
            in requested_measure_labels
            and any(alias in fact.aliases for alias in matched_aliases)
        }
        feature_filter = _reference_feature_filter(text)

        latest_by_reference: dict[
            tuple[str, str, str | None], QuantitativeFact
        ] = {}
        history_by_reference: dict[
            tuple[str, str, str | None], list[QuantitativeFact]
        ] = {}
        fact_reference: dict[tuple[int, str], str] = {}
        matched_history: list[tuple[str, QuantitativeFact]] = []
        is_change_query = _is_change_quantity_reference(text)
        for fact in candidate_facts:
            matching = next(
                (
                    alias
                    for alias in aliases_by_length
                    if alias in fact.aliases
                ),
                None,
            )
            if matching is None:
                continue
            if requested_measure_labels:
                label_matches = (
                    fact.measure_label is not None
                    and _canonical_quantity_measure_label(fact.measure_label)
                    in requested_measure_labels
                )
                feature_matches = (
                    fact.measure_label is None
                    and feature_filter is not None
                    and fact.feature
                    in {
                        feature_filter,
                        "mass"
                        if feature_filter == "dimension:M"
                        else f"dimension:{feature_filter.removeprefix('dimension:')}",
                    }
                )
                if not (label_matches or feature_matches):
                    continue
            elif matched_measure_labels and fact.measure_label not in matched_measure_labels:
                continue
            if feature_filter is not None and fact.feature not in {
                feature_filter,
                "mass"
                if feature_filter == "dimension:M"
                else f"dimension:{feature_filter.removeprefix('dimension:')}",
            }:
                continue
            key = (
                matching,
                fact.feature,
                _canonical_quantity_measure_label(fact.measure_label)
                if fact.measure_label
                else None,
            )
            matched_history.append((matching, fact))
            history_by_reference.setdefault(key, []).append(fact)
            current = latest_by_reference.get(key)
            if current is None or fact.turn > current.turn:
                latest_by_reference[key] = fact
        for matching, fact in matched_history:
            latest = latest_by_reference[
                (
                    matching,
                    fact.feature,
                    _canonical_quantity_measure_label(fact.measure_label)
                    if fact.measure_label
                    else None,
                )
            ]
            if fact.turn < latest.turn and not is_change_query:
                trace.append(
                    f"reference_superseded_excluded:alias={matching};"
                    f"source_turn={fact.turn};latest_turn={latest.turn};"
                    f"feature={fact.feature};"
                    f"measure_label={fact.measure_label or ''}"
                )
        for matching, fact in matched_history:
            fact_reference[(fact.turn, fact.slot_id)] = matching

        facts_by_feature: dict[str, list[QuantitativeFact]] = {}
        for fact in latest_by_reference.values():
            facts_by_feature.setdefault(fact.feature, []).append(fact)
        if not facts_by_feature:
            trace.append("reference_unresolved:no_compatible_prior_quantity")
            return Response(
                Outcome.NEED_INPUT,
                "The referenced entity has no compatible prior quantity; provide its value.",
                missing=("quantity",),
                evidence=("reference resolution: no compatible quantity",),
            )
        if is_aggregate and len(explicit_entities) > 1:
            entity_coverage_by_feature: dict[str, set[str]] = {}
            for alias, fact_feature, _ in latest_by_reference:
                entity_coverage_by_feature.setdefault(
                    fact_feature,
                    set(),
                ).add(alias)
            requested_entities = set(explicit_entities)
            if not any(
                requested_entities.issubset(covered)
                for covered in entity_coverage_by_feature.values()
            ):
                trace.append(
                    "reference_unresolved:missing_aggregate_entity_quantity"
                )
                return Response(
                    Outcome.NEED_INPUT,
                    "Every named source in this aggregate needs a compatible remembered quantity; provide the missing source quantity.",
                    missing=("compatible quantity for each named entity",),
                    evidence=(
                        "reference resolution: at least one named aggregate source has no compatible prior quantity",
                    ),
                )
        if len(facts_by_feature) > 1:
            trace.append("reference_ambiguous:multiple_quantity_features")
            return Response(
                Outcome.NEED_INPUT,
                "The referenced entity has multiple prior quantity types; specify which one.",
                missing=("quantity type",),
                evidence=tuple(
                    f"available feature: {feature}"
                    for feature in sorted(facts_by_feature)
                ),
            )

        feature, facts = next(iter(facts_by_feature.items()))
        if is_aggregate and len(explicit_entities) > 1:
            facts_by_alias: dict[str, QuantitativeFact] = {}
            for requested_alias in explicit_entities:
                matching_facts_for_alias = [
                    fact
                    for (alias, fact_feature, _), fact
                    in latest_by_reference.items()
                    if alias == requested_alias and fact_feature == feature
                ]
                if len(matching_facts_for_alias) != 1:
                    trace.append(
                        "reference_unresolved:incomplete_aggregate_bindings"
                    )
                    return Response(
                        Outcome.NEED_INPUT,
                        "Every named aggregate source must have exactly one compatible entity and measure binding.",
                        missing=("one compatible quantity binding per named entity",),
                        evidence=(
                            "aggregate completeness: exact source binding is missing or ambiguous",
                        ),
                    )
                facts_by_alias[requested_alias] = matching_facts_for_alias[0]
            canonical_measures = {
                _canonical_quantity_measure_label(fact.measure_label)
                if fact.measure_label
                else None
                for fact in facts_by_alias.values()
            }
            if len(canonical_measures) != 1:
                trace.append(
                    "reference_unresolved:aggregate_measure_mismatch"
                )
                return Response(
                    Outcome.NEED_INPUT,
                    "Named aggregate sources do not share one compatible measure.",
                    missing=("matching measure for each named entity",),
                    evidence=(
                        "aggregate completeness: measure keys differ across sources",
                    ),
                )
            facts = [facts_by_alias[alias] for alias in explicit_entities]
        if len(facts) > 1 and not is_aggregate:
            trace.append("reference_ambiguous:multiple_entities")
            return Response(
                Outcome.NEED_INPUT,
                "The request references multiple entities; clarify whether to combine them.",
                missing=("aggregation intent",),
                evidence=tuple(
                    f"reference candidate: {fact.aliases[0]}"
                    for fact in facts
                ),
            )
        if not is_aggregate:
            selected = max(facts, key=lambda fact: fact.turn)
            alias = fact_reference[(selected.turn, selected.slot_id)]
            if is_change_query:
                history = history_by_reference[
                    (
                        alias,
                        selected.feature,
                        _canonical_quantity_measure_label(selected.measure_label)
                        if selected.measure_label
                        else None,
                    )
                ]
                history.sort(key=lambda fact: fact.turn)
                if len(history) < 2:
                    trace.append(
                        "reference_change_unresolved:insufficient_history"
                    )
                    return Response(
                        Outcome.NEED_INPUT,
                        "A prior value for this measure is needed to calculate its change.",
                        missing=("earlier quantity",),
                        evidence=(
                            f"reference change: only one value is known for {alias}",
                        ),
                    )
                if not any(
                    fact.timepoint_rank is not None or fact.explicit_update
                    for fact in history[1:]
                ):
                    trace.append(
                        "reference_change_unresolved:non_temporal_observations"
                    )
                    return Response(
                        Outcome.NEED_INPUT,
                        "Repeated quantity statements do not establish an ordered measurement series; provide explicit earlier and later timepoints.",
                        missing=("ordered time-series measurements",),
                        evidence=(
                            f"reference change: no distinct temporal measurements for {alias}",
                        ),
                    )
                if not selected.measure_label or any(
                    fact.measure_label != selected.measure_label
                    or fact.feature != selected.feature
                    or alias not in fact.aliases
                    for fact in history
                ):
                    trace.append(
                        "reference_change_unresolved:measure_not_identified"
                    )
                    return Response(
                        Outcome.NEED_INPUT,
                        "The prior values do not identify one consistent measure; provide a named measure and its time-series values.",
                        missing=("consistent measure",),
                        evidence=(
                            f"reference change: no stable measure label for {alias}",
                        ),
                    )
                if any(
                    current.turn <= previous.turn
                    or current.supersedes_turn != previous.turn
                    or (
                        current.timepoint_rank is not None
                        and previous.timepoint_rank is not None
                        and current.timepoint_rank <= previous.timepoint_rank
                    )
                    or (
                        current.timepoint_rank is None
                        or previous.timepoint_rank is None
                    )
                    and not current.explicit_update
                    for previous, current in zip(
                        history, history[1:]
                    )
                ):
                    trace.append(
                        "reference_change_unresolved:invalid_history"
                    )
                    return Response(
                        Outcome.NEED_INPUT,
                        "The prior values do not form an ordered, superseding time series; provide valid earlier and later measurements.",
                        missing=("ordered time-series measurements",),
                        evidence=(
                            f"reference change: invalid supersession chain for {alias}",
                        ),
                    )
                previous, latest = history[-2:]
                conversion_declarations = (
                    current_conversions
                    or latest.unit_conversions
                    or previous.unit_conversions
                )
                factor, source, error, conversion_evidence = (
                    _conversion_resolution(
                        previous.unit,
                        latest.unit,
                        conversion_declarations,
                    )
                )
                if error is not None or factor is None:
                    trace.append("reference_change_unit_incompatibility")
                    return Response(
                        Outcome.NEED_INPUT,
                        "The prior values cannot be compared with an available unit conversion.",
                        missing=("compatible unit conversion",),
                        evidence=(error or "conversion unavailable",),
                    )
                normalized_previous = previous.value * factor
                change = abs(latest.value - normalized_previous)
                trace.extend(
                    (
                        f"reference_bind:{alias};source_turn={previous.turn};"
                        f"slot={previous.slot_id};"
                        f"normalized={normalized_previous} {latest.unit};"
                        "role=change_from",
                        f"reference_bind:{alias};source_turn={latest.turn};"
                        f"slot={latest.slot_id};"
                        f"normalized={latest.value} {latest.unit};"
                        "role=change_to",
                        f"reference_change_calculated:from_turn={previous.turn};"
                        f"to_turn={latest.turn};value={change} {latest.unit}",
                    )
                )
                evidence = [
                    f"reference change: {alias}; from turn {previous.turn} "
                    f"({previous.value} {previous.unit}) to turn {latest.turn} "
                    f"({latest.value} {latest.unit})"
                ]
                if source != "identity":
                    evidence.append(
                        f"reference normalization: {previous.value} "
                        f"{previous.unit} -> {normalized_previous} "
                        f"{latest.unit}; factor={factor}; source={source}; "
                        f"{conversion_evidence or ''}"
                    )
                return Response(
                    Outcome.ANSWERED,
                    f"变化幅度={format(change.normalize(), 'f')} {latest.unit}".strip(),
                    evidence=tuple(evidence),
                )
            trace.append(
                f"reference_bind:{alias};source_turn={selected.turn};"
                f"slot={selected.slot_id}"
            )
            evidence = [
                f"reference binding: {alias}; source turn={selected.turn}; "
                f"slot={selected.slot_id}; measure={selected.measure_label or ''}; "
                f"source text={selected.source_text}"
            ]
            if selected.supersedes_turn is not None:
                evidence.append(
                    f"updated value supersedes turn {selected.supersedes_turn}"
                )
            return Response(
                Outcome.ANSWERED,
                f"{format(selected.value.normalize(), 'f')} {selected.unit}".strip(),
                evidence=tuple(evidence),
            )

        target_unit = facts[0].unit
        total = Decimal("0")
        evidence = [f"reference aggregate feature: {feature}"]
        for fact in facts:
            current_unit_declarations = tuple(
                declaration
                for declaration in current_conversions
                if {
                    declaration.source_unit,
                    declaration.target_unit,
                }
                == {fact.unit, target_unit}
            )
            conversion_declarations = (
                current_unit_declarations
                if current_unit_declarations
                else fact.unit_conversions
            )
            factor, source, error, conversion_evidence = _conversion_resolution(
                fact.unit,
                target_unit,
                conversion_declarations,
            )
            if error is not None or factor is None:
                trace.append("reference_aggregate_unit_incompatibility")
                return Response(
                    Outcome.NEED_INPUT,
                    "Prior quantities cannot be combined with an available unit conversion.",
                    missing=("compatible unit conversion",),
                    evidence=(error or "conversion unavailable",),
                )
            normalized = fact.value * factor
            total += normalized
            alias = fact_reference[(fact.turn, fact.slot_id)]
            trace.append(
                f"reference_bind:{alias};source_turn={fact.turn};"
                f"slot={fact.slot_id};"
                f"measure={_canonical_quantity_measure_label(fact.measure_label) if fact.measure_label else ''};"
                f"normalized={normalized} {target_unit}"
            )
            evidence.append(
                f"reference binding: {alias}; source turn={fact.turn}; "
                f"slot={fact.slot_id}; value={fact.value} {fact.unit}"
            )
            if source != "identity":
                evidence.append(
                    f"reference normalization: {fact.value} {fact.unit} -> "
                    f"{normalized} {target_unit}; factor={factor}; "
                    f"source={source}; {conversion_evidence or ''}"
                )
        trace.append("reference_aggregate_answer")
        return Response(
            Outcome.ANSWERED,
            f"合计={format(total.normalize(), 'f')} {target_unit}".strip(),
            evidence=tuple(evidence),
        )

    def _process_seed_relation(
        self,
        text: str,
        trace: list[str],
        assertions: tuple[SemanticAssertion, ...] = (),
    ) -> Response | None:
        if any(isinstance(item, QuantitySumAssertion) for item in assertions):
            trace.append("seed_rule_bypassed:semantic_sum")
            return None
        if "physics.force" in self.pending and self.active_topic == "physics.force":
            return None
        if self._contains_unsupported_negation(text):
            return None
        target_matches = tuple(_SEED_TARGET_PATTERN.finditer(text))
        if not target_matches:
            return None
        target_label = target_matches[-1].group(0)
        target_slot = _SEED_TARGET_ALIASES[target_label]
        extracted = _extract_seed_values(text)
        if target_label == "多远" and not any(
            slot in extracted for slot in ("speed", "distance", "time")
        ):
            return None
        rules = tuple(
            rule
            for rule in self.shared.seed_library.seed_relation_rules
            if target_slot in rule.slots
        )
        if not rules:
            return None

        candidates: list[tuple[SeedRelationRule, dict[str, Decimal], int]] = []
        for rule in rules:
            values = dict(extracted)
            if rule.canonical_id == "pressure":
                if "pressure_force" not in values and "force" in values:
                    values["pressure_force"] = values["force"]
            elif "force" not in values and "pressure_force" in values:
                values["force"] = values["pressure_force"]
            known_inputs = sum(
                slot in values for slot in rule.slots if slot != target_slot
            )
            candidates.append((rule, values, known_inputs))

        best_score = max(candidate[2] for candidate in candidates)
        best = [candidate for candidate in candidates if candidate[2] == best_score]
        solvable = [
            (rule, values, result)
            for rule, values, score in best
            if score == 2
            and (result := rule.solve(target_slot, values)) is not None
        ]
        if target_slot == "force" and not solvable:
            return None
        if solvable:
            distinct_answers = {result for _, _, result in solvable}
            if len(distinct_answers) > 1:
                trace.extend(
                    (
                        "seed_rule_dispatch",
                        "seed_rule_candidates:"
                        + ",".join(
                            sorted(rule.canonical_id for rule, _, _ in solvable)
                        ),
                        "seed_rule_solve",
                    )
                )
                return Response(
                    Outcome.NEED_INPUT,
                    f"Ambiguous relations can determine {target_label}; clarify the intended relation.",
                    missing=("relation",),
                    evidence=tuple(rule.canonical_id for rule, _, _ in solvable),
                )
            selected = next(
                (
                    match
                    for match in solvable
                    if match[0].output_slot == target_slot
                ),
                solvable[0],
            )
            rule, _, result = selected
            trace.extend(
                (
                    "seed_rule_dispatch",
                    f"seed_rule_dispatch:{rule.canonical_id}",
                    "seed_rule_solve",
                )
            )
            label, unit = _SEED_SLOT_LABELS[target_slot]
            rendered = "0" if not result else format(result.normalize(), "f")
            return Response(
                Outcome.ANSWERED,
                f"{label}={rendered} {unit}",
                evidence=(
                    f"seed rule: {rule.canonical_id}",
                    f"derived by {rule.formula}",
                ),
            )

        selected_rule, selected_values, score = max(
            best,
            key=lambda candidate: (
                candidate[0].output_slot == target_slot,
                candidate[0].canonical_id,
            ),
        )
        trace.extend(
            (
                "seed_rule_dispatch",
                f"seed_rule_dispatch:{selected_rule.canonical_id}",
                "seed_rule_solve",
            )
        )
        if score == 2:
            return Response(
                Outcome.NO_EVIDENCE,
                f"{target_label} cannot be determined because the relation has a zero divisor.",
                evidence=(f"seed rule: {selected_rule.canonical_id}",),
            )
        required = tuple(
            slot
            for slot in selected_rule.slots
            if slot != target_slot and slot not in selected_values
        )
        missing_labels = tuple(_SEED_SLOT_LABELS[slot][0] for slot in required)
        target_name = _SEED_SLOT_LABELS[target_slot][0]
        return Response(
            Outcome.NEED_INPUT,
            (
                f"To calculate {target_name}, provide: "
                + ", ".join(missing_labels)
                + "."
            ),
            evidence=(f"seed rule: {selected_rule.canonical_id}",),
            missing=missing_labels,
        )

    def _process_physics(
        self,
        raw: str,
        normalized: str,
        assertions: tuple[SemanticAssertion, ...] = (),
        trace: list[str] | None = None,
    ) -> Response | None:
        pending = self.pending.get("physics.force")
        complete_new_force = (
            ("求合力" in normalized or "合力" in normalized)
            and _MASS_PATTERN.search(normalized) is not None
            and _ACCEL_PATTERN.search(normalized) is not None
        )
        if (
            pending
            and self.active_topic == "physics.force"
            and not assertions
            and not complete_new_force
        ):
            acceleration = _ACCEL_PATTERN.search(normalized)
            mass = _MASS_PATTERN.search(normalized)
            if acceleration or mass:
                if mass:
                    pending.bound["mass"] = mass.group(1)
                if acceleration:
                    pending.bound["acceleration"] = acceleration.group(1)
                result = self._answer_force_if_complete(pending)
                if result.outcome is Outcome.ANSWERED:
                    del self.pending[pending.topic]
                return result

        if "求合力" not in normalized and "合力" not in normalized:
            return None
        if complete_new_force:
            if trace is not None:
                trace.append("physics_force_new_intent")
        self.active_topic = "physics.force"
        if _VELOCITY_PATTERN.search(normalized):
            return Response(
                Outcome.NO_EVIDENCE,
                "The request contains an unsupported distractor; no force was calculated.",
            )
        if self._contains_unsupported_negation(normalized):
            return Response(
                Outcome.NO_EVIDENCE,
                "The full input was rejected; no partial physics parse was committed.",
            )
        mass = _MASS_PATTERN.search(normalized)
        acceleration = _ACCEL_PATTERN.search(normalized)
        bound: dict[str, str] = {}
        if mass:
            bound["mass"] = mass.group(1)
        if acceleration:
            bound["acceleration"] = acceleration.group(1)
        missing = tuple(
            slot for slot in ("mass", "acceleration") if slot not in bound
        )
        pending = Pending("physics.force", raw, bound, missing)
        if missing:
            self.pending[pending.topic] = pending
            return Response(
                Outcome.NEED_INPUT,
                "To calculate force, provide: " + ", ".join(missing) + ".",
                evidence=tuple(f"explicit {key}={value}" for key, value in bound.items()),
                missing=missing,
            )
        return self._answer_force_if_complete(pending)

    @staticmethod
    def _answer_force_if_complete(pending: Pending) -> Response:
        missing = tuple(
            slot for slot in ("mass", "acceleration") if slot not in pending.bound
        )
        pending.missing = missing
        if missing:
            return Response(
                Outcome.NEED_INPUT,
                "To calculate force, provide: " + ", ".join(missing) + ".",
                evidence=tuple(
                    f"explicit {key}={value}" for key, value in pending.bound.items()
                ),
                missing=missing,
            )
        mass = Decimal(pending.bound["mass"])
        acceleration = Decimal(pending.bound["acceleration"])
        force = mass * acceleration
        if not force:
            rendered = "0"
        else:
            rendered = format(force.normalize(), "f")
        return Response(
            Outcome.ANSWERED,
            f"合力={rendered} N",
            evidence=(
                f"mass={pending.bound['mass']} kg",
                f"acceleration={pending.bound['acceleration']} m/s^2",
                "derived by F=m*a",
            ),
        )

    def shared_shadow_record(self, text: str, failure_point: str) -> None:
        self.shared.shadow.record(text, failure_point)

    def _mention(self, entity: str, domain: str) -> None:
        self.references.append(Reference(entity, self.turn, domain))

    @staticmethod
    def _find_site(text: str) -> str | None:
        match = _SITE_PATTERN.search(text)
        return _SITE_ALIASES[match.group(0)] if match else None

    @staticmethod
    def _find_bare_site(text: str) -> str | None:
        match = re.fullmatch(r"\s*([一二三四1-4])(?:号)?\s*", text)
        if match is None:
            return None
        number = match.group(1)
        canonical = {"一": "一号棚", "二": "二号棚", "三": "三号棚", "四": "四号棚"}
        return canonical.get(number, f"{number}号棚")

    @staticmethod
    def _is_metric_query(text: str) -> bool:
        return "湿度" in text or "温度" in text

    @staticmethod
    def _is_weather_query(text: str) -> bool:
        return "天气" in text and ("今天" in text or "怎么样" in text or "如何" in text)

    @staticmethod
    def _is_implicit_reference(text: str) -> bool:
        return ("它" in text or "那个棚" in text) and (
            "怎么样" in text or "湿度" in text or "温度" in text
        )

    @staticmethod
    def _is_compound_action(text: str) -> bool:
        return ("下雨" in text and "关" in text) or (
            text.count("，") + text.count(",") > 0
            and "再" in text
            and "关" in text
        )

    @staticmethod
    def _contains_unsupported_negation(text: str) -> bool:
        return "不是" in text or "不等于" in text

    @staticmethod
    def _unsafe_prefix(text: str) -> bool:
        left, separator, _ = text.partition("：")
        if not separator:
            left, separator, _ = text.partition(":")
        return bool(separator and any(token in left for token in _NEGATION_WORDS))

    @staticmethod
    def _strip_safe_prefix(text: str) -> str:
        for prefix in _SAFE_PREFIXES:
            for separator in (":", "："):
                marker = prefix + separator
                if text.startswith(marker):
                    return text[len(marker) :].strip()
        return text

    def _finish(self, response: Response, trace: list[str]) -> Response:
        trace.extend(("manager_policy", "data_output"))
        self.last_trace = tuple(trace)
        if self._active_input_text:
            identity_text = _duplicate_input_identity(self._active_input_text)
            identity = sha256(identity_text.encode("utf-8")).hexdigest()
            result_match = re.search(
                r"(?:=|：|:)\s*([+-]?\d+(?:\.\d+)?)\s*([^\s,;（）()]+)?",
                response.message,
            )
            if result_match is None:
                result_match = re.fullmatch(
                    r"\s*([+-]?\d+(?:\.\d+)?)\s*([^\s,;（）()]+)?\s*",
                    response.message,
                )
            value = result_match.group(1) if result_match is not None else None
            unit = result_match.group(2) if result_match is not None else None
            direction = next(
                (
                    cue
                    for cue in (
                        "增加幅度",
                        "减少幅度",
                        "变化幅度",
                        "差值",
                        "比例",
                        "合计",
                    )
                    if cue in response.message
                ),
                None,
            )
            behavior = (
                "answered"
                if response.outcome is Outcome.ANSWERED
                else "clarification"
                if response.outcome is Outcome.NEED_INPUT
                else "declined"
            )
            self.shared.input_consistency_observations.append(
                InputConsistencyObservation(
                    input_identity=identity,
                    phase=self.phase,
                    status=response.outcome.value,
                    value=value,
                    unit=unit,
                    direction=direction,
                    behavior=behavior,
                    message=response.message,
                    legitimately_updated=any(
                        cue in self._active_input_text
                        for cue in _QUANTITY_UPDATE_CUES
                    )
                    or any(
                        evidence.startswith("updated value supersedes turn ")
                        for evidence in response.evidence
                    ),
                )
            )
        return response
