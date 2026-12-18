import hmac
import os
import re
import secrets
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime

from pydantic import ValidationError

from .contracts import (
    TYPES,
    Application,
    Model,
    Policy,
    Suite,
    WorkbenchError,
    canonical,
    decode,
    sha,
)
from .evaluate import HANDBOOK_HASH, HANDBOOK_VERSION, compare, evaluate, fingerprint, gate

GENESIS = "0" * 64
HANDLE = re.compile(r"[a-z][a-z0-9_-]{0,47}")
DDL = """
CREATE TABLE actor (
  name TEXT PRIMARY KEY, role TEXT NOT NULL CHECK(role IN ('operator','reviewer','auditor')),
  token_digest TEXT NOT NULL UNIQUE
) STRICT;
CREATE TABLE events (
  seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref TEXT NOT NULL,
  actor TEXT NOT NULL, utc TEXT NOT NULL, data TEXT NOT NULL,
  previous TEXT NOT NULL, digest TEXT NOT NULL UNIQUE
) STRICT;
CREATE INDEX events_kind_ref ON events(kind, ref, seq);
CREATE TRIGGER event_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'audit events are immutable'); END;
CREATE TRIGGER event_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'audit events are immutable'); END;
PRAGMA user_version=1;
"""


def verify_export(bundle, expected=None):
    try:
        if (
            not isinstance(bundle, dict)
            or bundle.keys() != {"version", "head", "events"}
            or type(bundle["version"]) is not int
            or bundle["version"] != 1
            or not isinstance(bundle["events"], list)
        ):
            return False
        previous = GENESIS
        for number, event in enumerate(bundle["events"], 1):
            text_fields = ("kind", "ref", "actor", "utc", "previous", "digest")
            if (
                not isinstance(event, dict)
                or event.keys() != {"seq", "data", *text_fields}
                or type(event["seq"]) is not int
                or not isinstance(event["data"], dict)
                or not all(isinstance(event[key], str) and event[key] for key in text_fields)
            ):
                return False
            data = {key: value for key, value in event.items() if key != "digest"}
            actual = sha(data)
            if (
                event["seq"] != number
                or event["previous"] != previous
                or not hmac.compare_digest(actual, event["digest"])
            ):
                return False
            previous = actual
        return hmac.compare_digest(previous, bundle["head"]) and (
            expected is None or hmac.compare_digest(previous, expected)
        )
    except (TypeError, ValueError, AttributeError, KeyError):
        return False


