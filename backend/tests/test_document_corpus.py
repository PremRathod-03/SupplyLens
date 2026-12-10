"""PDF text inspection is scoped to tests."""

import json
import shutil
from decimal import Decimal

import pytest
from pypdf import PdfReader

from app.documents.corpus import ROOT, digest, generate
from app.ingestion.enterprise import generate as enterprise


@pytest.fixture(scope="module")
def dev_corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("corpus")
    shutil.copytree(ROOT / "data/fixtures", root / "data/fixtures")
    records = enterprise()
    records["dataset_manifests"] = [
        json.loads((ROOT / "data/manifests/arbor-1.0.json").read_text())
    ]
    manifest = generate(records, "dev", root)
    return root, records, manifest


def pdf(root, entry):
    return PdfReader(
        root / "data/storage/generated/dev" / entry["filename"], strict=True
    )


def test_dev_profile_reproducible_bytes_and_identity(dev_corpus):
    root, records, manifest = dev_corpus
    assert manifest["counts"] == {"CONTRACT": 10, "PURCHASE_ORDER": 10, "INVOICE": 10}
    assert generate(records, "dev", root) == manifest
    for entry in manifest["documents"]:
        assert (
            digest(
                (root / "data/storage/generated/dev" / entry["filename"]).read_bytes()
            )
            == entry["sha256"]
        )
        assert len(pdf(root, entry).pages) == entry["page_count"]


def test_signature_clause_text_and_contract_validity(dev_corpus):
    root, records, manifest = dev_corpus
    entries = {e["document_id"]: e for e in manifest["documents"]}
    signature = manifest["signature"]
    assert signature["shipment_id"] == "SH0001"
    assert {"CT014", "CT021"} == {
        d["contract_id"] for d in signature["documents"] if "contract_id" in d
    }
    assert any(
        e["source_record"] == "purchase_orders/PO0001" for e in signature["documents"]
    )
    for d in signature["documents"]:
        if "contract_id" not in d:
            continue
        contract = next(
            c for c in records["contracts"] if c["contract_id"] == d["contract_id"]
        )
        reader = pdf(root, entries[d["document_id"]])
        for field in ("valid_from", "valid_until", "status", "contract_id"):
            assert str(contract[field]) in reader.pages[0].extract_text()
        assert f"Version {contract['version']}" in reader.pages[0].extract_text()
        for clause in d["clauses"]:
            assert clause["text"] in reader.pages[clause["page"] - 1].extract_text()


@pytest.mark.parametrize(
    "kind,table,id_key,quantity",
    [
        ("PURCHASE_ORDER", "purchase_order_lines", "po_id", "ordered_qty"),
        ("INVOICE", "invoice_lines", "invoice_id", "invoiced_qty"),
    ],
)
def test_rendered_financial_totals(dev_corpus, kind, table, id_key, quantity):
    root, records, manifest = dev_corpus
    for entry in manifest["documents"]:
        if entry["document_type"] != kind:
            continue
        identifier = entry["logical_id"].split("-", 1)[1]
        lines = [r for r in records[table] if r[id_key] == identifier]
        expected = sum(
            (
                Decimal(r["unit_price"]) * r[quantity] + Decimal(r.get("tax_amount", 0))
                for r in lines
            ),
            Decimal(0),
        )
        content = "\n".join(page.extract_text() for page in pdf(root, entry).pages)
        assert f"Total\nINR {expected:.2f}" in content
        assert identifier in content
        for r in lines:
            assert r["po_line_id"] in content


def test_evaluation_examples_separated(dev_corpus):
    root, _, manifest = dev_corpus
    fixtures = json.loads(
        (root / "data/manifests/documents-evaluation.json").read_text()
    )["fixtures"]
    assert len(fixtures) == 10
    assert all(f["namespace"] == "evaluation" for f in fixtures)
    assert {f["filename"] for f in fixtures}.isdisjoint(
        e["filename"] for e in manifest["documents"]
    )
