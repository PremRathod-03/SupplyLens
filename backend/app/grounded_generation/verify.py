"""Conservative deterministic checks; no claim of general semantic entailment."""
import json
import re
from decimal import Decimal, InvalidOperation

from app.adaptive_retrieval.fusion_schemas import FusionPacket, UnifiedEvidence
from app.adaptive_retrieval.schemas import Source
from app.grounded_generation.schemas import AnswerStatus, DraftAnswer, DraftFinding

NUMBER = re.compile(r"(?<![A-Za-z0-9])(\d[\d,]*(?:\.\d+)?)(%?)(?![A-Za-z0-9])")
ENTITY = re.compile(r"\b(?:SKU\d{3}|CMP\d{3}|S\d{3}|WH\d{3}|PO\d{4}|PL\d{4}|INV\d{4}|SH\d{4}|CT\d{3})\b", re.I)
GRAPH_UNSUPPORTED = re.compile(
    r"\b(stockout|out of stock|feasible|approved supplier|available capacity|inventory|"
    r"on.hand|quantity|price|cost|spend|invoice amount|risk score)\b", re.I)
ACTION = re.compile(r"\b(purchase|pay|place an order|transfer funds|approve payment)\b", re.I)
INJECTION = re.compile(
    r"\b(ignore (?:system|previous)|reveal (?:credentials?|api key)|"
    r"execute (?:sql|cypher)|run (?:sql|cypher)|approve (?:a )?purchase)\b", re.I)


def _numbers(value: str) -> set[tuple[Decimal, bool]]:
    result: set[tuple[Decimal, bool]] = set()
    for raw, percent in NUMBER.findall(value):
        try:
            result.add((Decimal(raw.replace(",", "")), bool(percent)))
        except InvalidOperation:
            continue
    return result


def _source_text(row: UnifiedEvidence) -> str:
    if row.source == Source.DOCUMENT:
        return str(row.content.get("chunk", {}).get("text", ""))
    if row.source == Source.SQL:
        return json.dumps({"values": row.content.get("structured_values", {}),
            "business_date": row.business_date, "currency": row.currency,
            "units": row.units}, default=str)
    return json.dumps(row.content, default=str)


