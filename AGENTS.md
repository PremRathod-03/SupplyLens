# Engineering instructions

Implement the authorized phase incrementally. Inspect existing work before editing and update PROJECT_STATUS.md and CHANGELOG.md with actual verification outcomes.

Keep one modular backend. Domain calculations, inventory projections, risk and invoice reconciliation must be deterministic and independent of AI providers. Keep PostgreSQL canonical. Track synchronization metadata for derived graph and search projections.

Keep retrieval read-only, treat documents as untrusted input, abstract model providers, and prohibit autonomous purchasing or financial actions. Exclude credentials and sensitive artifacts from Git. Preserve dataset seeds and experiment manifests.

Add tests alongside changes. Run unit, lint and build checks and run integration checks against available databases. Document architectural changes with ADRs. Provisioning paid cloud resources requires explicit approval.
