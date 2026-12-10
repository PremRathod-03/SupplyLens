# Accepted — Immutable local synthetic baseline

Use SQLAlchemy Core tables, fixed-point INR and timezone-aware events. Pin the initial migration independently from the live metadata. Only the seed transaction writes operational data. Serialize seed runs, require empty canonical tables for first installation, and verify existing contents on replay. Validate cross-row constraints before commit. Treat delayed and alternative deliveries as counterfactual fixture parameters. The graph remains a derived representation.
