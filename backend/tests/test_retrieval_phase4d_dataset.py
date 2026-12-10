"""Integrity checks for the frozen Phase 4D retrieval evaluation set."""

import hashlib
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATASET_PATH = ROOT / "evals" / "retrieval-phase4d.json"


def _dataset() -> dict[str, Any]:
    return json.loads(DATASET_PATH.read_text(encoding="utf-8"))


def _normalized_query(query: str) -> str:
    return re.sub(r"\s+", " ", query.casefold()).strip()


def test_phase4d_question_checksum_is_frozen() -> None:
    dataset = _dataset()
    assert dataset["held_out_frozen"] is True

    canonical_questions = json.dumps(
        dataset["questions"], sort_keys=True, separators=(",", ":")
    ).encode()
    actual = hashlib.sha256(canonical_questions).hexdigest()
    assert dataset["frozen_questions_sha256"] == actual


def test_phase4d_splits_have_unique_queries_and_templates() -> None:
    dataset = _dataset()
    questions = dataset["questions"]
    development = [row for row in questions if row["split"] == "development"]
    held_out = [row for row in questions if row["split"] == "held_out"]

    assert len(questions) == dataset["development_count"] + dataset["held_out_count"]
    assert len(development) == 8
    assert len(held_out) == 28
    assert len({row["question_id"] for row in questions}) == len(questions)
    assert not (
        {row["question_template"] for row in development}
        & {row["question_template"] for row in held_out}
    )
    assert not (
        {_normalized_query(row["query"]) for row in development}
        & {_normalized_query(row["query"]) for row in held_out}
    )


def test_phase4d_labels_keep_source_identity_and_current_scope() -> None:
    dataset = _dataset()
    source_documents = dataset["source_documents"]
    verification = dataset["source_verification"]
    assert verification["canonical_source_records_verified"] == len(source_documents)
    assert verification["labelled_spans_verified_in_current_page_extraction"] == sum(
        len(row["ground_truth"]) for row in dataset["questions"]
    )

    for question in dataset["questions"]:
        assert question["access_scope"] == "LOCAL_DEMO"
        evidence_documents = {row["document_id"] for row in question["ground_truth"]}
        assert set(question["expected_document_ids"]) == evidence_documents
        for evidence in question["ground_truth"]:
            assert evidence["version"] == 1
            assert evidence["page"] >= 1
            assert evidence["document_id"] in source_documents
            source = source_documents[evidence["document_id"]]
            assert source["access_scope"] == "LOCAL_DEMO"
            assert source["source_classification"] == "SYNTHETIC_BASELINE"
            assert source["manifest_sha256"] == source["source_pdf_sha256"]
            assert source["canonical_source_record"]

    assert all(
        not question["ground_truth"]
        for question in dataset["questions"]
        if not question["expected_document_ids"]
    )
    assert {
        row["question_id"] for row in dataset["questions"] if row.get("signature_scenario")
    } == {"H001", "H002", "H003", "H004", "H005"}
