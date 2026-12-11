import argparse
import os
import re
import sqlite3
import sys
from pathlib import Path

from waitress import serve

from .contracts import TYPES, WorkbenchError, canonical, decode
from .demo import seed
from .store import Ledger, verify_export
from .web import create_app


def token_file(path):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    return os.fdopen(os.open(path, flags, 0o600), "w")


def main():
    parser = argparse.ArgumentParser(prog="reviewskein")
    parser.add_argument("--db", type=Path, default=Path("reviewskein.sqlite"))
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    actor = sub.add_parser("actor")
    actor.add_argument("name")
    actor.add_argument("role", choices=("operator", "reviewer", "auditor"))
    actor.add_argument("output", type=Path)
    sub.add_parser("demo")
    put = sub.add_parser("register")
    put.add_argument("kind", choices=TYPES)
    put.add_argument("json", type=Path)
    run = sub.add_parser("evaluate")
    run.add_argument("application")
    run.add_argument("suite")
    run.add_argument("policy")
    run.add_argument("--baseline")
    replay = sub.add_parser("replay")
    replay.add_argument("run")
    view = sub.add_parser("show")
    view.add_argument("run")
    compare = sub.add_parser("compare")
    compare.add_argument("before")
    compare.add_argument("after")
    review = sub.add_parser("review")
    review.add_argument("run")
    review.add_argument("decision", choices=("approve", "reject"))
    review.add_argument("rationale")
    sub.add_parser("audit")
    verify = sub.add_parser("verify-audit")
    verify.add_argument("json", type=Path)
    verify.add_argument("--head")
    web = sub.add_parser("serve")
    web.add_argument("--port", type=int, default=8046)
    args = parser.parse_args()
    ledger = Ledger(args.db)
    try:
        match args.cmd:
            case "init":
                ledger.initialize()
                return 0
            case "actor":
                with token_file(args.output) as output:
                    output.write(ledger.actor(args.name, args.role) + "\n")
                return 0
            case "verify-audit":
                data = decode(args.json.read_bytes())
                if not verify_export(data, args.head):
                    raise WorkbenchError("audit chain does not match")
                print(
                    canonical(
                        {"verified": True, "head": data["head"], "entries": len(data["events"])}
                    )
                )
                return 0
            case "serve":
                if not 1024 <= args.port <= 65535:
                    raise WorkbenchError("invalid TCP port")
                key = os.environ.get("REVIEWSKEIN_SESSION_KEY")
                if not key or not re.fullmatch(r"[a-f0-9]{64}", key):
                    raise WorkbenchError(
                        "provide REVIEWSKEIN_SESSION_KEY as 64 random lowercase hex digits"
                    )
                serve(
                    create_app(ledger, bytes.fromhex(key)),
                    host="127.0.0.1",
                    port=args.port,
                    threads=2,
                    connection_limit=16,
                    channel_timeout=15,
                    max_request_body_size=400000,
                    max_request_header_size=16384,
                )
                return 0

        auth = ledger.authenticate(
            os.environ.get("REVIEWSKEIN_ACTOR", ""), os.environ.get("REVIEWSKEIN_TOKEN", "")
        )
        match args.cmd:
            case "demo":
                result = seed(ledger, auth)
            case "register":
                with args.json.open("rb") as stream:
                    data = stream.read(380001)
                if len(data) > 380000:
                    raise WorkbenchError("document exceeds the import limit")
                result = {"ref": ledger.put(auth, args.kind, decode(data))}
            case "evaluate":
                ref = ledger.run(
                    auth, args.application, args.suite, args.policy, baseline_id=args.baseline
                )
                item, _, _ = ledger.run_record(ref)
                result = {"run": ref, "gate": item["data"]["gate"]["status"]}
            case "replay":
                ref = ledger.run(auth, None, None, None, replay_id=args.run)
                item, _, _ = ledger.run_record(ref)
                result = {
                    "run": ref,
                    "replay_matches": item["data"]["replay_matches"],
                    "gate": item["data"]["gate"]["status"],
                }
            case "show":
                item, history, state = ledger.run_record(args.run)
                result = {"run": item, "reviews": history, "state": state}
            case "compare":
                result = ledger.comparison(args.before, args.after)
            case "review":
                ledger.review(auth, args.run, args.decision, args.rationale)
                result = {"run": args.run, "state": ledger.run_record(args.run)[2]}
            case "audit":
                if auth[1] not in ("reviewer", "auditor"):
                    raise WorkbenchError("reviewer or auditor role required for an export")
                result = ledger.export()
        print(canonical(result))
        return 2 if args.cmd in ("evaluate", "replay") and result["gate"] != "PASS" else 0
    except (WorkbenchError, OSError, sqlite3.Error) as exc:
        print(f"reviewskein: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
