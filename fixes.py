"""The only file that can change the app. Nothing here runs without a human's yes."""

import json
import sys

import settings
from tools import (
    APP_ARGUMENT, ToolError, check_app, get_json, get_recent_changes, get_status, run_kubectl,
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
    try:
        return input("Type yes to approve, anything else to refuse: ").strip().lower() == "yes"
    except EOFError:
        return False


def one_line(text):
    """Keep the model's text to one plain line, so it can't fake our question."""
    plain = "".join(c if c.isprintable() else " " for c in str(text))
    return " ".join(plain.split())[:300]


def app_answers(app):
    """Visit the app's health page through its service, like a user would."""
    path = f"/api/v1/namespaces/{settings.NAMESPACE}/services/{app}:80/proxy/health"
    try:
        run_kubectl("get", "--raw", path)
        return True
    except ToolError:
        return False


def check_result(app):
    """Wait for the change to finish, then check the app really works."""
    wait = settings.FIX_WAIT_SECONDS
    try:
        run_kubectl("rollout", "status", f"deployment/{app}", f"--timeout={wait}s", timeout=wait + 10)
        finished = True
    except ToolError:
        finished = False
    answers = app_answers(app)
    status = get_status(app)
    return {
        "fixed": finished and answers and status["pods_the_service_can_reach"] > 0,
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


# ---------- one plan per fix: (what the human sees, the kubectl command) ----------
# Each plan checks that the fix makes sense, using facts from Kubernetes.

def plan_undo(app):
    # If the newest version runs fine, going back can't help and may do harm
    status = get_status(app)
    if status["pods_ready"] == status["pods_on_newest_version"] == status["pods_wanted"]:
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
    lines = [f"restart all pods of '{app}', one at a time", "  settings stay the same"]
    return lines, ["rollout", "restart", f"deployment/{app}"]


def plan_memory(app, memory_mb):
    if memory_mb is None:
        raise ToolError("memory_mb is needed for this fix")
    new = int(memory_mb)
    if new > settings.MAX_MEMORY_MB:
        raise ToolError(f"blocked: {new} MB is above the maximum of {settings.MAX_MEMORY_MB} MB")
    if not any("OOMKilled" in (pod["last_exit"] or "") for pod in get_status(app)["pods"]):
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
            f"{RESTART}: replace the pods and keep the settings. Only helps if the app is "
            "stuck, not if a setting is wrong.\n"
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
