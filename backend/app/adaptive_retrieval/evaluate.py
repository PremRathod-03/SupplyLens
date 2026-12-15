"""Score independently labelled Phase 6A question plans and source decisions."""
import argparse
import hashlib
import json
from pathlib import Path
from time import perf_counter

from fastapi.testclient import TestClient

from app.adaptive_retrieval.router import validate_plan
from app.adaptive_retrieval.schemas import Plan
from app.main import create_app

DEFAULT_DATASET = Path(__file__).resolve().parents[3] / "evals" / "adaptive-phase6a.json"


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int((len(ordered) - 1) * fraction + 0.9999))], 3)


def evaluate(path: Path, execute: bool = False) -> dict:
    data = json.loads(path.read_text())
    observations = []
    with TestClient(create_app()) as client:
        for case in data["cases"]:
            started = perf_counter()
            response = client.post("/api/v1/retrieval/plan", json={"question": case["question"]})
            latency = round((perf_counter() - started) * 1000, 3)
            body = response.json()
            plan_valid = response.status_code == 200
            if plan_valid:
                try:
                    validate_plan(Plan.model_validate(body))
                except Exception:
                    plan_valid = False
            tasks = {task["operation"]: task for task in body.get("tasks", [])}
            expected_tools = set(case["expected_tools"])
            expected_sources = set(case["required_sources"])
            observed_sources = set(body.get("sources", []))
            observed_intents = set(body.get("intents", [])) - {"MULTI_SOURCE_ANALYSIS"}
            entity_ok = all(set(ids) <= set(body.get("entities", {}).get(kind, [])) for kind, ids in case["expected_entities"].items())
            parameter_ok = all(operation in tasks and all(tasks[operation]["parameters"].get(key) == value for key, value in params.items())
                               for operation, params in case["expected_parameters"].items())
            dependency_ok = all(operation in tasks and set(tasks[operation]["depends_on"]) ==
                                {tasks[parent]["task_id"] for parent in parents if parent in tasks}
                                for operation, parents in case["expected_dependencies"].items())
            observations.append({"case_id": case["case_id"], "split": case["split"],
                "entity_resolution_ms": body.get("entity_resolution_latency_ms", 0),
                "plan_validation_ms": body.get("plan_validation_latency_ms", 0),
                "category_ok": body.get("category") == case["expected_category"],
                "sources_ok": observed_sources == expected_sources,
                "intents_ok": observed_intents == set(case["expected_intents"]),
                "entities_ok": entity_ok, "tools_ok": set(tasks) == expected_tools,
                "parameters_ok": parameter_ok, "dependencies_ok": dependency_ok,
                "plan_valid": plan_valid, "source_tp": len(observed_sources & expected_sources),
                "source_observed": len(observed_sources), "source_expected": len(expected_sources),
                "invocations": len(tasks), "latency_ms": latency})
    def summarize(items):
        n = len(items)
        tp = sum(row["source_tp"] for row in items)
        observed = sum(row["source_observed"] for row in items)
        expected = sum(row["source_expected"] for row in items)
        precision = tp / observed if observed else 1.0
        recall = tp / expected if expected else 1.0
        supported = [row for row in items if row["source_expected"]]
        return {"cases": n, "required_source_set_accuracy": round(sum(row["sources_ok"] for row in supported) / max(1,len(supported)),4),
            "source_precision": round(precision,4), "source_recall": round(recall,4),
            "source_f1": round(2*precision*recall/(precision+recall),4) if precision+recall else 0,
            **{name+"_accuracy":round(sum(row[name+"_ok"] for row in items)/max(1,n),4)
               for name in ("category","intents","entities","tools","parameters","dependencies")},
            "plan_validity": round(sum(row["plan_valid"] for row in items)/max(1,n),4),
            "clarification_accuracy": round(sum(row["category_ok"] for row in items if row["case_id"].startswith("clarification"))/max(1,sum(row["case_id"].startswith("clarification") for row in items)),4),
            "out_of_scope_rejection": round(sum(row["category_ok"] for row in items if row["case_id"].startswith("out_scope"))/max(1,sum(row["case_id"].startswith("out_scope") for row in items)),4),
            "unsupported_rejection": round(sum(row["category_ok"] for row in items if row["case_id"].startswith("unsupported"))/max(1,sum(row["case_id"].startswith("unsupported") for row in items)),4),
            "unnecessary_source_rate": round((observed-tp)/max(1,observed),4),
            "required_source_omission_rate": round((expected-tp)/max(1,expected),4),
            "source_invocations": sum(row["invocations"] for row in items),
            "latency_p50_ms": _percentile([row["latency_ms"] for row in items],.5),
            "latency_p95_ms": _percentile([row["latency_ms"] for row in items],.95),
            "entity_resolution_p50_ms": _percentile([row["entity_resolution_ms"] for row in items],.5),
            "plan_validation_p50_ms": _percentile([row["plan_validation_ms"] for row in items],.5)}
    supported = [row for row in observations if row["source_expected"]]
    baseline_expected = sum(row["source_expected"] for row in supported)
    baseline = {"configuration":"R4_ALWAYS_ALL_PLANNING_ONLY", "supported_cases":len(supported),
        "required_source_set_accuracy":round(sum(row["source_expected"]==3 for row in supported)/max(1,len(supported)),4),
        "source_precision":round(baseline_expected/max(1,3*len(supported)),4),
        "source_recall":1.0, "source_invocations":3*len(supported),
        "execution_measured":False}
    execution_summary = None
    if execute:
        results = []
        with TestClient(create_app()) as client:
            for case in data["cases"]:
                if case["expected_category"] in {"CLARIFICATION_REQUIRED", "OUT_OF_SCOPE", "UNSUPPORTED"}:
                    continue
                started = perf_counter()
                response = client.post("/api/v1/retrieval/orchestrate", json={"question": case["question"]})
                body = response.json()
                results.append({"case_id":case["case_id"], "state":body.get("state"),
                    "latency_ms":round((perf_counter()-started)*1000,3),
                    "routing_ms":body.get("routing_latency_ms",0),
                    "retrieval_ms":body.get("retrieval_latency_ms",0),
                    "task_count":len(body.get("tasks",[])),
                    "provider_calls":sum(max(1, item.get("expanded_count",0)) for item in body.get("tasks",[])),
                    "task_states":[item.get("state") for item in body.get("tasks",[])],
                    "sources":[item.get("source") for item in body.get("tasks",[])],
                    "source_latency_ms":[item.get("latency_ms",0) for item in body.get("tasks",[])]})
        execution_summary = {"sample_count":len(results),
            "success_count":sum(row["state"]=="SUCCESS" for row in results),
            "partial_count":sum(row["state"]=="PARTIAL" for row in results),
            "empty_count":sum(row["state"]=="EMPTY_RESULT" for row in results),
            "error_count":sum(row["state"] not in {"SUCCESS","PARTIAL","EMPTY_RESULT"} for row in results),
            "task_invocations":sum(row["task_count"] for row in results),
            "provider_calls":sum(row["provider_calls"] for row in results),
            "warm_total_p50_ms":_percentile([row["latency_ms"] for row in results[3:]],.5),
            "warm_total_p95_ms":_percentile([row["latency_ms"] for row in results[3:]],.95),
            "retrieval_p50_ms":_percentile([row["retrieval_ms"] for row in results],.5),
            "source_latency_ms":{source:{"p50":_percentile([v for row in results for s,v in zip(row["sources"],row["source_latency_ms"]) if s==source],.5),
                                         "p95":_percentile([v for row in results for s,v in zip(row["sources"],row["source_latency_ms"]) if s==source],.95)}
                                  for source in ("SQL","DOCUMENT","GRAPH")},
            "failures":[row for row in results if row["state"]!="SUCCESS"]}
    return {"dataset_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
        "configuration":"R1_RULE_FIRST", "overall":summarize(observations),
        "development":summarize([row for row in observations if row["split"]=="development"]),
        "held_out":summarize([row for row in observations if row["split"]=="held_out"]),
        "r4_baseline":baseline, "execution":execution_summary, "r2_llm_alone":"UNAVAILABLE_NOT_EXECUTED",
        "r3_rule_model_fallback":"UNAVAILABLE_NOT_EXECUTED",
        "failures":[row for row in observations if not all(row[key] for key in ("category_ok","sources_ok","intents_ok","entities_ok","tools_ok","parameters_ok","dependencies_ok","plan_valid"))],
        "observations":observations}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset",type=Path,default=DEFAULT_DATASET)
    parser.add_argument("--output",type=Path)
    parser.add_argument("--execute",action="store_true",help="Run supported questions against real local sources")
    args=parser.parse_args()
    result=evaluate(args.dataset, execute=args.execute)
    serialized=json.dumps(result,indent=2)
    if args.output:
        args.output.write_text(serialized+"\n")
    print(json.dumps({key:value for key,value in result.items() if key!="observations"},indent=2))


if __name__=="__main__":
    main()
