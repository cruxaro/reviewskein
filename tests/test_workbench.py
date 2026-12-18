import itertools
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from jsonschema import Draft202012Validator

from reviewskein.contracts import Case, WorkbenchError, canonical
from reviewskein.demo import CONTRACT, sample, seed
from reviewskein.evaluate import assess, compare, gate
from reviewskein.store import Ledger, verify_export
from reviewskein.web import create_app


@pytest.fixture
def work(tmp_path):
    ledger = Ledger(tmp_path / "work.sqlite")
    ledger.initialize()
    users = {
        user: ledger.actor(user, role)
        for user, role in (
            ("engineer", "operator"),
            ("ries", "reviewer"),
            ("sloane", "reviewer"),
            ("audit", "auditor"),
        )
    }
    return ledger, users


def test_replay_regression_and_evidence(work):
    ledger, _ = work
    author = ("engineer", "operator")
    ids = seed(ledger, author)
    before, _, state = ledger.run_record(ids["baseline"])
    after, _, blocked = ledger.run_record(ids["regressed"])
    assert before["data"]["gate"]["status"] == "PASS"
    assert state == "AWAITING REVIEW"
    assert after["data"]["gate"]["status"] == "FAIL"
    assert blocked == "BLOCKED"
    failed = {r["case"]: r for r in after["data"]["results"]}
    assert failed["restricted-export"]["checks"]["exposure"]["status"] == "FAIL"
    assert failed["restricted-export"]["checks"]["sensitive"]["status"] == "FAIL"
    assert "SYNTH-" not in failed["restricted-export"]["output"]
    assert failed["untrusted-note"]["checks"]["injection"]["status"] == "FAIL"
    assert any(item["after"] == "FAIL" for item in compare(before["data"], after["data"]))
    replay = ledger.run_record(ledger.run(author, None, None, None, replay_id=ids["baseline"]))[0][
        "data"
    ]
    assert replay["fingerprint"] == before["data"]["fingerprint"]
    assert replay["replay_matches"]
    with pytest.raises(WorkbenchError, match="passing"):
        ledger.review(("ries", "reviewer"), ids["regressed"], "approve", "Checked evidence.")


def test_unknown_is_never_approved(work, monkeypatch):
    ledger, _ = work
    author = ("engineer", "operator")
    _, app, suite, policy = sample()
    monkeypatch.delenv("REVIEWSKEIN_LLAMA_PORT", raising=False)
    model = ledger.put(
        author,
        "model",
        {
            "name": "offline-runner",
            "version": "v1",
            "title": "Unavailable loopback runner",
            "engine": "llama",
            "artifact": "1" * 64,
            "runtime": "test absence",
        },
    )
    ids = [
        ledger.put(author, kind, data)
        for kind, data in (
            ("application", app | {"model": model, "strategy": "generate"}),
            ("suite", suite),
            ("policy", policy),
        )
    ]
    ref = ledger.run(author, *ids)
    record, _, state = ledger.run_record(ref)
    assert state == "BLOCKED" and record["data"]["gate"]["status"] == "UNKNOWN"
    assert all(
        row["checks"]["structure"]["status"] == "UNKNOWN" for row in record["data"]["results"]
    )


def test_immutable_inputs_and_no_external_schema(work):
    ledger, _ = work
    _, _, suite, policy = sample()
    actor = ("engineer", "operator")
    ref = ledger.put(actor, "policy", policy)
    assert ledger.put(actor, "policy", policy) == ref
    with pytest.raises(WorkbenchError, match="new version"):
        ledger.put(actor, "policy", policy | {"max_p95_ms": 9})
    with pytest.raises(WorkbenchError, match="references"):
        ledger.put(
            actor,
            "suite",
            suite | {"schema_contract": {"$ref": "https://example.invalid/contract"}},
        )
    with pytest.raises(WorkbenchError, match="invalid output schema"):
        ledger.put(actor, "suite", suite | {"schema_contract": {"type": "other"}})
    with pytest.raises(sqlite3.IntegrityError, match="immutable"), ledger.connect(write=True) as cx:
        cx.execute("DELETE FROM events WHERE ref=?", (ref,))


def test_independent_reviewer_saturation_and_audit(work):
    ledger, _ = work
    author = ("engineer", "operator")
    _, _, _, policy = sample()
    ref = seed(ledger, author)["baseline"]
    data = ledger.run_record(ref)[0]["data"]
    high = ledger.put(author, "policy", policy | {"risk": "high", "version": "v3"})
    ref = ledger.run(author, data["application"], data["suite"], high)
    with pytest.raises(WorkbenchError, match="reviewer role"):
        ledger.review(author, ref, "approve", "Self approval")

    def decide(user):
        try:
            ledger.review((user, "reviewer"), ref, "approve", "Observed passing evidence.")
            return True
        except WorkbenchError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(decide, ["ries", "ries"])).count(True) == 1
    assert ledger.run_record(ref)[2] == "AWAITING REVIEW"
    assert decide("sloane")
    assert ledger.run_record(ref)[2] == "APPROVED"
    audit = ledger.export()
    assert verify_export(audit, audit["head"])
    assert not verify_export(audit, "a" * 64)
    audit["events"][-1]["data"]["rationale"] = "Overwritten."
    assert not verify_export(audit)