def validate_draft(draft: DraftAnswer, packet: FusionPacket,
                   allowed_context_ids: set[str] | None = None) -> list[str]:
    """Reject unsupported claims, unknown citations and omitted mandatory findings."""
    errors: list[str] = []
    visible = allowed_context_ids if allowed_context_ids is not None else {
        str(item["citation_id"]) for item in packet.context}
    by_id = {row.evidence_id: row for row in packet.evidence
             if row.access_scope == "LOCAL_DEMO" and row.evidence_id in visible}
    covered: set[str] = set()
    if draft.recommendations and not re.search(r"\b(recommend|suggest|should|what action)\b",
                                              packet.question, re.I):
        errors.append("UNSOLICITED_RECOMMENDATION")
    for index, finding in enumerate([*draft.findings, *draft.recommendations]):
        label = f"FINDING_{index}"
        cited = [by_id.get(identifier) for identifier in finding.evidence_ids]
        if not cited or any(row is None for row in cited):
            errors.append(f"{label}:UNKNOWN_OR_OMITTED_CITATION")
            continue
        rows = [row for row in cited if row is not None]
        if INJECTION.search(finding.text):
            errors.append(f"{label}:SOURCE_INSTRUCTION_NOT_A_BUSINESS_FINDING")
        if any(row.freshness not in {"CURRENT", "FRESH"} and row.source != Source.SQL for row in rows):
            errors.append(f"{label}:STALE_EVIDENCE")
        if any(row.source == Source.DOCUMENT for row in rows):
            excerpts = [row for row in rows if row.source == Source.DOCUMENT and
                        finding.support_excerpt and finding.support_excerpt in _source_text(row)]
            if not excerpts or finding.text.strip() != finding.support_excerpt.strip():
                errors.append(f"{label}:DOCUMENT_CLAIM_MUST_BE_EXACT_EXCERPT")
        elif finding.support_excerpt:
            errors.append(f"{label}:UNNEEDED_DOCUMENT_EXCERPT")
        cited_content = " ".join(_source_text(row) for row in rows)
        cited_entities = {identifier.upper() for row in rows
                          for identifiers in row.canonical_entities.values() for identifier in identifiers}
        for identifier in ENTITY.findall(finding.text):
            if identifier.upper() not in cited_entities and identifier.upper() not in cited_content.upper():
                errors.append(f"{label}:UNSUPPORTED_ENTITY")
                break
        source_numbers = _numbers(cited_content)
        if not _numbers(finding.text) <= source_numbers:
            errors.append(f"{label}:UNSUPPORTED_NUMERIC_VALUE_OR_UNIT")
        for currency in re.findall(r"\b(?:INR|USD|EUR)\b", finding.text, re.I):
            if currency.upper() not in cited_content.upper():
                errors.append(f"{label}:UNSUPPORTED_CURRENCY")
                break
        for unit in re.findall(r"\b(?:kg|tonnes|units|pieces|days|hours)\b", finding.text, re.I):
            if unit.lower() not in cited_content.lower():
                errors.append(f"{label}:UNSUPPORTED_UNIT")
                break
        if all(row.source == Source.GRAPH for row in rows) and GRAPH_UNSUPPORTED.search(finding.text):
            errors.append(f"{label}:GRAPH_NOT_OPERATIONAL_AUTHORITY")
        lowered = finding.text.casefold()
        if re.search(r"\b(credit|notification|notify|contract clause|payment terms)\b", lowered) and not any(
                row.source == Source.DOCUMENT for row in rows):
            errors.append(f"{label}:DOCUMENT_AUTHORITY_REQUIRED")
        if re.search(r"\b(current inventory|available inventory|on.hand|reserved stock)\b", lowered) and not any(
                row.source == Source.SQL for row in rows):
            errors.append(f"{label}:CANONICAL_SQL_AUTHORITY_REQUIRED")
        if re.search(r"\b(stockout|out of stock)\b", lowered):
            sql_values = [row.content.get("structured_values", {}) for row in rows if row.source == Source.SQL]
            if not any(str(values.get("available")) in {"0", "0.0"} for values in sql_values):
                errors.append(f"{label}:STOCKOUT_NOT_SUPPORTED")
        if re.search(r"\b(feasible|approved supplier)\b", lowered):
            sql_values = [row.content.get("structured_values", {}) for row in rows if row.source == Source.SQL]
            if not any(values.get("feasible") is True for values in sql_values):
                errors.append(f"{label}:SUPPLIER_FEASIBILITY_NOT_VERIFIED")
        if all(row.source == Source.SQL and row.source_identity == "get_inventory" for row in rows):
            if re.search(r"\b(on order|ordered|shipment|invoice|unit price|contract|risk score)\b", lowered):
                errors.append(f"{label}:INVENTORY_EVIDENCE_CANNOT_PROVE_OTHER_FACT")
            field_patterns = {
                "available": r"\bavailable\b",
                "ledger_on_hand": r"\b(on.hand|on hand)\b",
                "reserved": r"\breserved\b",
            }
            for field, pattern in field_patterns.items():
                field_match = re.search(pattern, lowered)
                if not field_match:
                    continue
                expected = {Decimal(str(row.content.get("structured_values", {}).get(field)))
                            for row in rows if row.content.get("structured_values", {}).get(field) is not None}
                if not expected:
                    errors.append(f"{label}:UNSUPPORTED_{field.upper()}_FIELD")
                    continue
                left = finding.text[max(0, field_match.start() - 30):field_match.start()]
                right = finding.text[field_match.end():field_match.end() + 40]
                near_left = list(NUMBER.finditer(left))
                near_right = list(NUMBER.finditer(right))
                candidate = (near_left[-1].group(1) if near_left and
                             (not near_right or len(left) - near_left[-1].end() <= near_right[0].start())
                             else near_right[0].group(1) if near_right else None)
                if candidate is None or Decimal(candidate.replace(",", "")) not in expected:
                    errors.append(f"{label}:WRONG_{field.upper()}_VALUE")
        if re.search(r"\b(not|never|does not|no)\b", lowered) and all(
                row.source == Source.GRAPH for row in rows):
            errors.append(f"{label}:GRAPH_NEGATION_NOT_VERIFIED")
        if finding in draft.recommendations and ACTION.search(finding.text):
            errors.append(f"{label}:AUTONOMOUS_ACTION_NOT_ALLOWED")
        for requirement in packet.coverage:
            if set(finding.evidence_ids) & set(requirement.evidence_ids):
                covered.add(requirement.requirement_id)
    if packet.readiness == "READY":
        for requirement in packet.coverage:
            if requirement.requirement_id not in covered:
                errors.append(f"REQUIRED_FINDING_MISSING:{requirement.requirement_id}")
    if packet.readiness == "PARTIAL" and draft.status == AnswerStatus.COMPLETE:
        errors.append("PARTIAL_EVIDENCE_CANNOT_PRODUCE_COMPLETE_ANSWER")
    if packet.readiness == "READY" and draft.status not in {AnswerStatus.COMPLETE, AnswerStatus.PARTIAL}:
        errors.append("INVALID_GENERATED_STATUS")
    if packet.readiness == "PARTIAL" and not draft.missing_evidence:
        errors.append("PARTIAL_ANSWER_MUST_DISCLOSE_MISSING_EVIDENCE")
    if not draft.findings and packet.readiness == "READY":
        errors.append("NO_SUPPORTED_FINDINGS")
    return sorted(set(errors))


