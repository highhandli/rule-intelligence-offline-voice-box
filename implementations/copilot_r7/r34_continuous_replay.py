from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import replace
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

from rule_core import (
    ConversationSession,
    InputSemanticParser,
    Outcome,
    SharedMemory,
    _abstract_unit_feature,
    _canonical_quantity_measure_label,
)


ROOT = Path(__file__).resolve().parent
R33_CORPUS = ROOT / "r33_holdout_corpus_5000.json"
AUTHORED_STREAM = ROOT / "r34_authored_surface_stream.json"
OUTPUT_ROOT = ROOT / "evidence" / "r34_copilot_continuous_replay"
BEFORE_RUN_ID = "r34-cs-copilot-021-final-v2"
R33_CORPUS_SHA256 = "6b9b3ea579ced2562bdd0907a87bd6e4b074509c7838225c0fecec1fe381ae02"
ANSWER_PATTERN = re.compile(
    r"(?P<value>[+-]?\d+(?:\.\d+)?)\s*(?P<unit>[^\d=]*)$"
)
SOURCE_TURN_PATTERN = re.compile(r"(?:source_turn|from_turn|to_turn)=(\d+)")
DIAGNOSTIC_PREFIXES = (
    "reference_",
    "semantic_binding_",
    "semantic_difference_",
    "semantic_difference_declined:",
    "semantic_reference_",
    "quantity_fact_recorded:",
    "quantity_fact_skipped:",
    "multi_sum_part_whole_conflict_gate",
    "part_whole_relationship_conflict_gate",
    "premise_truth_report",
    "contradiction_detection",
    "change_final_value_answer",
    "change_sequence_answer",
    "semantic_change_sequence_",
    "comparison_difference_answer",
    "change_magnitude_answer",
    "semantic_sum_answer",
    "semantic_ratio_answer",
    "semantic_part_whole_ratio_answer",
    "cross_unit_comparison_answer",
    "semantic_resolution:",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_items(path: Path) -> list[dict[str, str]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        raise ValueError(f"{path.name} must contain an items array")
    items: list[dict[str, str]] = []
    for row in raw_items:
        if not isinstance(row, dict):
            raise ValueError(f"{path.name} contains a non-object row")
        row_id = row.get("id")
        text = row.get("text")
        if not isinstance(row_id, str) or not isinstance(text, str):
            raise ValueError(f"{path.name} rows must have string id and text")
        items.append({"id": row_id, "text": text})
    return items


def _generated_direction_variation_items(
    start_index: int = 310,
) -> list[dict[str, str]]:
    increase_verbs = ("扩展", "膨胀", "攀高", "拓宽", "隆起", "伸展")
    decrease_verbs = ("收窄", "萎缩", "坠低", "沉降", "凹陷", "塌陷")
    connectors = ("继而", "旋即", "转而", "紧接着", "随后")
    entities = ("龘", "𫠝", "𠮷", "䶮", "㐀井", "𡎚")
    measurements = (
        ("长度", "米"),
        ("时长", "秒"),
        ("质量", "千克"),
        ("容量", "升"),
        ("温度", "°C"),
    )
    baseline_forms = ("初读数为", "起测读数", "起初只有", "开端测值=")
    queries = (
        "净变化是多少？",
        "累计增加多少？",
        "累计下降多少？",
        "最终值是多少？",
    )
    items = []
    for index in range(120):
        increase = increase_verbs[index % len(increase_verbs)]
        decrease = decrease_verbs[
            (index // len(increase_verbs)) % len(decrease_verbs)
        ]
        connector_before = connectors[(index // 4) % len(connectors)]
        connector_after = connectors[(index // 20 + 2) % len(connectors)]
        entity = entities[(index // 5) % len(entities)]
        measure, unit = measurements[index % len(measurements)]
        baseline = baseline_forms[(index // 2) % len(baseline_forms)]
        if index % 2:
            baseline_text = f"{entity}{baseline}20{unit}"
        else:
            baseline_text = f"{entity}的{measure}{baseline}20{unit}"
        text = (
            f"{baseline_text}，{connector_before}{increase}5{unit}，"
            f"{connector_after}{decrease}2{unit}，"
            f"{queries[index % len(queries)]}"
        )
        items.append(
            {
                "id": f"r34-synth-{start_index + index:04d}",
                "text": text,
            }
        )
    return items


def _generated_difference_variation_items(
    start_index: int = 430,
) -> list[dict[str, str]]:
    entities = (("甲", "乙"), ("龘", "䶮"))
    measurements = (
        ("长度", "12", "米", "5", "米", "12", "米", "500", "厘米"),
        ("质量", "12", "千克", "5", "千克", "12", "千克", "5000", "克"),
        ("时长", "12", "分钟", "5", "分钟", "12", "分钟", "300", "秒"),
        ("容量", "12", "升", "5", "升", "12", "升", "5000", "毫升"),
        ("温度", "12", "°C", "5", "°C", "12", "°C", "5", "°C"),
    )
    queries = (
        "两者之差是多少？",
        "二者相差多少？",
        "差值是多少？",
        "两个数值的差别有多大？",
        "两项差异是多少？",
        "差额几何？",
    )
    items: list[dict[str, str]] = []
    index = start_index
    for query_index, query in enumerate(queries):
        for measure_index, measurement in enumerate(measurements):
            (
                measure,
                left_value,
                left_unit,
                right_value,
                right_unit,
                alt_left_value,
                alt_left_unit,
                alt_right_value,
                alt_right_unit,
            ) = measurement
            for entity_index, (left_entity, right_entity) in enumerate(entities):
                for variant in range(2):
                    if variant == 0:
                        left_surface = f"{left_value}{left_unit}"
                        right_surface = f"{right_value}{right_unit}"
                    else:
                        left_surface = f"{alt_left_value}{alt_left_unit}"
                        right_surface = f"{alt_right_value}{alt_right_unit}"
                    if (query_index + measure_index + entity_index) % 2:
                        left_text = f"{left_entity}的{measure}{left_surface}"
                        right_text = f"{right_entity}的{measure}{right_surface}"
                        measure_style = "explicit"
                    else:
                        left_text = f"{left_entity} {left_surface}"
                        right_text = f"{right_entity} {right_surface}"
                        measure_style = "unit_only"
                    items.append(
                        {
                            "id": f"r34-synth-{index:04d}",
                            "text": f"{left_text}，{right_text}，{query}",
                            "variation_bucket": (
                                f"query={query_index};dimension={measure_index};"
                                f"entity={'transparent' if entity_index == 0 else 'opaque'};"
                                f"measure={measure_style};unit_variant={variant}"
                            ),
                        }
                    )
                    index += 1

    for entity_index, (left_entity, right_entity) in enumerate(entities):
        for variant in range(2):
            left_unit, right_unit = (
                ("米", "米") if variant == 0 else ("厘米", "米")
            )
            left_value, right_value = (
                ("12", "5") if variant == 0 else ("1200", "5")
            )
            left_text = f"{left_entity}的长度{left_value}{left_unit}"
            right_text = f"{right_entity}的长度{right_value}{right_unit}"
            items.append(
                {
                    "id": f"r34-synth-{index:04d}",
                    "text": f"{left_text}，{right_text}，二者相距多远？",
                    "variation_bucket": (
                        f"query=distance;entity="
                        f"{'transparent' if entity_index == 0 else 'opaque'};"
                        f"unit_variant={variant}"
                    ),
                }
            )
            index += 1

    boundary_items = (
        ("甲的长度12米，求差值是多少？", "missing_operand"),
        (
            "甲的温度12摄氏度，乙的质量5千克，两者差值是多少？",
            "incompatible_dimensions",
        ),
        (
            "甲梁长度12米，甲梁宽度5米，两者之差是多少？",
            "same_entity_different_measure",
        ),
        (
            "速度12米每秒，时间5秒，求多远？",
            "kinematics_seed_control",
        ),
    )
    for text, bucket in boundary_items:
        items.append(
            {
                "id": f"r34-synth-{index:04d}",
                "text": text,
                "variation_bucket": (
                    f"control={bucket}"
                    if bucket == "kinematics_seed_control"
                    else f"boundary={bucket}"
                ),
            }
        )
        index += 1
    items.append(
        {
            "id": f"r34-synth-{index:04d}",
            "text": "甲的电离浓度8ppm，乙的电离浓度3ppm，两者差值是多少？",
            "variation_bucket": "downstream_route_complete_flag_false",
            "semantics_override": "difference_requested_false",
        }
    )
    return items


def _generated_ingestion_variation_items(
    start_index: int = 559,
) -> list[dict[str, str]]:
    return [
        {
            "id": f"r34-synth-{start_index:04d}",
            "text": "记录：𫵷长度读数8米，𫶷长度读数8米。",
        },
        {
            "id": f"r34-synth-{start_index + 1:04d}",
            "text": "闲聊：稍后再核对这两条记录。",
        },
        {
            "id": f"r34-synth-{start_index + 2:04d}",
            "text": "𫵷的长度是多少？",
        },
        {
            "id": f"r34-synth-{start_index + 3:04d}",
            "text": "𫶷的长度是多少？",
        },
        {
            "id": f"r34-synth-{start_index + 4:04d}",
            "text": "𰀀 12千克，𰀁 5千克，差值是多少？",
        },
        {
            "id": f"r34-synth-{start_index + 5:04d}",
            "text": "库存起测值20件；随后攀升5件；继而回落2件，最终值是多少？",
        },
        {
            "id": f"r34-synth-{start_index + 6:04d}",
            "text": "仓库初始读数20件，接着增加5件，随后减少2件，末值是多少？",
        },
        {
            "id": f"r34-synth-{start_index + 7:04d}",
            "text": "𫠝一开始只有20千克，之后增加5千克，再减少2千克，最终值是多少？",
        },
    ]


def _generated_clause_binding_items(
    start_index: int = 567,
) -> list[dict[str, str]]:
    entity_pairs = (
        ("㐀井", "𡎚", "opaque"),
        ("霁蓝绳", "岚灰绳", "transparent"),
    )
    measurements = (
        ("长度", "12", "米", "5", "米", "1200", "厘米", "500", "厘米", "length"),
        ("重量", "12", "千克", "5", "千克", "12000", "克", "5000", "克", "mass"),
    )
    query_forms = (
        ("两者之差是多少？", "difference"),
        ("二者相差多少？", "separation"),
    )
    styles = ("explicit", "unit_only")
    items: list[dict[str, str]] = []
    index = start_index

    def statement(
        entity: str,
        measure: str,
        value: str,
        unit: str,
        style: str,
    ) -> str:
        if style == "explicit":
            return f"{entity}的{measure}读数为{value}{unit}"
        return f"{entity}读数{value}{unit}"

    for left_entity, right_entity, entity_kind in entity_pairs:
        for (
            measure,
            left_value,
            left_unit,
            right_value,
            right_unit,
            alt_left_value,
            alt_left_unit,
            alt_right_value,
            alt_right_unit,
            dimension,
        ) in measurements:
            for style in styles:
                for query, query_kind in query_forms:
                    alternate = query_kind == "separation"
                    selected_left_value, selected_left_unit = (
                        (alt_left_value, alt_left_unit)
                        if alternate
                        else (left_value, left_unit)
                    )
                    selected_right_value, selected_right_unit = (
                        (alt_right_value, alt_right_unit)
                        if alternate
                        else (right_value, right_unit)
                    )
                    bucket = (
                        f"structure=single_turn|entity={entity_kind}|"
                        f"measure={style}|dimension={dimension}|query={query_kind}"
                    )
                    left = statement(
                        left_entity,
                        measure,
                        selected_left_value,
                        selected_left_unit,
                        style,
                    )
                    right = statement(
                        right_entity,
                        measure,
                        selected_right_value,
                        selected_right_unit,
                        style,
                    )
                    items.append(
                        {
                            "id": f"r34-synth-{index:04d}",
                            "text": f"{left}，{right}，{query}",
                            "variation_bucket": bucket,
                        }
                    )
                    index += 1

                    bucket = bucket.replace(
                        "structure=single_turn",
                        "structure=cross_turn",
                    )
                    items.extend(
                        (
                            {
                                "id": f"r34-synth-{index:04d}",
                                "text": (
                                    "记录：" + left + "。"
                                ),
                            },
                            {
                                "id": f"r34-synth-{index + 1:04d}",
                                "text": "闲聊：等会儿再核对这些读数。",
                            },
                            {
                                "id": f"r34-synth-{index + 2:04d}",
                                "text": (
                                    "记录：" + right + "。"
                                ),
                            },
                            {
                                "id": f"r34-synth-{index + 3:04d}",
                                "text": f"{left_entity}和{right_entity}的{measure}{query}",
                                "variation_bucket": bucket,
                            },
                        )
                    )
                    index += 4

    items.extend(
        (
            {
                "id": f"r34-synth-{index:04d}",
                "text": "题目：㐀井的长度12米，𡎚的长度5米，两者差值是多少？",
                "variation_bucket": "control=task_context",
            },
            {
                "id": f"r34-synth-{index + 1:04d}",
                "text": "㐀井和𡎚的长度差值是多少？如果𡎚是5米？",
                "variation_bucket": "control=hypothetical_question_operand",
            },
        )
    )
    return items


def _generated_gap_question_items(
    start_index: int = 649,
) -> list[dict[str, str]]:
    entities = (
        ("㐀井", "𠮷段", "opaque"),
        ("P", "Q", "symbolic"),
    )
    measurements = (
        ("长度", "12厘米", "5厘米", "1200厘米", "500厘米", "length"),
        ("质量", "12千克", "5千克", "12000克", "5000克", "mass"),
        ("温度", "12摄氏度", "5摄氏度", "12摄氏度", "5摄氏度", "temperature"),
    )
    queries = (
        ("两件相隔几步", "separated"),
        ("这两项隔开几格", "spaced"),
        ("两读数相离几许", "apart"),
    )
    items: list[dict[str, str]] = []
    index = start_index
    for query_index, (query, query_kind) in enumerate(queries):
        for measure, left, right, alt_left, alt_right, dimension in measurements:
            for left_entity, right_entity, entity_kind in entities:
                for measure_style in ("explicit", "unit_only"):
                    left_value, right_value = (
                        (alt_left, alt_right)
                        if query_index == 1
                        else (left, right)
                    )
                    left_surface = (
                        f"{left_entity}的{measure}读数为{left_value}"
                        if measure_style == "explicit"
                        else f"{left_entity} {left_value}"
                    )
                    right_surface = (
                        f"{right_entity}的{measure}读数为{right_value}"
                        if measure_style == "explicit"
                        else f"{right_entity} {right_value}"
                    )
                    items.append(
                        {
                            "id": f"r34-synth-{index:04d}",
                            "text": f"{left_surface}，{right_surface}；{query}",
                            "variation_bucket": (
                                f"shape=single_turn|query={query_kind}|"
                                f"entity={entity_kind}|measure={measure_style}|"
                                f"dimension={dimension}|unit_variant="
                                f"{'converted' if query_index == 1 else 'canonical'}"
                            ),
                        }
                    )
                    index += 1
    return items


def _authored_items() -> list[dict[str, str]]:
    items = _read_items(AUTHORED_STREAM)
    expected_start = len(items) + 1
    generated = _generated_direction_variation_items(expected_start)
    difference_generated = _generated_difference_variation_items(
        expected_start + len(generated)
    )
    ingestion_generated = _generated_ingestion_variation_items(
        expected_start + len(generated) + len(difference_generated)
    )
    clause_generated = _generated_clause_binding_items(
        expected_start
        + len(generated)
        + len(difference_generated)
        + len(ingestion_generated)
    )
    gap_generated = _generated_gap_question_items(
        expected_start
        + len(generated)
        + len(difference_generated)
        + len(ingestion_generated)
        + len(clause_generated)
    )
    all_generated = (
        generated
        + difference_generated
        + ingestion_generated
        + clause_generated
        + gap_generated
    )
    expected_generated_ids = [
        f"r34-synth-{index:04d}"
        for index in range(expected_start, expected_start + len(all_generated))
    ]
    if [item["id"] for item in all_generated] != expected_generated_ids:
        raise ValueError("generated variation rows must continue authored row order")
    return [
        {
            key: item[key]
            for key in (
                "id",
                "text",
                "semantics_override",
                "variation_bucket",
            )
            if key in item
        }
        for item in items + all_generated
    ]


def _validate_order(
    items: list[dict[str, str]],
    prefix: str,
    expected_count: int | None,
) -> None:
    if expected_count is not None and len(items) != expected_count:
        raise ValueError(
            f"expected {expected_count} rows, found {len(items)}"
        )
    expected_ids = (
        f"{prefix}{index:04d}" for index in range(1, len(items) + 1)
    )
    for position, (item, expected_id) in enumerate(
        zip(items, expected_ids, strict=True),
        start=1,
    ):
        if item["id"] != expected_id:
            raise ValueError(
                f"row order discontinuity at turn {position}: "
                f"expected {expected_id}, found {item['id']}"
            )


def _answer(response: Any) -> dict[str, str | None]:
    if response.outcome is not Outcome.ANSWERED:
        return {"value": None, "unit": None}
    match = ANSWER_PATTERN.search(response.message)
    if match is None:
        return {"value": None, "unit": None}
    return {
        "value": format(Decimal(match.group("value")).normalize(), "f"),
        "unit": match.group("unit").strip() or None,
    }


def _boundary(response: Any) -> str:
    return {
        Outcome.ANSWERED: "answered",
        Outcome.NEED_INPUT: "clarify",
        Outcome.PREMISE_CONTRADICTION: "reject_conflicting_premise",
        Outcome.NO_EVIDENCE: "decline_without_evidence",
        Outcome.NOT_APPLICABLE: "not_applicable",
    }.get(response.outcome, "no_numeric_answer")


def _compact_memory_binding_evidence(
    evidence: dict[str, Any],
) -> dict[str, Any]:
    fields = (
        "slot_id",
        "canonical_entity_alias",
        "canonical_measure_key",
        "feature",
        "measure_binding_source",
        "measure_feature",
        "value",
        "unit",
        "source_turn",
        "explicit_update",
        "duplicate_suppression_decision",
        "identity_assertions",
        "skip_reason",
        "written",
    )
    compact = {key: evidence[key] for key in fields if key in evidence}
    ordering = evidence.get("turn_ordering")
    if isinstance(ordering, dict):
        compact["turn_ordering"] = {
            key: ordering[key]
            for key in (
                "turn",
                "latest_turn_before_write",
                "latest_turn_after_write",
                "supersedes_turn",
                "duplicate_match_turn",
            )
            if key in ordering
        }
    return compact


def _compact_quantity_diagnostic(item: str) -> str:
    if item.startswith("quantity_fact_recorded:"):
        return ";".join(item.split(";")[:2])
    if not item.startswith("quantity_fact_skipped:"):
        return item
    return ";".join(item.split(";")[:3])


def _summary_diagnostic_marker(item: str) -> str:
    if item.startswith("quantity_fact_recorded:"):
        return "quantity_fact_recorded"
    if item.startswith("quantity_fact_skipped:"):
        reason = item.split(";", 1)[0].split(":", 1)[1]
        return f"quantity_fact_skipped:{reason}"
    return item


def _row_record(
    row_id: str,
    turn: int,
    session: ConversationSession,
    response: Any,
    source_text: str,
    compact_evidence: bool = False,
) -> dict[str, Any]:
    diagnostics = [
        item
        for item in session.last_trace
        if item.startswith(DIAGNOSTIC_PREFIXES)
    ]
    memory_write_diagnostics = [
        item
        for item in session.last_trace
        if item.startswith(
            ("quantity_fact_recorded:", "quantity_fact_skipped:")
        )
    ]
    if compact_evidence:
        diagnostics = [
            item
            for item in diagnostics
            if not item.startswith(
                ("quantity_fact_recorded:", "quantity_fact_skipped:")
            )
        ]
        memory_write_diagnostics = [
            _compact_quantity_diagnostic(item)
            for item in memory_write_diagnostics
        ]
    source_turns = sorted(
        {
            int(match.group(1))
            for item in diagnostics
            for match in SOURCE_TURN_PATTERN.finditer(item)
        }
    )
    answer = _answer(response)
    memory_binding_evidence = []
    for item in session.last_quantity_memory_diagnostics:
        evidence = dict(item)
        entity_span = evidence.get("raw_entity_span")
        measure_span = evidence.get("raw_measure_span")
        entity_matches = False
        measure_matches = False
        unit_feature_matches = (
            evidence.get("measure_binding_source") == "unit_feature"
            and isinstance(evidence.get("unit"), str)
            and isinstance(evidence.get("measure_feature"), str)
            and _abstract_unit_feature(evidence["unit"])
            == evidence["measure_feature"]
            and evidence.get("canonical_measure_key")
            == f"unit_feature:{evidence['measure_feature']}"
        )
        if isinstance(entity_span, dict) and isinstance(
            evidence.get("canonical_entity_alias"), str
        ):
            start = entity_span.get("start")
            end = entity_span.get("end")
            entity_matches = (
                isinstance(start, int)
                and isinstance(end, int)
                and 0 <= start <= end <= len(source_text)
                and source_text[start:end]
                == evidence["canonical_entity_alias"]
            )
        if isinstance(measure_span, dict) and isinstance(
            evidence.get("canonical_measure_key"), str
        ):
            start = measure_span.get("start")
            end = measure_span.get("end")
            measure_matches = (
                isinstance(start, int)
                and isinstance(end, int)
                and 0 <= start <= end <= len(source_text)
                and _canonical_quantity_measure_label(source_text[start:end])
                == evidence["canonical_measure_key"]
            )
        identity_assertions = {
            "entity_slice_equals_canonical_alias": entity_matches,
            "measure_slice_canonicalizes_to_key": measure_matches,
        }
        if evidence.get("measure_binding_source") == "unit_feature":
            identity_assertions["unit_surface_maps_to_measure_feature"] = (
                unit_feature_matches
            )
        evidence["identity_assertions"] = identity_assertions
        if evidence.get("written") and not (
            entity_matches and (measure_matches or unit_feature_matches)
        ):
            raise ValueError(
                f"memory binding identity assertion failed on turn {turn}"
            )
        memory_binding_evidence.append(
            _compact_memory_binding_evidence(evidence)
            if compact_evidence
            else evidence
        )
    return {
        "id": row_id,
        "turn": turn,
        "status": "processed",
        "outcome": response.outcome.value,
        "semantic_route": (
            session.last_semantic_route.species.value
            if session.last_semantic_route is not None
            else None
        ),
        "answer_value": answer["value"],
        "answer_unit": answer["unit"],
        "source_turns": source_turns,
        "semantic_evidence": list(session.last_semantic_diagnostics),
        "binding_diagnostics": [
            item
            for item in diagnostics
            if item.startswith(
                (
                    "reference_bind:",
                    "reference_superseded_excluded:",
                    "semantic_binding_",
                )
            )
        ],
        "memory_write_diagnostics": memory_write_diagnostics,
        "memory_binding_evidence": memory_binding_evidence,
        "refusal_boundary": _boundary(response),
        "boundary_diagnostics": diagnostics,
        "missing": list(response.missing),
    }


def _replay(
    items: list[dict[str, str]],
    output_dir: Path,
    stream_name: str,
    order_prefix: str,
    expected_count: int | None,
    compact_evidence: bool = False,
) -> dict[str, Any]:
    _validate_order(items, order_prefix, expected_count)
    output_dir.mkdir(parents=True, exist_ok=False)
    records_path = output_dir / "rows.jsonl"
    session = ConversationSession(SharedMemory())
    outcomes: Counter[str] = Counter()
    diagnostic_counts: Counter[str] = Counter()
    answer_count = 0
    binding_count = 0
    clarification_count = 0
    refusal_count = 0
    memory_write_count = 0
    skipped_memory_write_count = 0
    variation_counts: dict[str, Counter[str]] = {}
    order_digest = hashlib.sha256()

    with records_path.open("w", encoding="utf-8", newline="\n") as records:
        for turn, item in enumerate(items, start=1):
            if item.get("semantics_override") == "difference_requested_false":
                semantics = InputSemanticParser().parse(
                    item["text"]
                ).semantics
                response = session.process(
                    item["text"],
                    semantics=replace(semantics, difference_requested=False),
                )
            else:
                response = session.process(item["text"])
            record = _row_record(
                item["id"],
                turn,
                session,
                response,
                item["text"],
                compact_evidence,
            )
            records.write(
                json.dumps(
                    record,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                )
                + "\n"
            )
            if turn % 50 == 0:
                records.flush()
            outcomes[response.outcome.value] += 1
            if compact_evidence:
                diagnostic_counts.update(
                    _summary_diagnostic_marker(item)
                    for item in (
                        *record["boundary_diagnostics"],
                        *record["memory_write_diagnostics"],
                    )
                )
            else:
                diagnostic_counts.update(record["boundary_diagnostics"])
            variation_bucket = item.get("variation_bucket")
            if variation_bucket is not None:
                counts = variation_counts.setdefault(
                    variation_bucket,
                    Counter(),
                )
                counts["rows"] += 1
                counts[
                    "answered"
                    if response.outcome is Outcome.ANSWERED
                    else "not_answered"
                ] += 1
            answer_count += record["answer_value"] is not None
            binding_count += bool(record["binding_diagnostics"])
            clarification_count += record["refusal_boundary"] == "clarify"
            refusal_count += record["refusal_boundary"] in {
                "reject_conflicting_premise",
                "decline_without_evidence",
                "not_applicable",
            }
            memory_write_count += sum(
                item.startswith("quantity_fact_recorded:")
                for item in record["memory_write_diagnostics"]
            )
            skipped_memory_write_count += sum(
                item.startswith("quantity_fact_skipped:")
                for item in record["memory_write_diagnostics"]
            )
            order_digest.update(item["id"].encode("utf-8"))
            order_digest.update(b"\n")

    summary = {
        "schema_version": 1,
        "stream_name": stream_name,
        "rows_expected": expected_count,
        "rows_processed": len(items),
        "row_order": {
            "checked_in_input_order": True,
            "sequence_contiguous": True,
            "first_id": items[0]["id"] if items else None,
            "last_id": items[-1]["id"] if items else None,
            "ids_sha256": order_digest.hexdigest(),
        },
        "session": {
            "session_instances": 1,
            "resets_within_stream": 0,
            "turns_final": session.turn,
        },
        "control_counts": {
            "outcomes": dict(sorted(outcomes.items())),
            "numeric_answer_fields_present": answer_count,
            "rows_with_binding_diagnostics": binding_count,
            "clarification_boundaries": clarification_count,
            "refusal_or_no-answer_boundaries": refusal_count,
            "quantity_facts_recorded": memory_write_count,
            "quantity_facts_skipped": skipped_memory_write_count,
            "diagnostic_markers": dict(sorted(diagnostic_counts.items())),
        },
        "probe_variation_matrix": {
            "interpretation": (
                "Observable answer-outcome counts only; not correctness or score."
            ),
            "buckets": {
                bucket: {
                    "rows": counts["rows"],
                    "answered": counts["answered"],
                    "not_answered": counts["not_answered"],
                    "answered_fraction": (
                        counts["answered"] / counts["rows"]
                        if counts["rows"]
                        else None
                    ),
                }
                for bucket, counts in sorted(variation_counts.items())
            },
        },
    }
    summary_path = output_dir / "summary.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary


def _write_manifest(run_dir: Path, summaries: list[dict[str, Any]]) -> None:
    before_root = OUTPUT_ROOT / BEFORE_RUN_ID
    paths = (
        R33_CORPUS,
        AUTHORED_STREAM,
        ROOT / "rule_core.py",
        ROOT / "run_r25_r24_5000_coldrun.py",
        ROOT / "r28_structural_audit.py",
        ROOT / "r23_replay_baseline_v2.json",
        ROOT / "r23_replay_baseline_v3.json",
        ROOT / "test_rule_core.py",
        ROOT / "test_r27_semantics.py",
        ROOT / "test_r23_regression.py",
        ROOT / "test_r31_behavior.py",
        ROOT / "test_r32_readiness.py",
        ROOT / "r25_validation.py",
        ROOT / "test_r25_validation.py",
        ROOT / "test_r34_continuous_replay.py",
        ROOT / "r34_continuous_replay.py",
        *(
            path
            for stream_dir in (
                before_root / "r33_5000",
                before_root / "r34_authored",
            )
            for path in (stream_dir / "rows.jsonl", stream_dir / "summary.json")
        ),
        before_root / "manifest.json",
        *(
            path
            for stream_dir in (
                run_dir / "r33_5000",
                run_dir / "r34_authored",
            )
            for path in (stream_dir / "rows.jsonl", stream_dir / "summary.json")
        ),
        run_dir / "behavior_transitions_unscored.json",
        *(
            (run_dir / "resource_sample.json",)
            if (run_dir / "resource_sample.json").is_file()
            else ()
        ),
    )
    manifest = {
        "schema_version": 1,
        "run_id": run_dir.name,
        "row_evidence_fields": [
            "id",
            "turn",
            "status",
            "outcome",
            "semantic_route",
            "answer_value",
            "answer_unit",
            "source_turns",
            "semantic_evidence",
            "binding_diagnostics",
            "memory_write_diagnostics",
            "memory_binding_evidence",
            "refusal_boundary",
            "boundary_diagnostics",
            "missing",
        ],
        "evidence_scope": (
            "Observed outcomes and diagnostics only; source text and correctness "
            "judgments are omitted."
        ),
        "span_offset_semantics": (
            "Offsets are zero-based Unicode code-point indices with half-open ends."
        ),
        "memory_binding_evidence_semantics": (
            "Evidence retains entity, measure, value, unit, source turn, update "
            "ordering, write status, duplicate decision, and identity assertions; "
            "raw spans and repeated diagnostic payloads are omitted."
        ),
        "self_hash_semantics": (
            "This manifest excludes itself from files; no self-hash is claimed."
        ),
        "streams": summaries,
        "files": [
            {
                "path": path.relative_to(ROOT).as_posix(),
                "sha256": _sha256(path),
            }
            for path in paths
        ],
    }
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _iter_jsonl(path: Path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def _observable_projection(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "outcome": row["outcome"],
        "semantic_route": row.get("semantic_route"),
        "answer_value": row["answer_value"],
        "answer_unit": row["answer_unit"],
        "refusal_boundary": row["refusal_boundary"],
        "source_turns": row["source_turns"],
        "binding_diagnostics": row["binding_diagnostics"],
    }


def _write_behavior_transitions(run_dir: Path) -> None:
    before_root = OUTPUT_ROOT / BEFORE_RUN_ID
    streams = (
        ("r33_5000", "r33_5000"),
        ("r34_authored", "r34_authored"),
    )
    report_path = run_dir / "behavior_transitions_unscored.json"
    with report_path.open("w", encoding="utf-8", newline="\n") as report:
        report.write(
            "{\n"
            '  "schema_version": 1,\n'
            f'  "comparison": "{BEFORE_RUN_ID} vs {run_dir.name} observable behavior",\n'
            '  "scoring": "unscored",\n'
            '  "r34b_tradeoff": {\n'
            '    "benefit_to_harm_ratio": null,\n'
            '    "reason_unscored": "No truth labels or correctness judgments were read or generated; observable transitions do not establish accuracy gains or regressions."\n'
            "  },\n"
            '  "streams": {\n'
        )
        for stream_index, (stream_name, stream_dir) in enumerate(streams):
            before_path = before_root / stream_dir / "rows.jsonl"
            after_path = run_dir / stream_dir / "rows.jsonl"
            before_ids = [row["id"] for row in _iter_jsonl(before_path)]
            after_ids = [row["id"] for row in _iter_jsonl(after_path)]
            before_id_set = set(before_ids)
            after_id_set = set(after_ids)
            common_before = [
                row_id for row_id in before_ids if row_id in after_id_set
            ]
            common_after = [
                row_id for row_id in after_ids if row_id in before_id_set
            ]
            common_ids = set(common_before)
            new_rows = [
                row_id for row_id in after_ids if row_id not in before_id_set
            ]
            migrations: Counter[tuple[str, str]] = Counter()
            before_common = (
                row
                for row in _iter_jsonl(before_path)
                if row["id"] in common_ids
            )
            after_common = (
                row
                for row in _iter_jsonl(after_path)
                if row["id"] in common_ids
            )
            for before, after in zip(before_common, after_common, strict=True):
                if before["id"] != after["id"]:
                    raise ValueError(
                        f"common row order changed in {stream_name}"
                    )
                migrations[(before["outcome"], after["outcome"])] += 1
            if stream_index:
                report.write(",\n")
            report.write(f'    "{stream_name}": {{\n')
            report.write(
                f'      "rows_compared": {len(common_before)},\n'
                f'      "row_order_identity_verified": '
                f'{json.dumps(common_before == common_after)},\n'
                f'      "new_rows_after_only": '
                f'{json.dumps(new_rows, ensure_ascii=False)},\n'
                '      "outcome_migrations_unscored": '
            )
            migration_rows = [
                {"before": before, "after": after, "rows": count}
                for (before, after), count in sorted(migrations.items())
            ]
            report.write(
                f'{json.dumps(migration_rows, ensure_ascii=False)},\n'
                '      "rows": [\n'
            )
            before_common = (
                row
                for row in _iter_jsonl(before_path)
                if row["id"] in common_ids
            )
            after_common = (
                row
                for row in _iter_jsonl(after_path)
                if row["id"] in common_ids
            )
            first_row = True
            for before, after in zip(before_common, after_common, strict=True):
                if not first_row:
                    report.write(",\n")
                row = {
                    "id": before["id"],
                    "before": _observable_projection(before),
                    "after": _observable_projection(after),
                    "changed": _observable_projection(before)
                    != _observable_projection(after),
                }
                report.write("        ")
                json.dump(row, report, ensure_ascii=False, sort_keys=True)
                first_row = False
            report.write("\n      ]\n    }")
            del (
                before_ids,
                after_ids,
                before_id_set,
                after_id_set,
                common_before,
                common_after,
                common_ids,
                new_rows,
                migrations,
                before_common,
                after_common,
            )
        report.write(
            "\n  }\n}\n"
        )


def run(run_id: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,40}", run_id):
        raise ValueError("run id must contain only lowercase letters, digits, _ or -")
    corpus_hash = _sha256(R33_CORPUS)
    if corpus_hash != R33_CORPUS_SHA256:
        raise RuntimeError(
            "r33 corpus SHA-256 mismatch; stopped before parsing rows"
        )

    r33_items = _read_items(R33_CORPUS)
    authored_items = _authored_items()
    _validate_order(r33_items, "h33-", 5000)
    _validate_order(authored_items, "r34-synth-", None)

    run_dir = OUTPUT_ROOT / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    summaries = [
        _replay(
            r33_items,
            run_dir / "r33_5000",
            "r33_5000_continuous",
            "h33-",
            5000,
            compact_evidence=True,
        ),
        _replay(
            authored_items,
            run_dir / "r34_authored",
            "r34_authored_continuous",
            "r34-synth-",
            len(authored_items),
            compact_evidence=True,
        ),
    ]
    _write_behavior_transitions(run_dir)
    _write_manifest(run_dir, summaries)
    return run_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Replay the fixed r33 stream and authored r34 stream continuously."
    )
    parser.add_argument("--run-id", required=True)
    arguments = parser.parse_args(argv)
    output = run(arguments.run_id)
    print(output.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    sys.exit(main())
