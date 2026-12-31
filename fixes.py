"""The only file that can change the app. Nothing here runs without a human's yes."""

import json
import sys
import termios

import settings
from tools import (
    APP_ARGUMENT, CLIMBING, ToolError, check_app, get_json, get_metrics, get_recent_changes, get_status, run_kubectl,
)

UNDO = "undo_last_update"
RESTART = "restart"
MEMORY = "change_memory_limit"

MEMORY_UNITS = {"Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "k": 1000, "M": 1000**2, "G": 1000**3}


def ask_human(question):
    """Show the question and wait for a person to type yes."""
    print(question)
    if not sys.stdin.isatty():  # no person at the keyboard, so nobody can approve
        print("Nobody is here to approve this, so the answer is no.")
        return False
    termios.tcflush(sys.stdin, termios.TCIFLUSH)  # forget keys typed before the question
    try:
        return input("Type yes to approve, anything else to refuse: ").strip().lower() == "yes"
    except EOFError:
        return False


def one_line(text):
    """Keep the model's text to one plain line, so it can't fake our question."""
    plain = "".join(c if c.isprintable() else " " for c in str(text))
    return " ".join(plain.split())[:300]


def check_result(app):
    """Wait for the change to finish, then check the app really works."""
    wait = settings.FIX_WAIT_SECONDS
    try:
        run_kubectl("rollout", "status", f"deployment/{app}", f"--timeout={wait}s", timeout=wait + 10)
        finished = True
    except ToolError:
        finished = False
    status = get_status(app)
    answers = status["visit_through_service"] == "answered"
    return {
        "fixed": finished and answers,
        "update_finished": finished,
        "health_page_answers": answers,
        "status": status,
    }


def memory_in_mb(text):
    """Turn a Kubernetes memory size, such as 20Mi or 1Gi, into megabytes."""
    for unit, size in MEMORY_UNITS.items():
        if text.endswith(unit):
            return float(text.removesuffix(unit)) * size / 1024**2
    return float(text) / 1024**2


def ran_out_of_memory(app):
    return any("OOMKilled" in (pod["last_exit"] or "") for pod in get_status(app)["pods"])


# ---------- one plan per fix: (what the human sees, the kubectl command) ----------
# Each plan checks that the fix makes sense, using facts from Kubernetes.

def plan_undo(app):
    # If the newest version runs fine, going back can't help and may do harm.
    # Pods that keep restarting look ready in between, so ready alone isn't enough.
    status = get_status(app)
    all_ready = status["pods_ready"] == status["pods_on_newest_version"] == status["pods_wanted"]
    if all_ready and not any(pod["restarts"] for pod in status["pods"]):
        raise ToolError(
            "blocked: all pods of the newest version are healthy, so the last update "
            "is not the problem. Suggest a fix for the human to do instead."
        )
    recent = get_recent_changes(app)
    target = recent.get("previous_revision")
    if target is None:
        raise ToolError("there is no earlier version to go back to")

    lines = [f"undo the last update of '{app}' (version {recent['current_revision']} -> {target})"]
    if isinstance(recent["changes"], list):
        for change in recent["changes"]:
            now, then = json.dumps(change["after"]), json.dumps(change["before"])
            lines.append(f"  {change['setting']}: {now} -> {then}")
    else:
        lines.append(f"  {recent['changes']}")
    return lines, ["rollout", "undo", f"deployment/{app}", f"--to-revision={target}"]


def plan_restart(app):
    if get_json("deployment", app)["spec"]["replicas"] == 0:
        raise ToolError("blocked: the app is set to 0 pods, so there is nothing to restart")
    if ran_out_of_memory(app):
        raise ToolError(
            "blocked: a pod was killed for using too much memory. Kubernetes already restarted "
            "it, so another restart can't fix the cause"
        )
    lines = [f"restart all pods of '{app}', one at a time", "  settings stay the same"]
    return lines, ["rollout", "restart", f"deployment/{app}"]


def describe_memory(app):
    """Measured memory for the person approving. Blocks the fix if it looks like a leak."""
    try:
        pods = get_metrics(app)["pods"]
    except ToolError as error:
        return [f"  Measured memory: {error}"]
    starts = [start for pod in pods if pod["exists_now"] for start in pod["container_starts"]]
    if sum(start["memory_pattern"] == CLIMBING for start in starts) >= 2:
        raise ToolError(
            "blocked: memory kept climbing in at least 2 container starts, which looks like a "
            "memory leak. A higher limit only delays the next crash. Tell the human the code "
            "probably has a leak that needs fixing"
        )
    lines = ["  Measured memory in MB, oldest to newest (a steady climb suggests a leak):"]
    for pod in pods:
        for start in pod["container_starts"]:
            numbers = " ".join(str(mb) for mb in start["memory_mb_oldest_to_newest"])
            lines.append(f"    {pod['name']}: {numbers}")
    return lines


def plan_memory(app, memory_mb):
    if memory_mb is None:
        raise ToolError("memory_mb is needed for this fix")
    new = int(memory_mb)
    if new > settings.MAX_MEMORY_MB:
        raise ToolError(f"blocked: {new} MB is above the maximum of {settings.MAX_MEMORY_MB} MB")
    if not ran_out_of_memory(app):
        raise ToolError("blocked: no pod was killed for using too much memory")

    containers = get_json("deployment", app)["spec"]["template"]["spec"]["containers"]
    if len(containers) != 1:
        raise ToolError("this fix only works for apps with one container")
    name = containers[0]["name"]
    now = containers[0].get("resources", {}).get("limits", {}).get("memory")
    if now is None:
        raise ToolError("the app has no memory limit to raise")
    if new <= memory_in_mb(now):
        raise ToolError(f"blocked: the limit is {now} now, and it can only be raised")

    lines = [f"raise the memory limit of '{app}'", f"  {name}.memory limit: {now} -> {new}Mi"]
    lines += describe_memory(app)
    return lines, [
        "set", "resources", f"deployment/{app}", f"--containers={name}", f"--limits=memory={new}Mi",
    ]


class Fixer:
    """Applies fixes for one run of the agent, and only after approval."""

    def __init__(self, ask=ask_human):
        self.ask = ask
        self.requests = 0

    def apply_fix(self, app, fix, reason, memory_mb=None):
        check_app(app)
        if self.requests >= settings.MAX_FIXES:
            raise ToolError("no more fixes allowed in this run. Finish your report.")

        # Changes whenever anyone edits the deployment
        version = get_json("deployment", app)["metadata"]["generation"]
        if fix == UNDO:
            lines, command = plan_undo(app)
        elif fix == RESTART:
            lines, command = plan_restart(app)
        elif fix == MEMORY:
            lines, command = plan_memory(app, memory_mb)
        else:
            raise ToolError(f"unknown fix '{fix}'. Allowed: {UNDO}, {RESTART}, {MEMORY}")

        self.requests += 1
        approved = self.ask("\n".join([
            "",
            "=== APPROVAL NEEDED ===",
            f"Cluster: {settings.KUBE_CONTEXT}, namespace {settings.NAMESPACE}",
            f"Fix:     {lines[0]}",
            *lines[1:],
            f"The agent's reason: {one_line(reason)}",
        ]))
        if not approved:
            return {"applied": False, "message": "The human refused. Do not ask again."}

        # The app may have changed while we waited for the answer
        if get_json("deployment", app)["metadata"]["generation"] != version:
            raise ToolError("the app changed while waiting for approval, so nothing was done")

        run_kubectl(*command)
        return {"applied": True, "fix": fix, **check_result(app)}

    def tool(self):
        """The menu entry the AI model sees."""
        return {
            "name": "apply_fix",
            "description": "Ask the human to approve a fix. It is applied only if they say "
            "yes, then the app is checked. It cannot change services.\n"
            f"{UNDO}: put the deployment back to its previous settings.\n"
            f"{RESTART}: replace the pods and keep the settings. This gets a frozen or "
            "stuck app working again now, even if its code needs a real fix later. It does "
            "not help if a setting is wrong or the app ran out of memory.\n"
            f"{MEMORY}: raise the memory limit of an app that was OOMKilled.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app": APP_ARGUMENT,
                    "fix": {"type": "string", "enum": [UNDO, RESTART, MEMORY]},
                    "reason": {"type": "string", "description": "One sentence: why this fixes it"},
                    "memory_mb": {
                        "type": "integer",
                        "description": f"Only for {MEMORY}: the new limit in MB, "
                        f"{settings.MAX_MEMORY_MB} at most",
                    },
                },
                "required": ["app", "fix", "reason"],
            },
            "function": self.apply_fix,
        }
