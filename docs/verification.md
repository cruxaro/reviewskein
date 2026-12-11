# Reproduce verification

```sh
uv sync --locked --python 3.12
uv run --locked ruff check src scripts tests
uv run --locked ruff format --check src scripts tests
uv run --locked pytest -q
npm ci --ignore-scripts
npx playwright install chromium
npm run browser
uv build --no-sources
```

Browser checks launch a loopback service and verify the baseline comparison, a redacted exposure, input replay, approval and authenticated audit export. Keyboard focus and compact layout are covered by axe and rendered screenshots. The test browser bypasses CSP solely to inject axe. The service's actual CSP remains enforced in normal workspaces.

Use the separately retained native release verification logs for exact versions and results. The ordinary suite covers authorization, immutable revisions, detached audit verification, duplicate review races, process-exit rollback, unavailable inference, an independent quote oracle and a percentile boundary.

For the genuine model check, run `uv run --locked python scripts/model_check.py LLAMA_SERVER GGUF SHA256 --output report.json`. Use absolute paths to local artifacts. The script reuses a single two-thread CPU worker and records inference wall time, per-case wall time, response bytes, token usage and logical outcomes. Its result can be passing, failed or inconclusive independently of whether the test harness collected genuine evidence. The intentionally weak and lexical evaluations use synthetic sources authored for the project.

Hosted Linux and hosted macOS runs remain open. They should verify browser checks, package install and native llama.cpp integration with the pinned weights. Windows deployment has no verification. Archive and wheel SHA-256 entries and the annotated tag should be checked before distribution.
