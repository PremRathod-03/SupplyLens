# Engineering instructions

Implement the authorized phase incrementally. Inspect existing work before editing and update PROJECT_STATUS.md and CHANGELOG.md with actual verification outcomes.

Keep one modular backend. Domain calculations, inventory projections, risk and invoice reconciliation must be deterministic and independent of AI providers. Keep PostgreSQL canonical. Track synchronization metadata for derived graph and search projections.

Keep retrieval read-only, treat documents as untrusted input, abstract model providers, and prohibit autonomous purchasing or financial actions. Exclude credentials and sensitive artifacts from Git. Preserve dataset seeds and experiment manifests.

Add tests alongside changes. Run unit, lint and build checks and run integration checks against available databases. Document architectural changes with ADRs. Provisioning paid cloud resources requires explicit approval.

## Official GitHub and milestone policy

The official repository is `https://github.com/PremRathod-03/SupplyLens.git`. Use the verified Git identity `Prem Rathod <premrathod36505@gmail.com>` for commits. Preserve legitimate history, create exactly one milestone commit for each completed phase or subphase, push the existing branch without force-pushing, and never add AI co-author attribution or contributor entries. Before each milestone commit, inspect remotes, branch and status, scan staged files for secrets and sensitive artifacts, verify the commit SHA locally, push to the appropriate existing branch, and verify the remote commit. Keep credentials, local `.env` files, generated private storage and other sensitive artifacts out of Git. Apply this policy from Phase 4C onward.
