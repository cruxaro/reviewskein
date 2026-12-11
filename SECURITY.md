# Security model

The workspace supports one trust domain on a loopback workstation. The local owner controls the database, services and reviewer provisioning. Roles separate an evaluator's write and run permissions, a reviewer's decision permissions and an auditor's export. A malicious filesystem owner can create another reviewer, rewrite SQLite or replace a runtime. Retain audit head digests out of band. The digest chain detects accidental corruption and changes relative to that anchor.

Web requests require the numeric loopback Host, a signed Strict SameSite session and a per-session token on mutations. Output is HTML-escaped and an explicit CSP restricts embedded resources. SQLite uses bound parameters and appends review decisions under a write transaction. Uploaded contracts and case sizes are bounded. Schema references and regular expressions are disabled. The local model adapter makes no requests to addresses supplied in case data.

Detection covers authored synthetic markers, email-shaped strings and a US tax-ID pattern, including common JSON escaping. Detection is bounded and can miss transformations, encodings, private information outside these patterns or evidence in unsupported formats. Use synthetic exempt data only. Matching output text is withheld, while the input case and author-authored canary remain in the suite and audit export. Treat those artifacts as private.

Grading an inert marker models one test of source/instruction separation. The application uses no model-controlled tools. The example weak revision is an explicit evaluation fixture. Unstructured answers and missing engine output remain separate from successes. Case outcomes do not establish universal model safety or legal compliance.

For a suspected integrity problem, stop evaluation and use an independent audit head to verify the retained export before recovery. Report a suspected vulnerability to the workspace owner using a private channel and avoid including tokens or protected records.
