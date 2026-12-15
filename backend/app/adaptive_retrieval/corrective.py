"""One-round corrective retrieval using only registered, validated operations."""
from time import perf_counter

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.adaptive_retrieval.execute import orchestrate
from app.adaptive_retrieval.fusion_schemas import CoverageRequirement, CoverageState
from app.adaptive_retrieval.router import validate_plan
from app.adaptive_retrieval.schemas import OrchestrationResult, Plan, Source, Task


def _document_id(db: Connection, plan: Plan) -> str | None:
    for kind, table in (("INVOICE", "invoice"), ("PURCHASE_ORDER", "purchase_order"),
                        ("CONTRACT", "contract")):
        ids = plan.entities.get(kind, [])
        if not ids:
            continue
        identifier = ids[0].split(":")[0]
        row = db.execute(text(f"""SELECT v.document_id FROM document_link_{table} l
          JOIN document_versions v USING(document_id)
          JOIN documents d USING(document_id)
          WHERE l.entity_id=:id AND v.is_current AND v.access_scope='LOCAL_DEMO'
            AND d.document_type=:type
          ORDER BY v.version DESC,v.document_id LIMIT 1"""),
          {"id": identifier, "type": kind}).first()
        if row:
            return str(row[0])
    return None


def propose(db: Connection, plan: Plan, coverage: list[CoverageRequirement]) -> tuple[list[Task], list[str]]:
    """Correct only a specific missing/partial document branch with a changed query/filter/method."""
    tasks: list[Task] = []
    reasons: list[str] = []
    by_id = {task.task_id: task for task in plan.tasks}
    for gap in coverage:
        if len(tasks) >= 3:
            break
        if gap.state not in {CoverageState.MISSING, CoverageState.PARTIALLY_SATISFIED,
                             CoverageState.INVALID}:
            continue
        original = by_id.get(gap.requirement_id)
        if original is None or original.source != Source.DOCUMENT:
            continue
        params = dict(original.parameters)
        identifier = next((value for kind in ("INVOICE", "PURCHASE_ORDER", "CONTRACT", "SUPPLIER")
                           for value in plan.entities.get(kind, [])), None)
        if identifier and identifier not in params["query"]:
            params["query"] = f"{identifier} {params['query']}"[:2000]
        document_id = _document_id(db, plan)
        if document_id:
            params["document_id"] = document_id
        params["top_k"] = min(10, max(int(params.get("top_k", 5)), 8))
        operation = "rrf" if original.operation == "sparse" else "sparse"
        if operation == original.operation and params == original.parameters:
            continue
        task = Task(task_id=f"correction-{len(tasks)+1}", source=Source.DOCUMENT,
                    operation=operation, parameters=params)
        tasks.append(task)
        reasons.append(f"{gap.requirement_id}:{gap.state}:CHANGE_DOCUMENT_METHOD_OR_EXACT_FILTER")
    if not tasks:
        return [], []
    proposed = Plan(plan_id=plan.plan_id + "-CORRECTION", question=plan.question,
        category="DOCUMENT_ONLY", intents=plan.intents, entities=plan.entities,
        sources=[Source.DOCUMENT], tasks=tasks, business_date=plan.business_date,
        access_scope=plan.access_scope, deadline_seconds=plan.deadline_seconds,
        max_parallel=min(plan.max_parallel, 3), max_expansion=plan.max_expansion)
    validate_plan(proposed)
    return tasks, reasons


def run(request: Request, plan: Plan, tasks: list[Task], trace_id: str,
        absolute_deadline: float) -> OrchestrationResult | None:
    if not tasks or len(tasks) > 3 or len(plan.tasks) + len(tasks) > 9:
        return None
    if absolute_deadline - perf_counter() < 0.25:
        return None
    correction = Plan(plan_id=plan.plan_id + "-CORRECTION", question=plan.question,
        category="DOCUMENT_ONLY", intents=plan.intents, entities=plan.entities,
        sources=sorted({task.source for task in tasks}), tasks=tasks,
        business_date=plan.business_date, access_scope=plan.access_scope,
        deadline_seconds=45, max_parallel=min(plan.max_parallel, 3),
        max_expansion=plan.max_expansion)
    validate_plan(correction)
    return orchestrate(correction, request, trace_id, deadline_at=absolute_deadline)
