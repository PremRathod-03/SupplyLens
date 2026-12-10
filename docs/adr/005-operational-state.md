# Accepted — Immutable baseline and operational state

The Phase 1 checksum and manifest remain immutable reference data. Phase 2 stores a separate operational version and event history. Event application advances the version and does not rewrite the original manifest. Simulation reads a selected version and returns hypothetical results without canonical writes.