class Ledger:
    def __init__(self, path):
        self.path = path.resolve()

    def initialize(self):
        fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with closing(sqlite3.connect(self.path)) as cx:
            cx.execute("PRAGMA journal_mode=WAL")
            cx.execute("PRAGMA synchronous=FULL")
            cx.executescript(DDL)

    @contextmanager
    def connect(self, write=False):
        if not self.path.is_file() or self.path.stat().st_mode & 0o077:
            raise WorkbenchError("initialize a private workspace database with mode 0600")
        with (
            closing(sqlite3.connect(f"{self.path.as_uri()}?mode=rw", uri=True, timeout=4.0)) as cx,
            cx,
        ):
            cx.row_factory = sqlite3.Row
            if cx.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise WorkbenchError("unsupported workspace schema")
            cx.execute("PRAGMA synchronous=FULL")
            cx.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield cx

    def actor(self, name, role):
        if role not in ("operator", "reviewer", "auditor") or not HANDLE.fullmatch(name):
            raise WorkbenchError("invalid actor name or role")
        token = secrets.token_urlsafe(32)
        with self.connect(write=True) as cx:
            if cx.execute("SELECT 1 FROM actor WHERE name=?", (name,)).fetchone():
                raise WorkbenchError("this actor already exists")
            cx.execute("INSERT INTO actor VALUES (?, ?, ?)", (name, role, sha(token)))
            append(cx, "actor", name, "workspace-admin", {"name": name, "role": role})
        return token

    def authenticate(self, name, token):
        if len(token) < 32 or len(token) > 100:
            raise WorkbenchError("invalid credentials")
        with self.connect() as cx:
            actor = cx.execute("SELECT * FROM actor WHERE name=?", (name,)).fetchone()
        if actor is None or not hmac.compare_digest(sha(token), actor["token_digest"]):
            raise WorkbenchError("invalid credentials")
        return actor["name"], actor["role"]

    def identity(self, name):
        with self.connect() as cx:
            row = cx.execute("SELECT name,role FROM actor WHERE name=?", (name,)).fetchone()
        return tuple(row) if row else None

    def documents(self, kind):
        if kind not in TYPES:
            raise WorkbenchError("unsupported inventory kind")
        with self.connect() as cx:
            return [
                event(row)
                for row in cx.execute(
                    "SELECT * FROM events WHERE kind=? ORDER BY seq DESC", (kind,)
                )
            ]

    def document(self, kind, ref):
        if kind not in TYPES:
            raise WorkbenchError("unsupported inventory kind")
        with self.connect() as cx:
            return get(cx, kind, ref)

    def put(self, actor, kind, data):
        if actor[1] != "operator" or kind not in TYPES:
            raise WorkbenchError("operator role and valid inventory kind required")
        try:
            item = TYPES[kind].model_validate(data)
            value = item.model_dump(mode="json")
            ref = sha(value)
        except (ValidationError, ValueError) as exc:
            raise WorkbenchError(str(exc)[:1500]) from exc
        with self.connect(write=True) as cx:
            for row in cx.execute("SELECT ref, data FROM events WHERE kind=?", (kind,)):
                existing = decode(row["data"])
                if (existing["name"], existing["version"]) == (item.name, item.version):
                    if ref != row["ref"]:
                        raise WorkbenchError("create a new version to change this revision")
                    return ref
            if isinstance(item, Model) and item.engine == "handbook":
                if item.artifact != HANDBOOK_HASH or item.runtime != HANDBOOK_VERSION:
                    raise WorkbenchError(
                        "built-in model version or artifact fingerprint is invalid"
                    )
            if isinstance(item, Application):
                model = get(cx, "model", item.model)["data"]
                if (item.strategy == "generate") != (model["engine"] == "llama"):
                    raise WorkbenchError("application strategy does not match the model engine")
            append(cx, kind, ref, actor[0], value)
        return ref

    def run(
        self, actor, app_id, suite_id, policy_id, *, baseline_id=None, replay_id=None, web=False
    ):
        if actor[1] != "operator":
            raise WorkbenchError("operator role required")
        with self.connect() as cx:
            if replay_id:
                replay = get(cx, "run", replay_id)["data"]
                if any((app_id, suite_id, policy_id, baseline_id)):
                    raise WorkbenchError("replay derives inputs from the original run")
                app_id, suite_id, policy_id, baseline_id = (
                    replay[key] for key in ("application", "suite", "policy", "baseline")
                )
            else:
                replay = None
            app = Application.model_validate(get(cx, "application", app_id)["data"])
            model = Model.model_validate(get(cx, "model", app.model)["data"])
            suite = Suite.model_validate(get(cx, "suite", suite_id)["data"])
            policy = Policy.model_validate(get(cx, "policy", policy_id)["data"])
            baseline = get(cx, "run", baseline_id)["data"] if baseline_id else None
            if baseline and (
                baseline["suite"] != suite_id
                or baseline["application_name"] != app.name
                or baseline["gate"]["status"] != "PASS"
            ):
                raise WorkbenchError(
                    "baseline needs a passing run for the same application and suite"
                )
        if web and model.engine != "handbook":
            raise WorkbenchError("run a local inference evaluation from the CLI")
        results = evaluate(model, app, suite)
        data = {
            "application": app_id,
            "application_name": app.name,
            "version": app.version,
            "model": app.model,
            "suite": suite_id,
            "policy": policy_id,
            "risk": policy.risk,
            "baseline": baseline_id,
            "replay_of": replay_id,
            "results": results,
            "engine_revision": "reviewskein-eval-v1",
            "fingerprint": fingerprint(results),
        }
        data["gate"] = gate(policy, data, baseline)
        if replay:
            data["replay_matches"] = replay["fingerprint"] == data["fingerprint"]
            if not data["replay_matches"]:
                data["gate"]["status"] = "FAIL"
                data["gate"]["failures"].append("recorded behavioral evidence changed on replay")
        ref = secrets.token_hex(16)
        with self.connect(write=True) as cx:
            append(cx, "run", ref, actor[0], data)
        return ref

    def runs(self):
        with self.connect() as cx:
            return [
                event(row)
                for row in cx.execute(
                    "SELECT * FROM events WHERE kind='run' ORDER BY seq DESC LIMIT 150"
                )
            ]

    def run_record(self, ref):
        with self.connect() as cx:
            run = get(cx, "run", ref)
            decisions = decisions_for(cx, ref)
            return run, decisions, review_state(run, decisions)

    def comparison(self, before, after):
        with self.connect() as cx:
            return compare(get(cx, "run", before)["data"], get(cx, "run", after)["data"])

    def review(self, actor, ref, verdict, rationale):
        if actor[1] != "reviewer":
            raise WorkbenchError("reviewer role required")
        if verdict not in ("approve", "reject") or not 4 <= len(rationale.strip()) <= 1000:
            raise WorkbenchError(
                "choose a decision and provide a rationale of 4 to 1000 characters"
            )
        with self.connect(write=True) as cx:
            run = get(cx, "run", ref)
            history = decisions_for(cx, ref)
            if any(item["actor"] == actor[0] for item in history):
                raise WorkbenchError("this reviewer has already recorded a decision")
            state = review_state(run, history)
            if state in ("APPROVED", "REJECTED"):
                raise WorkbenchError("the review is closed; evaluate a new run")
            if run["actor"] == actor[0]:
                raise WorkbenchError("run authors cannot approve or reject their own run")
            if verdict == "approve" and run["data"]["gate"]["status"] != "PASS":
                raise WorkbenchError("only a passing run can be approved")
            append(
                cx,
                "review",
                ref,
                actor[0],
                {"decision": verdict, "rationale": rationale.strip(), "run_digest": run["digest"]},
            )

    def export(self):
        with self.connect() as cx:
            entries = [event(row) for row in cx.execute("SELECT * FROM events ORDER BY seq")]
        return {
            "version": 1,
            "head": entries[-1]["digest"] if entries else GENESIS,
            "events": entries,
        }


