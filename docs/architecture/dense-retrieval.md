# Dense retrieval

Dense search embeds the bounded query, filters authorized current child chunks in SQL, then ranks persisted pgvector embeddings by cosine distance (`similarity = 1 - distance`). It returns child evidence and provenance. Historical runs and restricted scopes are excluded before candidate selection.

```mermaid
flowchart LR
 Q[Query] --> B[BGE query embedding]
 B --> SQL[pgvector cosine search]
 SQL --> C[Authorized current child chunks]
 C --> P[Child evidence + parent reference]
```
