# Bengaluru dining chair disruption

At the close of 1 October 2026, SKU023 has 45 chairs on hand and five reserved at WH001. Each of the following 30 days has ten units of unreserved demand. Baseline order PO0001, line PL0001, and shipment SH0001 source 60 chairs from S014 for day 3. Contract CT014 requires delay notification within 24 hours. S021 is an approved source with a four-day lead time and weekly capacity of 67 units.

Day 1 is the day after the reference date. Include receipts before calculating the closing balance. On day 5 the baseline closes at 40 + 60 − 50 = 50. Moving that receipt to day 8 creates ten units of unmet demand on day 5, the first shortage. Adding a separate 30-unit receipt on day 4 leaves 20 on day 5. These alternatives live in data/fixtures/arbor-chair-delay.json. Negative projected balances denote unmet demand. The physical ledger remains nonnegative.
