# Operate ReviewSkein

## Install and run locally

From the directory holding the release files, verify the recorded hashes and create an isolated environment.

For a source checkout, run `uv sync --locked --python 3.12` and prefix the
commands below with `uv run --locked`. This path lets you traverse the workspace, register an evaluation suite and check the saved decision ledger.

Use the following commands if you already have the archived candidate files.

```sh
shasum -a 256 -c SHA256SUMS
uv venv --python 3.12
uv pip sync --require-hashes reviewskein-runtime.txt
uv pip install --no-deps reviewskein-0.1.0rc1-py3-none-any.whl
source .venv/bin/activate
reviewskein --help
```

Keep the database and actor tokens under a private local directory. Set `--db PATH` before the command to select a workspace. Token files and SQLite databases are created with mode 0600. Keep tokens out of shell history and do not use shell tracing while authenticating. Web sessions use a random 32-byte secret. Restarting with a new secret invalidates browser sessions.

## Configure and run a release

1. From Inventory, register a model, application, suite and policy. The Registration screen accepts JSON. The CLI accepts the same documents via `register KIND FILE`. Export example revision JSON by viewing its inventory page and copying the document body. Sources and canaries should be synthetic.
2. Copy the model reference into the application revision and change the application version for each change in prompt or strategy. Every registered revision keeps its original content.
3. Select the exact application, suite and policy under New evaluation. If a policy requires a baseline, select a passing run from the same application and suite.
4. Inspect the recorded gate reasons and case evidence. Compare against the baseline and replay the pinned inputs as appropriate. Cumulative approval exists on each exact run.
5. Have a reviewer record a rationale. Pending and blocked evaluations cannot be used as approvals. Use `audit` as a reviewer or auditor to export the ledger, or use Export audit in the workspace. Run `verify-audit FILE --head CHECKPOINT` using a previously retained head digest and keep the export private. Verification checks the version 1 envelope, event field types, integer sequence numbers and digest chain. It rejects added fields. Keep the checkpoint separately to detect a replaced or shortened chain.

`reviewskein evaluate APP SUITE POLICY --baseline RUN` returns exit 0 for a passing policy gate, 2 for a failing or inconclusive gate and 1 for an invalid operation. Human release approval uses a separate `show RUN` state. Run files can be backed up while the service is stopped. Use SQLite's backup interface for live backups and test that the exported head is present on restore.

## Verify genuine local inference

The optional llama.cpp adapter calls one loopback process via numeric port. The operator starts a checksum-pinned executable and weights, aliases the loaded model with the exact weights SHA-256 and sets `REVIEWSKEIN_LLAMA_PORT` and `REVIEWSKEIN_LLAMA_IDENTITY` to the running port and registered model revision hash. Third-party binaries have the privileges of the OS user. Keep their tools, external connectors and public listeners disabled. Start one backend at a time.

`scripts/model_check.py` binds the pinned model configuration to a temporary runner for verification. It starts, checks and stops the process, and records original and replayed outcomes independently of whether the app passes. The workspace UI handles deterministic evaluations. Use the CLI for llama runs. No model file is bundled. The native check used llama.cpp b13171 and reused upstream Qwen 2.5 1.5B Instruct Q4_K_M. The weights have an Apache-2.0 license and the runtime has an MIT license. [Qwen model revision](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/tree/91cad51170dc346986eccefdc2dd33a9da36ead9)

## Limits and recovery

The local adapter has bounded input, a 15-second socket timeout per case and no streaming. Runner outages and unusable results appear as inconclusive. Stop a long CLI evaluation with Ctrl-C. It commits a run only after all cases finish. State already committed in SQLite survives process exit. If a run is rejected or replay differs, retain the evidence and evaluate a reviewed application revision.

On a failed login, check the actor's role and token file with the workspace owner. Actor provisioning is tied to local file ownership. Enterprise identity, network service deployment, automated promotion, actor revocation and role federation are outside this candidate's operating model.
