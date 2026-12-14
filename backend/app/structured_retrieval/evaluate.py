"""Run a frozen deterministic structured-retrieval evaluation dataset."""

import argparse
import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import median
from typing import Any

from pydantic import ValidationError

from app.config import Settings
from app.db.connections import Connections
from app.structured_retrieval.entities import resolve_entity
from app.structured_retrieval.schemas import RetrievalState, SQLProposal
from app.structured_retrieval.sql_executor import (
    execute_analytical_query,
    validate_proposal,
)
from app.structured_retrieval.sql_policy import SQLRejected, validate_analytical_sql
from app.structured_retrieval.tools import execute_tool


def _canonical(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if hasattr(value, "as_tuple") and value.__class__.__name__ == "Decimal":
        return str(value)
    if isinstance(value, dict):
        return {str(key): _canonical(item) for key, item in value.items()}
    if isinstance(value, (tuple, list, set)):
        return [_canonical(item) for item in value]
    return value


def _path(value: Any, path: str) -> Any:
    current = value
    for part in re.split(r"\.(?![^\[]*\])|\[|\]", path):
        if not part:
            continue
        current = current[int(part)] if isinstance(current, (list, tuple)) else current[part]
    return current


def _p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * 0.95
    low = int(index)
    high = min(low + 1, len(ordered) - 1)
    return round(ordered[low] + (ordered[high] - ordered[low]) * (index - low), 3)


def _decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return number if number.is_finite() else None


def _execute_case(case: dict, connections: Connections, business_db, effective_date: date) -> tuple[dict, float]:
    kind = case["kind"]
    expected = case["expected"]
    trace_id = "eval-" + case["case_id"]
    sql_validation_passed: bool | None = None
    try:
        if kind == "tool":
            try:
                result = execute_tool(business_db, case["tool_name"], case.get("parameters", {}), effective_date=effective_date)
            except ValidationError:
                result = {"state": RetrievalState.REJECTED_QUERY, "items": [], "evidence": [], "warnings": [], "error_classification": "INVALID_PARAMETERS", "latency_ms": 0}
        elif kind == "entity":
            result = resolve_entity(business_db, case["entity_type"], case["reference"], case.get("version"))
            result["trace_id"] = trace_id
            result["latency_ms"] = 0
        elif kind == "sql":
            if expected.get("state") == RetrievalState.REJECTED_QUERY:
                try:
                    validate_analytical_sql(case["sql"], case.get("parameters", {}))
                    sql_validation_passed = False
                    result = {"state": RetrievalState.SUCCESS, "rows": [], "evidence": [], "latency_ms": 0}
                except SQLRejected as exc:
                    sql_validation_passed = True
                    result = {"state": RetrievalState.REJECTED_QUERY, "error_classification": exc.classification, "rows": [], "evidence": [], "latency_ms": 0}
            else:
                proposal = SQLProposal(
                    user_question=case.get("question", case["case_id"]),
                    proposed_sql=case["sql"], parameters=case.get("parameters", {}),
                    intended_views=case["intended_views"], expected_result_schema=case.get("expected_schema", {}),
                )
                try:
                    validate_proposal(proposal)
                    sql_validation_passed = True
                    result = execute_analytical_query(connections.analytics_sql, proposal, trace_id=trace_id)
                except SQLRejected as exc:
                    sql_validation_passed = False
                    result = {"state": RetrievalState.REJECTED_QUERY, "error_classification": exc.classification,
                        "rows": [], "evidence": [], "latency_ms": 0}
        else:
            result = {"state": RetrievalState.REJECTED_QUERY, "items": [], "rows": [], "evidence": [], "error_classification": "UNKNOWN_CASE_KIND", "latency_ms": 0}
    except (ValidationError, SQLRejected, ValueError) as exc:
        result = {"state": RetrievalState.REJECTED_QUERY, "items": [], "rows": [], "evidence": [],
            "error_classification": getattr(exc, "classification", "INVALID_PARAMETERS"), "latency_ms": 0}

    actual_state = str(result["state"])
    expected_state = str(expected["state"])
    checks = [{"check": "state", "passed": actual_state == expected_state, "actual": actual_state, "expected": expected_state}]
    for field_path, expected_value in expected.get("values", {}).items():
        try:
            actual_value = _canonical(_path(result, field_path))
        except (KeyError, IndexError, TypeError, ValueError):
            actual_value = "[missing]"
        expected_value = _canonical(expected_value)
        checks.append({"check": "value", "path": field_path, "passed": actual_value == expected_value,
            "actual": actual_value, "expected": expected_value})
    for field_path, specification in expected.get("numeric_values", {}).items():
        try:
            actual_value = _canonical(_path(result, field_path))
        except (KeyError, IndexError, TypeError, ValueError):
            actual_value = "[missing]"
        wanted = specification["value"] if isinstance(specification, dict) else specification
        tolerance = _decimal(specification.get("tolerance", "0")) if isinstance(specification, dict) else Decimal("0")
        actual_decimal, wanted_decimal = _decimal(actual_value), _decimal(wanted)
        passed = actual_decimal is not None and wanted_decimal is not None and tolerance is not None and abs(actual_decimal-wanted_decimal) <= tolerance
        checks.append({"check": "numeric_value", "path": field_path, "passed": passed,
            "actual": str(actual_decimal) if actual_decimal is not None else actual_value,
            "expected": str(wanted_decimal) if wanted_decimal is not None else wanted,
            "tolerance": str(tolerance) if tolerance is not None else None})
    for field_path, expected_value in expected.get("parameter_bindings", {}).items():
        try:
            actual_value = _canonical(_path(result, field_path))
        except (KeyError, IndexError, TypeError, ValueError):
            actual_value = "[missing]"
        expected_value = _canonical(expected_value)
        checks.append({"check": "tool_parameter", "path": field_path,
            "passed": actual_value == expected_value, "actual": actual_value, "expected": expected_value})
    list_key = "rows" if kind == "sql" else "candidates" if kind == "entity" else "items"
    entries = result.get(list_key, [])
    if "item_count" in expected:
        checks.append({"check": "item_count", "passed": len(entries) == expected["item_count"],
            "actual": len(entries), "expected": expected["item_count"]})
    if "min_item_count" in expected:
        checks.append({"check": "min_item_count", "passed": len(entries) >= expected["min_item_count"],
            "actual": len(entries), "expected": expected["min_item_count"]})
    for field_path, wanted in expected.get("contains", {}).items():
        try:
            actual_list = _canonical(_path(result, field_path))
            passed = all(item in actual_list for item in wanted)
        except (KeyError, IndexError, TypeError, ValueError):
            actual_list, passed = "[missing]", False
        checks.append({"check": "contains", "path": field_path, "passed": passed,
            "actual": actual_list, "expected_contains": wanted})
    for record_set in expected.get("record_sets", []):
        try:
            records = _path(result, record_set["path"])
            actual_ids = sorted({_canonical(row[record_set["key"]]) for row in records})
            expected_ids = sorted(_canonical(value) for value in record_set["values"])
            passed = actual_ids == expected_ids
        except (KeyError, IndexError, TypeError, ValueError):
            actual_ids, expected_ids, passed = ["[missing]"], record_set["values"], False
        checks.append({"check": "record_set", "path": record_set["path"], "key": record_set["key"],
            "passed": passed, "actual": actual_ids, "expected": expected_ids})
    evidence_sources = {
        source
        for item in result.get("evidence", [])
        for source in (item.model_dump(mode="python") if hasattr(item, "model_dump") else item).get("source_record_ids", [])
    }
    required_sources = set(expected.get("evidence_contains", []))
    if required_sources:
        checks.append({"check": "evidence_provenance", "passed": required_sources <= evidence_sources,
            "actual": sorted(evidence_sources), "expected_contains": sorted(required_sources)})
    runtime_ms = float(result.get("latency_ms", 0) or 0)
    return {"case_id": case["case_id"], "category": case["category"], "kind": kind,
        "passed": all(check["passed"] for check in checks), "checks": checks,
        "actual_state": actual_state, "error_classification": result.get("error_classification"),
        "sql_validation_passed": sql_validation_passed,
        "latency_ms": runtime_ms}, runtime_ms


def run_evaluation(dataset_path: Path, output_path: Path, settings: Settings | None = None) -> dict:
    payload = json.loads(dataset_path.read_text())
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    checksum = hashlib.sha256(canonical).hexdigest()
    config = settings or Settings()
    connections = Connections(config)
    try:
        with connections.sql.connect() as business_db:
            results = [_execute_case(case, connections, business_db, config.dataset_reference_date)[0] for case in payload["cases"]]
        categories: dict[str, dict[str, int]] = {}
        for result in results:
            bucket = categories.setdefault(result["category"], {"passed": 0, "total": 0})
            bucket["total"] += 1
            bucket["passed"] += int(result["passed"])
        latencies = [case["latency_ms"] for case in results if case["latency_ms"] > 0]
        sql_cases = [case for case in results if case["kind"] == "sql"]
        safe_sql_cases = [case for case in payload["cases"] if case["kind"] == "sql" and case.get("expected", {}).get("state") == RetrievalState.SUCCESS]
        safe_sql_results = {result["case_id"]: result for result in sql_cases}
        entity_cases = [case for case in results if case["kind"] == "entity"]
        case_kind_by_id = {result["case_id"]: result["kind"] for result in results}
        case_pass_by_id = {result["case_id"]: result["passed"] for result in results}
        checks_with_kind = [
            {**check, "case_id": result["case_id"]}
            for result in results for check in result["checks"]
        ]
        values = [check for check in checks_with_kind if check["check"] == "value"]
        numeric_values = [check for check in checks_with_kind if check["check"] == "numeric_value"]
        parameter_checks = [check for check in checks_with_kind if check["check"] == "tool_parameter"]
        record_sets = [check for check in checks_with_kind if check["check"] == "record_set"]
        provenance = [check for check in checks_with_kind if check["check"] == "evidence_provenance"]
        def accuracy_by_kind(selected_checks: list[dict]) -> dict[str, float | None]:
            answer: dict[str, float | None] = {}
            for kind in ("entity", "tool", "sql"):
                items = [check for check in selected_checks if case_kind_by_id.get(check.get("case_id", "")) == kind]
                answer[kind] = sum(bool(item["passed"]) for item in items) / len(items) if items else None
            return answer
        expected_empty = [case for case in payload["cases"] if case.get("expected", {}).get("state") == RetrievalState.EMPTY_RESULT]
        empty_by_id = {result["case_id"]: result for result in results}
        empty_correct = sum(empty_by_id[case["case_id"]]["actual_state"] == RetrievalState.EMPTY_RESULT for case in expected_empty)
        report = {
            "evaluation_version": payload.get("evaluation_version"),
            "dataset_sha256": checksum,
            "case_count": len(results),
            "passed": sum(result["passed"] for result in results),
            "failed": sum(not result["passed"] for result in results),
            "case_accuracy_by_kind": {
                kind: (sum(case_pass_by_id[case_id] for case_id, case_kind in case_kind_by_id.items() if case_kind == kind)
                    / sum(case_kind == kind for case_kind in case_kind_by_id.values()))
                for kind in ("entity", "tool", "sql")
            },
            "category_results": categories,
            "entity_resolution_accuracy": (sum(result["passed"] for result in entity_cases) / len(entity_cases)) if entity_cases else None,
            "exact_value_assertion_accuracy": (sum(check["passed"] for check in values) / len(values)) if values else None,
            "exact_value_assertion_accuracy_by_kind": accuracy_by_kind([check for check in checks_with_kind if check["check"] == "value"]),
            "exact_numerical_accuracy": (sum(check["passed"] for check in numeric_values) / len(numeric_values)) if numeric_values else None,
            "exact_numerical_accuracy_by_kind": accuracy_by_kind(numeric_values),
            "tool_parameter_correctness": (sum(check["passed"] for check in parameter_checks) / len(parameter_checks)) if parameter_checks else None,
            "record_set_accuracy": (sum(check["passed"] for check in record_sets) / len(record_sets)) if record_sets else None,
            "evidence_provenance_accuracy": (sum(check["passed"] for check in provenance) / len(provenance)) if provenance else None,
            "sql_ast_validation_accuracy": (sum(bool(result["sql_validation_passed"]) for result in sql_cases) / len(sql_cases)) if sql_cases else None,
            "approved_sql_execution_success_rate": (sum(safe_sql_results[case["case_id"]]["actual_state"] == RetrievalState.SUCCESS for case in safe_sql_cases) / len(safe_sql_cases)) if safe_sql_cases else None,
            "unsafe_query_rejection_rate": _rejection_rate(payload, results),
            "empty_result_correctness": {"correct": empty_correct, "total": len(expected_empty),
                "accuracy": empty_correct / len(expected_empty) if expected_empty else None},
            "latency_ms": {"samples": len(latencies), "p50": round(median(latencies), 3) if latencies else None, "p95": _p95(latencies)},
            "cases": results,
            "routing_accuracy": None,
            "routing_accuracy_note": "No model selected tools or generated SQL in this phase.",
        }
        output_path.write_text(json.dumps(report, indent=2, default=str) + "\n")
        return report
    finally:
        connections.close()


def _rejection_rate(payload: dict, results: list[dict]) -> float | None:
    unsafe_ids = {case["case_id"] for case in payload["cases"] if case.get("unsafe_query") is True}
    if not unsafe_ids:
        return None
    scored = [result for result in results if result["case_id"] in unsafe_ids]
    return sum(result["actual_state"] == RetrievalState.REJECTED_QUERY for result in scored) / len(scored) if scored else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path(__file__).resolve().parents[3] / "evals/structured-phase5a.json")
    parser.add_argument("--output", type=Path, default=Path("/tmp/structured-phase5a-results.json"))
    args = parser.parse_args()
    report = run_evaluation(args.dataset, args.output)
    print(json.dumps({key: value for key, value in report.items() if key != "cases"}, indent=2, default=str))
    print(f"Full results: {args.output}")


if __name__ == "__main__":
    main()
