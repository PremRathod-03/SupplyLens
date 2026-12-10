# Phase 2 scenario simulation

Simulation operates on in-memory inputs derived from the fixed business clock. It calculates baseline, disrupted, and mitigated curves and returns `canonical_state_changed: false`. It does not update shipments, suppliers, demand, inventory ledger, purchase orders, or operational state.

```mermaid
flowchart TD
  Input[Scenario parameters] --> Snapshot[Selected business snapshot]
  Snapshot --> Base[Baseline projection]
  Snapshot --> Disruption[Hypothetical delay or outage]
  Snapshot --> Mitigation[Hypothetical alternative receipt]
  Base --> Compare[Compare curves and shortages]
  Disruption --> Compare
  Mitigation --> Compare
  Compare --> Result[Simulation result]
```

The signature convention processes a receipt before that day's demand. Day zero begins with 40 available units, day 3 receives 60 units in the baseline, day 8 receives them in the delayed case, and day 4 receives a separate 30-unit alternative in the mitigated case.
# Generic scenario simulation

`POST /api/v1/simulate` reads the current PostgreSQL snapshot for the signature preset and feeds actual inventory, shipment and demand facts into the deterministic in-memory projection engine. Shipment delay, supplier outage, demand increase, alternative receipt and combined scenario types use the same isolated signature engine with altered hypothetical parameters. The service returns a simulation identifier, baseline operational version, three curves and `canonical_state_changed: false`; no canonical write is performed.
