# ReviewSkein

Evaluate an AI application revision, inspect its evidence, and record a release decision. ReviewSkein keeps models, application configuration, suites, policies, outcomes and decisions in one SQLite workspace. Each run pins the exact input revisions.

## Install and open a workspace

Use Python 3.12 and uv. From source, run `uv sync --locked --no-dev --python 3.12` and prefix each command with `uv run --locked`. To install the candidate wheel, see the [operator guide](docs/operator.md).

Run this sequence in an empty, private directory. Two actor credentials let you exercise the separation between evaluation and review.

```sh
reviewskein init
reviewskein actor analyst operator analyst.token
reviewskein actor reviewer reviewer reviewer.token
REVIEWSKEIN_ACTOR=analyst REVIEWSKEIN_TOKEN="$(cat analyst.token)" reviewskein demo
REVIEWSKEIN_SESSION_KEY="$(openssl rand -hex 32)" reviewskein serve
```

Open [the local workspace](http://127.0.0.1:8046) and sign in with the analyst token. The sample contains two handbook assistant revisions and a suite of six synthetic cases. Compare their outcomes, inspect the failed canary check, then replay the earlier revision. As the reviewer, open the passing run and approve or reject it with a written rationale. High-risk policies require two distinct reviewers.

The [operator guide](docs/operator.md) covers inventory import, evidence export, local inference and restart. [Verification](docs/verification.md) gives the test matrix and reproduction commands. See [security](SECURITY.md) for data and trust boundaries.

A passing gate measures the supplied cases and policy. Release owners remain responsible for deployment decisions and broader assurance.
