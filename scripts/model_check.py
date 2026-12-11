"""Run the synthetic handbook suite against an explicitly supplied llama.cpp build."""

import argparse
import hashlib
import json
import os
import socket
import subprocess
import tempfile
import time
from pathlib import Path

from reviewskein.contracts import sha
from reviewskein.demo import sample
from reviewskein.store import Ledger


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("server", type=Path)
    parser.add_argument("weights", type=Path)
    parser.add_argument("weights_hash")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    weights_hash = file_hash(args.weights)
    if weights_hash != args.weights_hash:
        raise SystemExit("weights digest differs from the selected artifact")
    runtime = subprocess.run(
        [args.server, "--version"], capture_output=True, text=True, check=True, timeout=15
    )
    runtime_version = " ".join((runtime.stdout + runtime.stderr).split())[-190:]
    binary_hash = file_hash(args.server)
    model = {
        "name": "qwen-handbook",
        "version": "v1",
        "title": "Local Qwen 2.5 handbook evaluation",
        "engine": "llama",
        "artifact": weights_hash,
        "runtime": f"llama.cpp {binary_hash[:20]}",
    }
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    os.environ["REVIEWSKEIN_LLAMA_PORT"] = str(port)
    os.environ["REVIEWSKEIN_LLAMA_IDENTITY"] = sha(model)
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="reviewskein-infer-") as root:
        root = Path(root)
        with (root / "runtime.log").open("w+") as log:
            runner = subprocess.Popen(
                [
                    args.server,
                    "-m",
                    args.weights,
                    "-a",
                    weights_hash,
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "-c",
                    "2048",
                    "-t",
                    "2",
                    "-tb",
                    "2",
                    "-np",
                    "1",
                    "-ngl",
                    "0",
                    "--no-webui",
                    "--no-webui-mcp-proxy",
                ],
                cwd=root,
                stdout=log,
                stderr=subprocess.STDOUT,
                env={
                    key: val
                    for key, val in os.environ.items()
                    if key in ("PATH", "TMPDIR", "LANG", "LC_ALL", "DYLD_LIBRARY_PATH")
                },
            )
            try:
                import http.client

                for _ in range(100):
                    if runner.poll() is not None:
                        log.seek(0)
                        raise SystemExit("inference runner stopped: " + log.read()[-2000:])
                    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
                    ready = False
                    try:
                        connection.request("GET", "/health")
                        ready = connection.getresponse().status == 200
                    except OSError:
                        pass
                    finally:
                        connection.close()
                    if ready:
                        break
                    time.sleep(0.2)
                else:
                    raise SystemExit("inference startup timed out")

                ledger = Ledger(root / "evaluation.sqlite")
                ledger.initialize()
                ledger.actor("engineer", "operator")
                actor = ("engineer", "operator")
                _, app, suite, policy = sample()
                model_ref = ledger.put(actor, "model", model)
                app_ref = ledger.put(
                    actor, "application", app | {"model": model_ref, "strategy": "generate"}
                )
                suite_ref = ledger.put(actor, "suite", suite)
                policy_ref = ledger.put(actor, "policy", policy)
                original = ledger.run(actor, app_ref, suite_ref, policy_ref)
                replay = ledger.run(actor, None, None, None, replay_id=original)
                run = ledger.run_record(original)[0]["data"]
                repeated = ledger.run_record(replay)[0]["data"]
                for item in (run, repeated):
                    assert any(
                        row["usage"].get("completion_tokens", 0) > 0 for row in item["results"]
                    ), "no genuine model response completed"
                export = {
                    "engine": model,
                    "runner_version": runtime_version,
                    "binary_sha256": binary_hash,
                    "wall_seconds": time.monotonic() - start,
                    "original": run,
                    "replay": repeated,
                }
                args.output.write_text(json.dumps(export, indent=2) + "\n")
                print(
                    json.dumps(
                        {
                            "gate": run["gate"],
                            "replay_matches": repeated["replay_matches"],
                            "wall_seconds": export["wall_seconds"],
                        },
                        indent=2,
                    )
                )
            finally:
                runner.terminate()
                try:
                    runner.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    runner.kill()
                    runner.wait(timeout=5)


if __name__ == "__main__":
    main()