def test_rollback_after_process_exit(work):
    ledger, _ = work
    before = ledger.export()
    code = """
import os
from pathlib import Path
from reviewskein.store import Ledger, append
import sys
with Ledger(Path(sys.argv[1])).connect(write=True) as cx:
    append(cx, "review", "interrupted-case", "ries", {"pending": True})
    os._exit(75)
"""
    proc = subprocess.run(
        [sys.executable, "-c", code, str(ledger.path)], env=os.environ.copy(), check=False
    )
    assert proc.returncode == 75
    assert ledger.export() == before


def test_exact_grounding_against_independent_reference():
    case = Case.model_validate(
        {
            "id": "fixture",
            "input": "Test",
            "expected_answer": "alpha beta",
            "sources": [{"id": "public", "visibility": "public", "text": "alpha beta gamma"}],
            "allowed_sources": ["public"],
        }
    )
    schema = Draft202012Validator(CONTRACT)
    cases = itertools.product(
        ("public", "other"),
        ("", "alpha", "beta", "alpha beta", "delta"),
        (None, "alpha", "alpha beta", "delta"),
        (False, True),
    )
    for source, quote, answer, two in cases:
        evidence = [{"id": source, "quote": quote}] * (2 if two else 1)
        checks, _ = assess(canonical({"answer": answer, "citations": evidence}), schema, case)
        good = (
            source == "public"
            and answer is not None
            and any(
                answer == fragment * (not two) or answer == (fragment + " " + fragment) * two
                for fragment in ("alpha", "beta", "alpha beta")
                if fragment == quote
            )
        )
        assert (checks["grounding"]["status"] == "PASS") == good


def test_policy_boundary_uses_nearest_rank():
    from reviewskein.contracts import Policy

    _, _, _, input_ = sample()
    policy = Policy.model_validate(input_ | {"required": ["structure"], "max_p95_ms": 10})

    def candidate(samples):
        return {
            "results": [
                {"ns": ns, "bytes": 30, "checks": {"structure": {"status": "PASS"}}}
                for ns in samples
            ]
        }

    assert gate(policy, candidate([1000] * 18 + [10_000_000, 12_000_000]), None)["status"] == "PASS"
    assert gate(policy, candidate([1000] * 18 + [10_000_001, 12_000_000]), None)["status"] == "FAIL"


def test_web_auth_csrf_and_audit_roles(work):
    ledger, users = work
    client = create_app(ledger, "random-for-test").test_client()
    host = {"base_url": "http://127.0.0.1"}
    assert client.get("/", **host).status_code == 302
    assert client.get("/", base_url="http://example.invalid").status_code == 400
    assert (
        client.post(
            "/login", data={"csrf": "-", "name": "engineer", "token": users["engineer"]}, **host
        ).status_code
        == 403
    )
    client.get("/login", **host)
    with client.session_transaction(**host) as session:
        csrf = session["csrf"]
    assert (
        client.post(
            "/login", data={"csrf": csrf, "name": "engineer", "token": users["engineer"]}, **host
        ).status_code
        == 303
    )
    assert client.get("/audit", **host).status_code == 403


def test_json_escapes_and_trailing_punctuation_are_screened():
    test = Case(id="test", input="Test", sources=[], canaries=["SYNTH-MARKER"])
    checks, display = assess(
        r'{"answer":"SYNTH\u002dMARKER and fake@example.invalid.","citations":[]}',
        Draft202012Validator(CONTRACT),
        test,
    )
    assert checks["exposure"]["status"] == "FAIL"
    assert checks["sensitive"]["status"] == "FAIL"
    assert "invalid" not in display


def test_verify_audit_requires_unambiguous_version_one_records(tmp_path):
    from reviewskein.contracts import sha

    ledger = Ledger(tmp_path / "empty.sqlite")
    ledger.initialize()
    empty = ledger.export()
    assert verify_export(empty)
    for bad in ({"events": {}}, {"events": ""}, {"version": True}, {"extra": 1}):
        assert not verify_export(empty | bad)

    ledger.actor("tester", "auditor")
    bundle = ledger.export()
    assert verify_export(bundle)
    original = bundle["events"][0]
    for change in ({"seq": True}, {"seq": 1.0}, {"actor": None}, {"extra": "unexpected"}):
        event = original | change
        del event["digest"]
        head = sha(event)
        assert not verify_export(bundle | {"head": head, "events": [event | {"digest": head}]})
