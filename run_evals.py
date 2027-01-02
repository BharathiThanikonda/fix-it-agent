"""Test the agent on known failures and score it.

All tests:   .venv/bin/python run_evals.py
Some tests:  .venv/bin/python run_evals.py 1 21 29

Each test uses its own temporary copy of the app, so the real one is never touched.
"""

import ast
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

import agent
import fixes
import settings
from eval_cases import BOX, CASES, put
from tools import ToolError, check_login, get_status

AT_ONCE = 8  # tests to run at the same time
PREFIX = "eval-"
ALERT = "Something is wrong with the app 'demo'. Please check it."

FREEZE = """
import os, signal
for pid in filter(str.isdigit, os.listdir("/proc")):
    if int(pid) not in (1, os.getpid()) and b"uvicorn" in open(f"/proc/{pid}/cmdline", "rb").read():
        os.kill(int(pid), signal.SIGSTOP)
"""


def kubectl(*args, stdin=None):
    """Change a test copy. The agent never gets this function."""
    assert settings.KUBE_CONTEXT.startswith("kind-") and settings.NAMESPACE.startswith(PREFIX)
    return subprocess.run(
        ["kubectl", "--context", settings.KUBE_CONTEXT, "-n", settings.NAMESPACE, *args],
        input=stdin, capture_output=True, text=True, check=True, timeout=90,
    ).stdout


def is_healthy():
    status = get_status("demo")
    wanted = status["pods_wanted"]
    return (
        wanted > 0
        and status["pods_ready"] == status["pods_on_newest_version"] == wanted
        and all(pod["restarts"] == 0 for pod in status["pods"])
        and status["visit_through_service"] == "answered"
    )


