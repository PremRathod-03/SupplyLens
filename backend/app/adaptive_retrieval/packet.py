"""Question-to-evidence packet pipeline with one bounded correction round."""
from time import perf_counter

from fastapi import Request

from app.adaptive_retrieval.corrective import propose, run
from app.adaptive_retrieval.execute import orchestrate
from app.adaptive_retrieval.fusion import (
    assemble_context,
    associate,
    conflicts,
    coverage,
    deduplicate,
    normalize,
    readiness,
)
from app.adaptive_retrieval.fusion_schemas import (
    CorrectionTrace,
    FusionPacket,
    Readiness,
)
from app.adaptive_retrieval.router import route
from app.adaptive_retrieval.schemas import (
    OrchestrationResult,
    Plan,
    Question,
    State,
    TaskResult,
)


def build_packet(plan: Plan, initial: OrchestrationResult, request: Request,
                 absolute_deadline: float, *, correction_enabled: bool = True) -> FusionPacket:
    started = perf_counter()
    initial_evidence = initial.evidence
    all_results = list(initial.tasks)
    with request.app.state.db.sql.connect() as db:
        valid, quarantine, before = normalize(db, plan, initial_evidence, all_results,
                                               deadline_at=absolute_deadline)
        deduped = deduplicate(valid)
        normalization_ms = (perf_counter() - started) * 1000
        associations = associate(db, deduped)
        issues = conflicts(db, deduped)
        requirements = coverage(plan, deduped, all_results, issues, quarantine)
        initial_requirements = [row.model_copy(deep=True) for row in requirements]
        proposed, reasons = propose(db, plan, requirements) if correction_enabled else ([], [])
    assessment_ms = (perf_counter() - started) * 1000 - normalization_ms
    corrective: list[TaskResult] = []
    history: list[CorrectionTrace] = []
    correction_ms = 0.0
    if proposed and perf_counter() < absolute_deadline:
        correction_started = perf_counter()
        result = run(request, plan, proposed, initial.trace_id, absolute_deadline)
        correction_ms = (perf_counter() - correction_started) * 1000
        if result is not None:
            corrective = result.tasks
            all_results.extend(corrective)
            correction_for = {task.task_id: reason.split(":", 1)[0]
                              for task, reason in zip(proposed, reasons, strict=True)}
            with request.app.state.db.sql.connect() as db:
                valid, quarantine, before = normalize(db, plan, initial_evidence + result.evidence,
                                                       all_results, deadline_at=absolute_deadline)
                deduped = deduplicate(valid)
                associations = associate(db, deduped)
                issues = conflicts(db, deduped)
                requirements = coverage(plan, deduped, all_results, issues, quarantine,
                                        correction_for=correction_for)
            for task, reason, outcome in zip(proposed, reasons, corrective, strict=True):
                history.append(CorrectionTrace(reason=reason, task_id=task.task_id,
                    source=task.source, operation=task.operation, parameters=task.parameters,
                    state=outcome.state, evidence_gained=len(outcome.evidence),
                    provider_calls=outcome.provider_calls, latency_ms=outcome.latency_ms))
    final_readiness = readiness(plan, requirements, deduped)
    budget = request.app.state.settings.evidence_context_budget_tokens
    context, estimated, omitted = assemble_context(deduped, requirements, budget)
    limitations = list(initial.limitations)
    if quarantine:
        limitations.append(f"{len(quarantine)} evidence records were quarantined or excluded by the packet limit.")
    if perf_counter() >= absolute_deadline:
        limitations.append("Overall 45-second deadline reached; no further retrieval was started.")
        if final_readiness == Readiness.READY:
            final_readiness = Readiness.PARTIAL
    if omitted:
        limitations.append(f"{omitted} complete evidence records exceed the estimated context budget; no source passage was truncated.")
        required = {eid for requirement in requirements for eid in requirement.evidence_ids}
        included = {str(item["citation_id"]) for item in context}
        if required - included and final_readiness == Readiness.READY:
            final_readiness = Readiness.PARTIAL
            limitations.append("Required evidence is outside the context packet; readiness downgraded.")
    if any(item.reason == "EVIDENCE_PACKET_LIMIT" for item in quarantine) and final_readiness == Readiness.READY:
        final_readiness = Readiness.PARTIAL
        limitations.append("Evidence packet limit prevents a complete readiness claim.")
    if proposed and not corrective:
        limitations.append("Corrective retrieval was proposed but the remaining overall deadline was insufficient.")
    if any(row.state in {State.TIMEOUT, State.UNAVAILABLE} for row in corrective):
        limitations.append("Corrective retrieval did not complete; valid initial evidence remains available.")
    safe_initial = initial.model_copy(deep=True)
    safe_initial.evidence = []
    for safe_task in safe_initial.tasks:
        safe_task.evidence = []
    safe_corrective = [result.model_copy(deep=True) for result in corrective]
    for safe_task in safe_corrective:
        safe_task.evidence = []
    return FusionPacket(
        trace_id=initial.trace_id, question=plan.question, plan=plan, initial=safe_initial,
        corrective_tasks=safe_corrective, evidence=deduped, quarantined=quarantine,
        associations=associations, coverage=requirements,
        initial_coverage=initial_requirements, conflicts=issues, correction=history,
        readiness=final_readiness, context=context, context_budget_tokens=budget,
        context_estimated_tokens=estimated, context_omitted_evidence=omitted,
        evidence_before_deduplication=before, evidence_after_deduplication=len(deduped),
        provider_calls=sum(task.provider_calls for task in all_results),
        latency_ms={"routing": initial.routing_latency_ms, "initial_retrieval": initial.retrieval_latency_ms,
                    "normalization": round(normalization_ms, 3),
                    "fusion_coverage": round(assessment_ms, 3),
                    "correction": round(correction_ms, 3),
                    "total": round(initial.routing_latency_ms + initial.retrieval_latency_ms +
                                   (perf_counter() - started) * 1000, 3)},
        limitations=limitations,
    )


def fuse_question(body: Question, request: Request, trace_id: str, *,
                  correction_enabled: bool = True, deadline_at: float | None = None,
                  max_parallel: int | None = None) -> FusionPacket:
    started = perf_counter()
    absolute_deadline = min(started + 45, deadline_at) if deadline_at is not None else started + 45
    with request.app.state.db.sql.connect() as db:
        plan = route(db, body.question, request.app.state.clock.effective_date)
    if max_parallel is not None:
        plan.max_parallel = min(plan.max_parallel, max_parallel)
    routing_ms = round((perf_counter() - started) * 1000, 3)
    initial = orchestrate(plan, request, trace_id, routing_ms, deadline_at=absolute_deadline)
    return build_packet(plan, initial, request, absolute_deadline,
                        correction_enabled=correction_enabled)
