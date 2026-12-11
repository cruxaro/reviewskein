# Design

ReviewSkein gives evaluation engineers and reviewers the same release record. An application revision references one immutable model record and includes its complete prompt and parameters. A run also references an immutable suite and policy. A reviewer can reach a failing check, an allowed source quote, the exact revision and the authored expectation from one page.

The evaluator combines locally executed test cases with explicit, deterministic graders. It compiles the output contract with JSON Schema 2020-12. A case can require both a fact and evidence from a named supplied source. The example application is an internal handbook answerer with synthetic handbook excerpts. A compact, deterministic text model keeps the normal installation self-contained. A validated operator-configured llama.cpp runner exercises the same contract in a genuine inference path.

The policy uses required grader categories, minimum coverage, nearest-rank P95 time and an optional response-size budget. Required unknowns, declined execution or missing baseline coverage hold approval. JSON schemas in imported suites reject network or recursive references. The runtime never fetches evidence, package, or model URLs from uploaded configuration.

One SQLite ledger provides immutable revision identities and an audit stream. The atomic write path serializes mutations and stamps each event with its predecessor. Users can export and independently verify the event chain against an externally retained checkpoint. A single-admin workspace supports distinct operator and reviewer credentials. This design fits workstations and one project trust domain.

## Sources

- NIST AI 600-1 informs pre-deployment measurement, release thresholds, provenance and the use of separate review roles. [Generative AI Profile](https://doi.org/10.6028/NIST.AI.600-1)
- Model lifecycle factsheets inform the link between evaluation metrics and the exact asset under review. [IBM model governance](https://www.ibm.com/products/watsonx-governance/model-governance)
- Schema construction and instance validation follow JSON Schema Draft 2020-12. [JSON Schema](https://json-schema.org/draft/2020-12)