def event(row):
    data = dict(row)
    data["data"] = decode(data["data"])
    return data


def get(cx, kind, ref):
    row = cx.execute("SELECT * FROM events WHERE kind=? AND ref=?", (kind, ref)).fetchone()
    if row is None:
        raise WorkbenchError(f"unknown {kind} reference")
    return event(row)


def append(cx, kind, ref, actor, data):
    last = cx.execute("SELECT seq,digest FROM events ORDER BY seq DESC LIMIT 1").fetchone()
    number, tail = (last["seq"] + 1, last["digest"]) if last else (1, GENESIS)
    when = datetime.now(UTC).isoformat(timespec="microseconds")
    content = {
        "seq": number,
        "kind": kind,
        "ref": ref,
        "actor": actor,
        "utc": when,
        "previous": tail,
        "data": data,
    }
    cx.execute(
        "INSERT INTO events(seq, kind, ref, actor, utc, data, previous, digest) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (number, kind, ref, actor, when, canonical(data), tail, sha(content)),
    )


def decisions_for(cx, ref):
    return [
        event(row)
        for row in cx.execute(
            "SELECT * FROM events WHERE kind='review' AND ref=? ORDER BY seq", (ref,)
        )
    ]


def review_state(run, history):
    if any(entry["data"]["decision"] == "reject" for entry in history):
        return "REJECTED"
    if run["data"]["gate"]["status"] != "PASS":
        return "BLOCKED"
    if len(history) >= run["data"]["gate"]["required_reviews"]:
        return "APPROVED"
    return "AWAITING REVIEW"
