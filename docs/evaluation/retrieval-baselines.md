# Retrieval baseline evaluation

`evals/retrieval-baseline.json` is a small independently labelled seed set. Labels are grounded in canonical source spans and are not generated from retrieval output. The initial operational verification used representative S014, SKU023 and SH0001 queries; S014 and SKU023 returned lexical hits, while SH0001 returned no BM25 hit and is recorded as a genuine failure. Formal 30–50 question metrics remain a follow-up because the seed set is intentionally not presented as a complete benchmark.
