# Document corpus

The baseline profile contains 30 supplier contracts, 400 purchase orders, and 600 supplier invoices, for 1,030 PDFs. The dev profile contains 10 documents per category and always includes the S014/S021 chair-delay signature records. The full profile is generated with make generate-documents PROFILE=full and the rapid profile with make generate-documents PROFILE=dev.

data/manifests/documents-1.0.json records 1,030 baseline records and data/manifests/documents-dev.json records 30. Evaluation-only records are separated in data/manifests/documents-evaluation.json. Generated binary storage is ignored by Git.
