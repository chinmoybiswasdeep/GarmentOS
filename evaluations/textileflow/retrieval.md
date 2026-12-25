# Document search evaluation

Run 2026-12-23T02:48:35+00:00 on macOS-26.6-arm64-arm-64bit. Embedding model BAAI/bge-small-en-v1.5 (quantised ONNX). 26 handbook sections in 5 documents.

The handbook and its questions were written by the same author, for this demo. These scores show the search works on this corpus; they do not predict results on a real factory's documents.

| Mode | Questions | Recall@1 | Recall@3 | Recall@5 | MRR | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|
| vector | 33 | 97.0% | 97.0% | 100.0% | 0.977 | 3.9 | 4.6 |
| text | 33 | 87.9% | 100.0% | 100.0% | 0.939 | 0.8 | 0.9 |
| hybrid | 33 | 90.9% | 100.0% | 100.0% | 0.955 | 4.1 | 4.7 |

Latency is one search from Python, including embedding the question, with the model already loaded.

Best cosine similarity: answerable questions 0.747 to 0.907 (median 0.824); questions the handbook cannot answer 0.529 to 0.739 (median 0.634).

Permissions: 9 searches by roles that may not read the answering department; sections from that department returned: 0.

## Answer outside the top 3 (hybrid)

None.
