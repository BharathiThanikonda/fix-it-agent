"""Read-only tools the agent can use to look at an app running in Docker."""

import json
import subprocess

# The agent may only look at these containers
ALLOWED_APPS = {"demo"}
MAX_LOG_LINES = 50
MAX_LOG_CHARS = 3000


def run_docker(args):
    """Run one docker command. Returns (worked, output)."""
    try:
        result = subprocess.run(
            ["docker", *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,  # apps often write logs to stderr
            text=True,
            errors="replace",
            timeout=10,
        )
    except FileNotFoundError:
        return False, "docker is not installed"
    except subprocess.TimeoutExpired:
        return False, "docker took longer than 10 seconds"
    return result.returncode == 0, result.stdout.strip()


def get_status(app):
    """Say whether the app's container is running, and how it stopped if not."""
    if app not in ALLOWED_APPS:
        return {"error": f"not allowed to look at '{app}'"}

    worked, output = run_docker(["inspect", "--type", "container", app])
    if not worked:
        return {"error": output.removeprefix("[]").strip()}

    info = json.loads(output)[0]
    state = info["State"]
    return {
        "app": app,
        "image": info["Config"]["Image"],
        "status": state["Status"],
        "exit_code": None if state["Running"] else state["ExitCode"],
        "out_of_memory": state["OOMKilled"],
        "restarts": info["RestartCount"],
    }


def get_logs(app, lines=20):
    """Return the last few log lines from the app's container."""
    if app not in ALLOWED_APPS:
        return {"error": f"not allowed to look at '{app}'"}

    lines = max(1, min(int(lines), MAX_LOG_LINES))
    worked, output = run_docker(["logs", "--tail", str(lines), app])
    if not worked:
        return {"error": output}

    return {"app": app, "logs": output[-MAX_LOG_CHARS:]}


APP_ARGUMENT = {"type": "string", "description": "The app's container name"}

# The menu the AI model sees. It reads the descriptions to choose a tool.
TOOLS = [
    {
        "name": "get_status",
        "description": "Check if an app is running. If it stopped, shows the exit "
        "code and whether it ran out of memory.",
        "parameters": {
            "type": "object",
            "properties": {"app": APP_ARGUMENT},
            "required": ["app"],
        },
        "function": get_status,
    },
    {
        "name": "get_logs",
        "description": "Read the last log lines of an app, running or stopped.",
        "parameters": {
            "type": "object",
            "properties": {
                "app": APP_ARGUMENT,
                "lines": {
                    "type": "integer",
                    "description": f"How many lines, 1 to {MAX_LOG_LINES}. Default 20.",
                },
            },
            "required": ["app"],
        },
        "function": get_logs,
    },
]


if __name__ == "__main__":
    print(get_status("demo"))
    print(get_logs("demo"))