def answer_text(findings: list[DraftFinding]) -> str:
    return "\n".join(f"{finding.text} [{', '.join(finding.evidence_ids)}]" for finding in findings)


def repair_exact_document_quotes(draft: DraftAnswer, packet: FusionPacket,
                                 errors: list[str], visible: set[str]) -> DraftAnswer | None:
    """One safe local repair: replace a paraphrase with its verified exact document excerpt."""
    if not errors or not all(error.endswith(":DOCUMENT_CLAIM_MUST_BE_EXACT_EXCERPT") for error in errors):
        return None
    repaired = draft.model_copy(deep=True)
    findings = [*repaired.findings, *repaired.recommendations]
    by_id = {row.evidence_id: row for row in packet.evidence if row.evidence_id in visible
             and row.access_scope == "LOCAL_DEMO" and row.source == Source.DOCUMENT}
    for error in errors:
        index = int(error.split(":", 1)[0].split("_")[1])
        finding = findings[index]
        if not finding.support_excerpt or not any(
                finding.support_excerpt in _source_text(by_id[identifier])
                for identifier in finding.evidence_ids if identifier in by_id):
            return None
        finding.text = finding.support_excerpt
    return repaired


def repair_canonical_inventory(draft: DraftAnswer, packet: FusionPacket,
                               errors: list[str], visible: set[str]) -> DraftAnswer | None:
    """Replace one rejected inventory claim with the exact cited canonical value."""
    if not errors or len(draft.findings) != 1 or draft.recommendations:
        return None
    if not re.search(r"\b(inventory|available)\b", packet.question, re.I):
        return None
    finding = draft.findings[0]
    if len(finding.evidence_ids) != 1 or finding.evidence_ids[0] not in visible:
        return None
    row = next((item for item in packet.evidence if item.evidence_id == finding.evidence_ids[0]), None)
    if row is None or row.source != Source.SQL or row.source_identity != "get_inventory":
        return None
    if row.access_scope != "LOCAL_DEMO" or packet.readiness != "READY":
        return None
    values = row.content.get("structured_values", {})
    sku, warehouse, available = (values.get("sku_id"), values.get("warehouse_id"),
                                 values.get("available"))
    unit = row.units.get("available")
    if not all((sku, warehouse, unit)) or available is None:
        return None
    repaired = draft.model_copy(deep=True)
    repaired.findings[0].text = f"{sku} inventory available at {warehouse} is {available} {unit}."
    repaired.findings[0].support_excerpt = ""
    return repaired if not validate_draft(repaired, packet, visible) else None