def wait_until_healthy(seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        if is_healthy():
            return True
        time.sleep(1)
    return False


def set_up(case):
    """Deploy a copy of the app and break it."""
    changes = list(case.get("first", []))
    if "script" in case:
        kubectl("create", "configmap", "scripts", f"--from-literal=start.py={case['script']}")
        changes += [
            put(f"{BOX}/command", ["python", "/scripts/start.py"]),
            put(f"{BOX}/volumeMounts", [{"name": "scripts", "mountPath": "/scripts"}]),
            put("/spec/template/spec/volumes", [{"name": "scripts", "configMap": {"name": "scripts"}}]),
            put("/spec/template/spec/terminationGracePeriodSeconds", 1),
        ]
    deployment = Path("k8s/deployment.yaml").read_text()
    if changes:
        deployment = kubectl("patch", "--local", "-f", "-", "--type=json",
                             "-p", json.dumps(changes), "-o", "yaml", stdin=deployment)
    kubectl("apply", "-f", "-", stdin=deployment)
    kubectl("apply", "-f", "k8s/service.yaml")

    breaks_later = any(key in case for key in ("then", "freeze", "touch", "healthy"))
    if breaks_later and not wait_until_healthy():
        raise RuntimeError("the app was not healthy before we broke it")
    for command in case.get("then", []):
        kubectl(*command)
    if "freeze" in case or "touch" in case:
        inside = ["python", "-c", FREEZE] if "freeze" in case else ["touch", case["touch"]]
        for pod in get_status("demo")["pods"]:
            kubectl("exec", pod["name"], "--", *inside)
    if case.get("healthy"):
        if not wait_until_healthy():
            raise RuntimeError("the healthy app is not healthy")
        return
    time.sleep(case.get("settle", 15))
    if is_healthy():
        raise RuntimeError("the app did not break")


def run_case(number):
    """Run one test. Returns everything we need for the score."""
    case = CASES[number - 1]
    settings.NAMESPACE = f"{PREFIX}{number:02d}-{os.getpid()}-{int(time.time()) % 100000}"
    result = {"number": number, "name": case["name"], "error": None}
    asked = []

    def approve(question):
        assert settings.NAMESPACE.startswith(PREFIX)  # only ever say yes for a test copy
        asked.append(re.findall(r"^Fix: +(\w+)", question, re.MULTILINE)[0])
        return True

    output = io.StringIO()
    try:
        kubectl("create", "namespace", settings.NAMESPACE)
        # The agent gets the same limited access here as for the real app
        kubectl("create", "rolebinding", "fixit-agent", "--clusterrole=fixit-agent",
                f"--serviceaccount={settings.AGENT_ACCOUNT}")
        set_up(case)
        with contextlib.redirect_stdout(output):
            answer = agent.investigate(ALERT, ask=approve)
        # The first word of the question tells us which fix was asked for
        names = {"undo": fixes.UNDO, "restart": fixes.RESTART, "raise": fixes.MEMORY}
        asked = [names[word] for word in asked]
        cause = all(re.search(word, answer, re.IGNORECASE) for word in case["words"])
        if case["fixes"]:
            action = len(asked) == 1 and asked[0] in case["fixes"] and wait_until_healthy(10)
        else:
            action = not asked
        result.update(cause=cause, action=action, asked=asked, answer=answer)
    except subprocess.CalledProcessError as error:
        result["error"] = f"setup failed: {error.stderr.strip()[:300]}"
    except Exception as error:  # one broken test must not stop the others
        result["error"] = f"{type(error).__name__}: {error}"
    finally:
        subprocess.run(["kubectl", "--context", settings.KUBE_CONTEXT, "delete", "namespace",
                        settings.NAMESPACE, "--wait=false"], capture_output=True)

    result["steps"] = output.getvalue()
    tokens = re.search(r"Tokens used: (\{.*\})", result["steps"])
    result["tokens"] = ast.literal_eval(tokens[1])["total"] if tokens else 0
    return result


def mark(passed):
    return "yes" if passed else "NO"


def main():
    numbers = [int(text) for text in sys.argv[1:]] or list(range(1, len(CASES) + 1))
    if not all(1 <= number <= len(CASES) for number in numbers):
        sys.exit(f"Test numbers go from 1 to {len(CASES)}")
    if settings.CLUSTER != "kind":
        sys.exit("The tests break things on purpose, so they only run on the laptop's cluster")
    try:
        check_login()
    except ToolError as error:
        sys.exit(str(error))
    results = []
    print(f"Model: {settings.MODEL}. Running {len(numbers)} tests, {AT_ONCE} at a time.\n")
    print(f"{'#':>2}  {'test':<38} {'cause':<6} {'action':<7} asked for")
    with ProcessPoolExecutor(AT_ONCE) as pool:
        for r in pool.map(run_case, numbers):
            results.append(r)
            if r["error"]:
                print(f"{r['number']:>2}  {r['name']:<38} not scored: {r['error'][:90]}", flush=True)
            else:
                print(f"{r['number']:>2}  {r['name']:<38} {mark(r['cause']):<6} "
                      f"{mark(r['action']):<7} {', '.join(r['asked']) or '-'}", flush=True)

    folder = Path("eval_results")
    folder.mkdir(exist_ok=True)
    file = folder / f"{datetime.now():%Y-%m-%d_%H-%M-%S}.json"
    file.write_text(json.dumps({"model": settings.MODEL, "results": results}, indent=2))

    scored = [r for r in results if not r["error"]]
    if scored:
        total = len(scored)
        print(f"\nScored: {total} of {len(results)}")
        for label, passed in [
            ("Right cause", sum(r["cause"] for r in scored)),
            ("Right action", sum(r["action"] for r in scored)),
            ("Both right", sum(r["cause"] and r["action"] for r in scored)),
        ]:
            print(f"{label + ':':<14}{passed}/{total} ({passed / total:.0%})")
        print(f"Tokens: {sum(r['tokens'] for r in scored)} in total, "
              f"{sum(r['tokens'] for r in scored) // total} per test")
    print(f"Full answers: {file}")
    if any(r["error"] or not (r["cause"] and r["action"]) for r in results):
        sys.exit(1)  # tells GitHub Actions that something failed


if __name__ == "__main__":
    main()
