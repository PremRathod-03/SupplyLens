# Synthetic data strategy

The default Arbor baseline uses seed 42, generator 1.0 and reference date 2026-10-01 in Asia/Kolkata. The locked Faker version supplies fictional names. Identifiers, commercial dates, prices and lead times derive from stable sequences and a private random generator. Demand varies with product, location and weekday. Receipts split across deliveries and invoices can settle parts of a receipt.

A local development or test database accepts one baseline. The seed transaction locks the manifest table, checks for pre-existing rows, inserts in foreign-key order, validates the result, then publishes the manifest. Replaying a matching version verifies its contents. To try a different seed or reference date, use a separate empty local database with DATASET_SEED and DATASET_REFERENCE_DATE set before migration and seeding. The checked-in anomaly examples refer to the default baseline.

The SHA-256 digest covers all canonical non-manifest rows sorted by table name and primary key, with timestamps normalized to UTC and monetary values serialized to two decimals. Manifest metadata avoids self-reference. No personal, financial or confidential source data is used. Documents, outbox and projection cursors start empty.
