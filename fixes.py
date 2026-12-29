"""The only file that can change the app. Nothing here runs without a human's yes."""

import json
import sys

import settings
from tools import APP_ARGUMENT, ToolError, check_app, get_recent_changes, get_status, run_kubectl

UNDO = "undo_last_update"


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


class Fixer:
    """Applies fixes for one run of the agent, and only after approval."""

    def __init__(self, ask=ask_human):
        self.ask = ask
        self.requests = 0

    def apply_fix(self, app, fix, reason):
        check_app(app)
        if fix != UNDO:
            raise ToolError(f"unknown fix '{fix}'. Allowed: {UNDO}")
        if self.requests >= settings.MAX_FIXES:
            raise ToolError("no more fixes allowed in this run. Finish your report.")

        # If the newest version runs fine, going back can't help and may do harm
        status = get_status(app)
        if status["pods_ready"] == status["pods_on_newest_version"] == status["pods_wanted"]:
            raise ToolError(
                "blocked: all pods of the newest version are healthy, so the last update "
                "is not the problem. Suggest a fix for the human to do instead."
            )

        # These facts come from Kubernetes, not from the model
        plan = get_recent_changes(app)
        target = plan.get("previous_revision")
        if target is None:
            raise ToolError("there is no earlier version to go back to")

        question = [
            "",
            "=== APPROVAL NEEDED ===",
            f"Fix:     undo the last update of '{app}'",
            f"Cluster: {settings.KUBE_CONTEXT}, namespace {settings.NAMESPACE}",
            f"Version: {plan['current_revision']} -> back to {target}",
            "This will change:",
        ]
        if isinstance(plan["changes"], list):
            for change in plan["changes"]:
                now, then = json.dumps(change["after"]), json.dumps(change["before"])
                question.append(f"  {change['setting']}: {now} -> {then}")
        else:
            question.append(f"  {plan['changes']}")
        question.append(f"The agent's reason: {one_line(reason)}")

        self.requests += 1
        if not self.ask("\n".join(question)):
            return {"applied": False, "message": "The human refused. Do not ask again."}

        # The app may have changed while we waited for the answer
        if get_recent_changes(app)["current_revision"] != plan["current_revision"]:
            raise ToolError("the app changed while waiting for approval, so nothing was done")

        run_kubectl("rollout", "undo", f"deployment/{app}", f"--to-revision={target}")
        return {"applied": True, "fix": fix, **check_result(app)}

    def tool(self):
        """The menu entry the AI model sees."""
        return {
            "name": "apply_fix",
            "description": "Ask the human to approve a fix. It is applied only if they say "
            "yes, then the app is checked. undo_last_update puts the deployment back to its "
            "previous version. It cannot change services.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app": APP_ARGUMENT,
                    "fix": {"type": "string", "enum": [UNDO]},
                    "reason": {"type": "string", "description": "One sentence: why this fixes it"},
                },
                "required": ["app", "fix", "reason"],
            },
            "function": self.apply_fix,
        }
