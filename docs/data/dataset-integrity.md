# Dataset integrity

Run `make validate-data` against the installed database. The validator reads each canonical table and reconstructs the expected dataset from the pinned generator. Any content mismatch fails verification. The manifest records the independent SQL checks for approved sourcing, shipment and receipt limits, chronological consistency, receipt ledger matching, cumulative physical balances, closing snapshots, assembly direction, invoice supplier and price matching, and total billed quantities.

A BOM graph is acyclic because all generated edges go from finished goods to components. Every normal business write in this phase occurs through the validated seed transaction. Direct administrative SQL can bypass application-level cross-row checks. Before introducing incremental write paths, they must enforce equivalent invariants under concurrency.

The anomaly file identifies six existing operational exceptions and three attempted invoice submissions. Invoice price and quantity discrepancies are separate reconciliation inputs. The duplicate invoice is a rejection case covered by PostgreSQL uniqueness and a rollback-only test.
