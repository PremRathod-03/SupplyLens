"""Bounded topological execution with source-specific evidence preservation."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from concurrent.futures import TimeoutError as FutureTimeout
from hashlib import sha256
from time import perf_counter
from typing import Any

from fastapi import Request
from sqlalchemy import text

from app.adaptive_retrieval.router import validate_plan
from app.adaptive_retrieval.schemas import (
    EvidenceEnvelope,
    OrchestrationResult,
    Plan,
    Source,
    State,
    Task,
    TaskResult,
)
from app.graph_retrieval.provider import GraphProvider
from app.graph_retrieval.sync import graph_status
from app.graph_retrieval.tools import execute_graph_tool
from app.retrieval.api import RetrievalQuery, _hybrid, dense
from app.retrieval.service import sparse_search
from app.structured_retrieval.registry import TOOL_REGISTRY
from app.structured_retrieval.tools import execute_tool


def _version(request: Request) -> int:
    with request.app.state.db.sql.connect() as db:
        return int(db.execute(text("SELECT coalesce(max(version),0) FROM operational_state WHERE status='CURRENT'")).scalar_one())


def _doc(task: Task, request: Request) -> TaskResult:
    started = perf_counter()
    params = task.parameters
    if task.operation == "sparse":
        with request.app.state.db.sql.connect() as db:
            result = sparse_search(db, params["query"], params.get("top_k", 5), "LOCAL_DEMO", params)
    elif task.operation in {"rrf", "reranked"}:
        body = RetrievalQuery(**params)
        result = _hybrid(body, request, rerank=task.operation == "reranked")
    else:
        body = RetrievalQuery(**params)
        result = dense(body, request)
    latency = round((perf_counter() - started) * 1000, 3)
    evidence = []
    for hit in result.get("scores", [])[:10]:
        chunk = hit["chunk"]
        identifier = str(chunk["chunk_id"])
        related: dict[str, list[str]] = {}
        for item in hit.get("related_entities", []):
            related.setdefault(item["entity_type"].upper(), []).append(item["entity_id"])
        evidence.append(EvidenceEnvelope(source=Source.DOCUMENT, task_id=task.task_id,
            evidence_id="DOC-" + sha256(identifier.encode()).hexdigest()[:24],
            related_entities=related,
            references=[str(chunk["document_id"]), identifier],
            content={"chunk": chunk, "parent_context": hit.get("parent_context"), "rank": hit.get("rank"),
                     "score": hit.get("score"), "method": result.get("method")},
            business_date=request.app.state.clock.effective_date.isoformat(),
            access_scope="LOCAL_DEMO", latency_ms=latency, freshness="CURRENT",
            limitations=["Current document version in local index; cross-source snapshot is not guaranteed.",
                         "Document scores are method-specific and not comparable with SQL or graph evidence."]))
    return TaskResult(task_id=task.task_id, source=task.source, operation=task.operation,
                      state=State.SUCCESS if evidence else State.EMPTY_RESULT, latency_ms=latency,
                      evidence=evidence, provider_calls=1)


def _sql(task: Task, request: Request, prior: dict[str, TaskResult], max_expansion: int) -> TaskResult:
    started = perf_counter()
    arguments = [task.parameters]
    if "from_graph_task" in task.parameters:
        graph = prior.get(task.parameters["from_graph_task"])
        if graph is None or graph.state != State.SUCCESS:
            return TaskResult(task_id=task.task_id, source=task.source, operation=task.operation,
                              state=State.STALE_SOURCE if graph and graph.state == State.STALE_SOURCE else State.UNAVAILABLE,
                              error="Required graph dependency did not return current evidence")
        pairs: set[tuple[str, str]] = set()
        for item in graph.evidence:
            for rel in item.content.get("relationships", []):
                if rel.get("relationship_type") == "STOCKED_AT":
                    pairs.add((str(rel["start_node_id"]), str(rel["end_node_id"])))
        arguments = [{"sku_id": sku, "warehouse_id": warehouse} for sku, warehouse in sorted(pairs)[:max_expansion]]
        if not arguments:
            return TaskResult(task_id=task.task_id, source=task.source, operation=task.operation,
                              state=State.EMPTY_RESULT, error="No warehouse relationship supported SQL expansion")
    evidence = []
    states = []
    for params in arguments:
        validated = TOOL_REGISTRY[task.operation].input_model.model_validate(params)
        with request.app.state.db.sql.connect() as db:
            result = execute_tool(db, task.operation, validated.model_dump(mode="python", exclude_none=True),
                                  effective_date=request.app.state.clock.effective_date)
        states.append(str(result["state"]))
        for row in result.get("evidence", []):
            data = row.model_dump(mode="json")
            evidence.append(EvidenceEnvelope(source=Source.SQL, task_id=task.task_id,
                evidence_id=data["evidence_id"], related_entities=data.get("related_entity_ids", {}),
                references=data.get("source_record_ids", []), content=data,
                units=data.get("units", {}), currency=data.get("currency"),
                business_date=str(data.get("effective_business_date") or request.app.state.clock.effective_date),
                dataset_version=data.get("dataset_version"),
                operational_version=data.get("operational_snapshot_version"),
                freshness=data.get("freshness_state"), access_scope="LOCAL_DEMO",
                latency_ms=float(result.get("latency_ms", 0)), limitations=data.get("limitations", [])))
    latency = round((perf_counter() - started) * 1000, 3)
    return TaskResult(task_id=task.task_id, source=task.source, operation=task.operation,
                      state=State.SUCCESS if evidence else State.EMPTY_RESULT, latency_ms=latency,
                      evidence=evidence, expanded_count=len(arguments) if "from_graph_task" in task.parameters else 0,
                      provider_calls=len(arguments))


def _graph(task: Task, request: Request) -> TaskResult:
    started = perf_counter()
    config = request.app.state.settings
    state = graph_status(request.app.state.db.sql, request.app.state.db.graph, settings=config)
    if state["state"] != "CURRENT":
        return TaskResult(task_id=task.task_id, source=task.source, operation=task.operation,
                          state=State.UNAVAILABLE if state["state"] == "UNAVAILABLE" else State.STALE_SOURCE,
                          error=f"Graph projection {state['state']}")
    provider = GraphProvider(request.app.state.db.graph, projection_id=config.neo4j_projection_id,
                             database=config.neo4j_database, timeout_seconds=config.request_timeout)
    with request.app.state.db.sql.connect() as db:
        result = execute_graph_tool(db, provider, state, task.operation, task.parameters,
                                    effective_date=request.app.state.clock.effective_date)
    latency = round((perf_counter() - started) * 1000, 3)
    if result["state"] != "SUCCESS":
        mapped = State.EMPTY_RESULT if result["state"] == "EMPTY_RESULT" else State.STALE_SOURCE if result["state"] == "STALE_SOURCE" else State.ERROR
        return TaskResult(task_id=task.task_id, source=task.source, operation=task.operation,
                          state=mapped, latency_ms=latency, error=result.get("error_classification"))
    meta = result["evidence"]
    related: dict[str, list[str]] = {}
    for entity in meta.get("related_business_entities", []):
        kind = {"PurchaseOrder": "PURCHASE_ORDER"}.get(entity["entity_type"],
            entity["entity_type"].upper())
        related.setdefault(kind, []).append(entity["canonical_id"])
    item = EvidenceEnvelope(source=Source.GRAPH, task_id=task.task_id,
        evidence_id=meta["evidence_id"],
        related_entities=related,
        references=meta.get("source_record_references", []), content={"nodes": result["nodes"],
            "relationships": result["relationships"], "paths": result["paths"],
            "graph_evidence": meta, "sql_verification": result.get("sql_verification")},
        business_date=request.app.state.clock.effective_date.isoformat(), dataset_version=meta.get("dataset_version"),
        operational_version=state.get("projection_operational_version"),
        projection_version=meta.get("projection_version"), freshness=state["state"],
        latency_ms=latency, limitations=meta.get("limitations", []))
    return TaskResult(task_id=task.task_id, source=task.source, operation=task.operation,
                      state=State.SUCCESS, latency_ms=latency, evidence=[item], provider_calls=1)


def _run(task: Task, request: Request, prior: dict[str, TaskResult], max_expansion: int) -> TaskResult:
    try:
        if task.source == Source.DOCUMENT:
            return _doc(task, request)
        if task.source == Source.SQL:
            return _sql(task, request, prior, max_expansion)
        return _graph(task, request)
    except TimeoutError:
        state = State.TIMEOUT
    except Exception:
        state = State.UNAVAILABLE
    return TaskResult(task_id=task.task_id, source=task.source, operation=task.operation,
                      state=state, error="Retrieval source could not complete")


def orchestrate(plan: Plan, request: Request, trace_id: str, routing_latency_ms: float = 0,
                deadline_at: float | None = None) -> OrchestrationResult:
    validate_plan(plan)
    if not plan.tasks:
        state = State(plan.category) if plan.category in {State.CLARIFICATION_REQUIRED, State.OUT_OF_SCOPE, State.UNSUPPORTED} else State.EMPTY_RESULT
        return OrchestrationResult(state=state, trace_id=trace_id, plan=plan,
            limitations=plan.clarification, routing_latency_ms=routing_latency_ms,
            total_latency_ms=routing_latency_ms)
    started = perf_counter()
    absolute_deadline = min(started + plan.deadline_seconds, deadline_at) if deadline_at is not None else started + plan.deadline_seconds
    version_start = _version(request)
    pending = {task.task_id: task for task in plan.tasks}
    completed: dict[str, TaskResult] = {}
    pool = ThreadPoolExecutor(max_workers=plan.max_parallel)
    active: dict[Any, Task] = {}
    try:
        while pending or active:
            ready = [task for task in pending.values() if set(task.depends_on) <= completed.keys()]
            for task in ready[:max(0, plan.max_parallel - len(active))]:
                if perf_counter() >= absolute_deadline:
                    break
                future = pool.submit(_run, task, request, completed.copy(), plan.max_expansion)
                active[future] = task
                del pending[task.task_id]
            if not active:
                break
            remaining = absolute_deadline - perf_counter()
            if remaining <= 0:
                break
            finished, _ = wait(active, timeout=remaining, return_when=FIRST_COMPLETED)
            if not finished:
                break
            for future in finished:
                task = active.pop(future)
                try:
                    completed[task.task_id] = future.result()
                except FutureTimeout:
                    completed[task.task_id] = TaskResult(task_id=task.task_id, source=task.source,
                        operation=task.operation, state=State.TIMEOUT)
        for task in [*pending.values(), *active.values()]:
            completed[task.task_id] = TaskResult(task_id=task.task_id, source=task.source,
                operation=task.operation, state=State.TIMEOUT, error="Overall deadline reached")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    version_end = _version(request)
    results = [completed[task.task_id] for task in plan.tasks]
    evidence = [item for result in results for item in result.evidence]
    failures = [item for item in results if item.state not in {State.SUCCESS, State.EMPTY_RESULT}]
    if failures and evidence:
        overall = State.PARTIAL
    elif failures:
        overall = failures[0].state
    elif evidence:
        overall = State.SUCCESS
    else:
        overall = State.EMPTY_RESULT
    consistent = version_start == version_end and set(plan.sources) == {Source.SQL}
    limitations = []
    if version_start != version_end:
        limitations.append("Canonical operational version changed during retrieval; source evidence may represent different versions.")
    if len(plan.sources) > 1:
        limitations.append("Cross-source snapshot consistency is not guaranteed; inspect source-specific versions.")
    if any(result.state == State.TIMEOUT for result in results):
        limitations.append("Cancellation is cooperative; a timed-out provider thread may finish after the response.")
    if failures:
        limitations.append("Required retrieval coverage is incomplete; successful source evidence is preserved.")
    retrieval_ms = round((perf_counter() - started) * 1000, 3)
    return OrchestrationResult(state=overall, trace_id=trace_id, plan=plan, tasks=results,
        evidence=evidence, canonical_version_start=version_start, canonical_version_end=version_end,
        snapshot_consistent=consistent, limitations=limitations,
        routing_latency_ms=routing_latency_ms, retrieval_latency_ms=retrieval_ms,
        total_latency_ms=round(routing_latency_ms + retrieval_ms, 3))
