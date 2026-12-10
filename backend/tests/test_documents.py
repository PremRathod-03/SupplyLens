import hashlib
import json
from pathlib import Path

import pytest

from app.documents.service import Rejection, validate_pdf
from app.providers.storage import LocalStorage


def test_generated_development_manifest_has_expected_profile_and_counts():
    root = Path(__file__).resolve().parents[2]
    manifest = json.loads((root / "data/manifests/documents-dev.json").read_bytes())
    assert manifest["document_count"] == 30
    assert manifest["counts"] == {"CONTRACT": 10, "INVOICE": 10, "PURCHASE_ORDER": 10}
    assert manifest["signature"]["fixture"] == "arbor-chair-delay"


def test_pdf_validation_and_content_addressed_storage(tmp_path):
    root = Path(__file__).resolve().parents[2]
    manifest = json.loads((root / "data/manifests/documents-dev.json").read_bytes())
    entry = manifest["documents"][0]
    data = (root / "data/storage/generated/dev" / entry["filename"]).read_bytes()
    assert validate_pdf(data, entry["filename"], "application/pdf") == entry["page_count"]
    storage = LocalStorage(tmp_path)
    key = storage.put(data)
    assert key == hashlib.sha256(data).hexdigest()
    assert storage.get(key) == data
    with pytest.raises(ValueError):
        storage.get("../" + key)


@pytest.mark.parametrize(
    "data,filename,mime",
    [(b"not-pdf", "example.pdf", "application/pdf"), (b"%PDF-1.4", "example.txt", "application/pdf"),
     (b"%PDF-1.4", "example.pdf", "text/plain")],
)
def test_invalid_uploads_are_rejected(data, filename, mime):
    with pytest.raises(Rejection):
        validate_pdf(data, filename, mime)
