"""Read-only tools the agent can use to look at an app on Kubernetes."""

import json
import re
import shlex
import subprocess
from urllib.parse import quote

import settings

# The agent may only look at these apps
ALLOWED_APPS = {"demo"}
MAX_LOG_LINES = 50
MAX_LOG_CHARS = 3000
MAX_WARNINGS = 10
MAX_OTHER_EVENTS = 5
MAX_MINUTES = 60
MAX_METRIC_PODS = 5
MAX_POINTS = 8
MB = 1024**2
CLIMBING = "kept climbing to the end, typical of a memory leak"
NEW_LOGIN = f"A person must run: CLUSTER={settings.CLUSTER} .venv/bin/python make_login.py"


class ToolError(Exception):
    """A tool could not do its job. The message is sent to the model."""


# ---------- helpers ----------

def run_kubectl(*args, timeout=10):
    """Run one kubectl command as the agent's own account, and return its output."""
    # Without this file we stop. We never use your own login instead
    if not settings.AGENT_LOGIN.exists():
        raise ToolError(f"The agent has no login file. {NEW_LOGIN}")
    command = [
        "kubectl", "--kubeconfig", str(settings.AGENT_LOGIN), "--context", settings.AGENT_CONTEXT,
        "--namespace", settings.NAMESPACE, *args,
    ]
    try:
        result = subprocess.run(
            command, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError:
        raise ToolError("kubectl is not installed")
    except subprocess.TimeoutExpired:
        raise ToolError(f"kubectl took longer than {timeout} seconds")
    if result.returncode != 0:
        if "Unauthorized" in result.stderr or "must be logged in" in result.stderr:
            raise ToolError(f"The agent's login has expired. {NEW_LOGIN}")
        raise ToolError(hide_secrets(result.stderr.strip())[:300])
    return result.stdout


def check_login():
    """Stop unless we are logged in as the agent's own limited account."""
    user = json.loads(run_kubectl("auth", "whoami", "-o", "json"))["status"]["userInfo"]["username"]
    if user != f"system:serviceaccount:{settings.AGENT_ACCOUNT}":
        raise ToolError(f"The agent is logged in as the wrong account. {NEW_LOGIN}")


def get_json(*args):
    return json.loads(run_kubectl("get", *args, "-o", "json"))


def check_app(app):
    if app not in ALLOWED_APPS:
        raise ToolError(f"not allowed to look at '{app}'")


def get_pods(app):
    return get_json("pods", "-l", f"app={app}")["items"]


SECRET_WORDS = r"(?:password|passwd|pwd|secret|token|credential|api[_-]?key|private[_-]?key)"
SECRET_NAME = re.compile(r"pass|pwd|secret|token|key|credential|auth|dsn", re.IGNORECASE)
SECRET_PATTERNS = [
    # postgres://user:PASSWORD@host
    (re.compile(r"(://[^:/\s@]*:)[^@\s]+(?=@)"), r"\1(hidden)"),
    # Bearer TOKEN
    (re.compile(r"(\bbearer\s+)[^\s\"']+", re.IGNORECASE), r"\1(hidden)"),
    # --password PASSWORD
    (re.compile(rf"(--?[\w-]*{SECRET_WORDS}[\w-]*\s+)[^\s\"']+", re.IGNORECASE), r"\1(hidden)"),
    # password=PASSWORD or "password": "PASSWORD"
    (re.compile(rf"({SECRET_WORDS}[\w-]*[\"']?\s*[=:]\s*[\"']?)[^\s\"',&]+", re.IGNORECASE),
     r"\1(hidden)"),
]


def hide_secrets(text):
    """Replace anything that looks like a password or key with (hidden)."""
    for pattern, replacement in SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def describe_env(env):
    """Show one environment variable, without its value if it may be secret."""
    if "valueFrom" in env:
        return f"(comes from {', '.join(env['valueFrom'])})"
    if SECRET_NAME.search(env["name"]):
        return "(hidden)"
    return hide_secrets(env.get("value", ""))


def describe_probe(probe):
    if not probe:
        return None
    http = probe.get("httpGet")
    if http:
        return f"GET {http.get('path', '/')} on port {http['port']}"
    return "not an HTTP check"


def describe_container(container):
    """The settings of one container that matter when something breaks."""
    command = container.get("command", []) + container.get("args", [])
    return {
        "image": container["image"],
        "command": hide_secrets(shlex.join(command)) or "(default from the image)",
        "ports": [port["containerPort"] for port in container.get("ports", [])],
        "env": {env["name"]: describe_env(env) for env in container.get("env", [])},
        "env_from": hide_secrets(json.dumps(container.get("envFrom", []))),
        "resources": container.get("resources", {}),
        "readiness_check": describe_probe(container.get("readinessProbe")),
        "liveness_check": describe_probe(container.get("livenessProbe")),
    }


# ---------- tools ----------

def describe_pod(pod):
    containers = pod["status"].get("containerStatuses", [])
    status = pod["status"]["phase"]
    last_exit = None
    for container in containers:
        state = container.get("state", {})
        problem = state.get("waiting") or state.get("terminated")
        if problem:
            status = problem.get("reason", status)
        ended = container.get("lastState", {}).get("terminated") or state.get("terminated")
        if ended:
            last_exit = f"{ended.get('reason')}, exit code {ended['exitCode']}"
    if pod["metadata"].get("deletionTimestamp"):
        status = "Terminating"
    return {
        "name": pod["metadata"]["name"],
        "status": status,
        "ready": bool(containers) and all(c["ready"] for c in containers),
        "restarts": sum(c["restartCount"] for c in containers),
        "last_exit": last_exit,
    }


def visit_app(app):
    """Open the app's health page through its service, like a user would."""
    try:
        port = get_json("service", app)["spec"]["ports"][0]["port"]
        path = f"/api/v1/namespaces/{settings.NAMESPACE}/services/{app}:{port}/proxy/health"
        run_kubectl("get", "--raw", path, "--request-timeout=5s")
        return "answered"
    except ToolError as error:
        return f"failed: {error}"


def visit_pod(pod):
    """Open the health page of one pod directly, to see how it fails."""
    name = pod["metadata"]["name"]
    ports = pod["spec"]["containers"][0].get("ports")
    if not ports:
        return {"pod": name, "result": "not tried: its port is not in the settings"}
    path = f"/api/v1/namespaces/{settings.NAMESPACE}/pods/{name}:{ports[0]['containerPort']}/proxy/health"
    try:
        run_kubectl("get", "--raw", path, timeout=4)
        result = "answered"
    except ToolError as error:
        result = f"failed: {error}"
        if "took longer" in result:
            result = "no answer, but no refusal either: the app is running but frozen or very slow"
    return {"pod": name, "result": result}


def get_status(app):
    """Deployment, pods, and whether the app answers through its service."""
    check_app(app)
    deployment = get_json("deployment", app)
    slices = get_json("endpointslices", "-l", f"kubernetes.io/service-name={app}")["items"]
    listed = sum(
        1
        for item in slices
        for endpoint in item.get("endpoints") or []
        if endpoint.get("conditions", {}).get("ready")
    )
    items = get_pods(app)
    pods = [describe_pod(item) for item in items]
    status = {
        "app": app,
        "pods_wanted": deployment["spec"]["replicas"],
        "pods_ready": deployment["status"].get("readyReplicas", 0),
        "pods_on_newest_version": deployment["status"].get("updatedReplicas", 0),
        "pods_listed_in_service": listed,
        "visit_through_service": visit_app(app),
        "pods": pods,
    }
    for item, pod in zip(items, pods):
        if pod["status"] == "Running" and not pod["ready"]:
            status["visit_to_one_unready_pod"] = visit_pod(item)
            break
    return status


def get_logs(app, pod=None, previous=False, lines=20):
    """The last log lines of one pod. Picks a pod that isn't ready if none is named."""
    check_app(app)
    pods = [describe_pod(item) for item in get_pods(app)]
    if not pods:
        raise ToolError(f"'{app}' has no pods")
    if pod is None:
        pod = min(pods, key=lambda item: item["ready"])["name"]
    elif pod not in [item["name"] for item in pods]:
        raise ToolError(f"'{app}' has no pod called '{pod}'")

    lines = max(1, min(int(lines), MAX_LOG_LINES))
    args = ["logs", pod, f"--tail={lines}"]
    if previous:
        args.append("--previous")
    logs = hide_secrets(run_kubectl(*args).strip())[-MAX_LOG_CHARS:]
    return {"pod": pod, "previous": bool(previous), "logs": logs or "(empty)"}


def get_events(app):
    """What Kubernetes itself reported about this app, oldest first."""
    check_app(app)
    owned = get_json("pods,replicasets", "-l", f"app={app}")["items"]
    names = {app} | {item["metadata"]["name"] for item in owned}
    events = [
        event for event in get_json("events")["items"]
        if event["involvedObject"].get("name") in names
    ]

    def when(event):
        return event.get("lastTimestamp") or event.get("eventTime") or ""

    # Keep warnings apart, so routine events can't push them off the list
    events.sort(key=when)
    warnings = [event for event in events if event["type"] == "Warning"]
    others = [event for event in events if event["type"] != "Warning"]
    events = sorted(warnings[-MAX_WARNINGS:] + others[-MAX_OTHER_EVENTS:], key=when)
    return {
        "app": app,
        "events": [
            {
                "time": when(event),
                "type": event["type"],
                "about": f"{event['involvedObject']['kind']} {event['involvedObject']['name']}",
                "reason": event["reason"],
                "message": hide_secrets(event.get("message", ""))[:300],
                "count": event.get("count") or 1,
            }
            for event in events
        ],
    }


def get_config(app):
    """How the app and its service are set up. Passwords are hidden."""
    check_app(app)
    template = get_json("deployment", app)["spec"]["template"]
    config = {
        "app": app,
        "pod_labels": template["metadata"].get("labels", {}),
        "node_selector": template["spec"].get("nodeSelector", {}),
        "containers": {c["name"]: describe_container(c) for c in template["spec"]["containers"]},
    }
    try:
        service = get_json("service", app)["spec"]
        config["service"] = {
            "sends_requests_to_pods_with_labels": service.get("selector", {}),
            "ports": [
                f"{port['port']} -> pod port {port['targetPort']}" for port in service["ports"]
            ],
        }
    except ToolError as error:
        config["service"] = f"could not read it: {error}"
    return config


def get_recent_changes(app):
    """What changed between the previous version of the deployment and this one."""
    check_app(app)
    versions = {}
    for item in get_json("replicasets", "-l", f"app={app}")["items"]:
        revision = item["metadata"]["annotations"].get("deployment.kubernetes.io/revision")
        if revision:
            versions[int(revision)] = item
    if not versions:
        raise ToolError(f"no version history found for '{app}'")

    newest = max(versions)
    answer = {
        "app": app,
        "current_revision": newest,
        "note": "Only covers the deployment. Kubernetes keeps no history for services.",
    }
    after = versions[newest]["spec"]["template"]["spec"]
    # A restart makes a new revision with the same settings, so skip those
    older = [
        revision for revision, item in versions.items()
        if revision < newest and item["spec"]["template"]["spec"] != after
    ]
    if not older:
        return {**answer, "changes": "none: there is no earlier version with other settings"}

    before = versions[max(older)]["spec"]["template"]["spec"]
    old = {c["name"]: describe_container(c) for c in before["containers"]}
    new = {c["name"]: describe_container(c) for c in after["containers"]}
    changes = [
        {
            "setting": f"{name}.{setting}",
            "before": old.get(name, {}).get(setting),
            "after": new.get(name, {}).get(setting),
        }
        for name in sorted(old.keys() | new.keys())
        for setting in describe_container({"image": ""})
        if old.get(name, {}).get(setting) != new.get(name, {}).get(setting)
    ]
    # Settings of the whole pod, such as which node it needs
    changes += [
        {
            "setting": f"pod.{setting}",
            "before": hide_secrets(json.dumps(before.get(setting)))[:300],
            "after": hide_secrets(json.dumps(after.get(setting)))[:300],
        }
        for setting in sorted(before.keys() | after.keys())
        if setting != "containers" and before.get(setting) != after.get(setting)
    ]
    if not changes:
        changes = "something changed that is hidden or not shown by this tool"
    return {**answer, "previous_revision": max(older), "changes": changes}


def ask_prometheus(metric, app, minutes, extra=""):
    """Every saved number of one metric for this app's pods: [(labels, [(time, value)])]."""
    pods = f"{app}-[a-z0-9]+-[a-z0-9]+"  # how a deployment names its pods
    query = f'{metric}{{namespace="{settings.NAMESPACE}",pod=~"{pods}"{extra}}}[{minutes}m]'
    path = f"{settings.PROMETHEUS}/api/v1/query?query={quote(query)}"
    try:
        answer = json.loads(run_kubectl("get", "--raw", path))
    except ToolError as error:
        raise ToolError(f"could not read from Prometheus: {error}")
    return [
        (item["metric"], [(time, float(value)) for time, value in item["values"]])
        for item in answer["data"]["result"]
    ]


def pick_points(points):
    """A few points spread evenly over the list, always with the first and last."""
    if len(points) <= MAX_POINTS:
        return points
    gap = (len(points) - 1) / (MAX_POINTS - 1)
    return [points[round(i * gap)] for i in range(MAX_POINTS)]


def memory_pattern(points):
    """Say whether memory was still climbing at the end, or had settled."""
    if len(points) < 3:
        return "too few measurements to tell"
    _, middle = points[len(points) // 2]
    _, last = points[-1]
    # A starting app also climbs, but it settles before the second half
    if last > 1.1 * middle and last == max(value for _, value in points):
        return CLIMBING
    return "settled"


def get_metrics(app, minutes=15):
    """How much memory and CPU each pod used over time, from Prometheus."""
    check_app(app)
    minutes = max(1, min(int(minutes), MAX_MINUTES))
    memory = ask_prometheus("container_memory_working_set_bytes", app, minutes, ',container!=""')
    cpu = ask_prometheus("container_cpu_usage_seconds_total", app, minutes, ',container!=""')
    limits = {
        labels["pod"]: points[-1][1]
        for labels, points in ask_prometheus(
            "kube_pod_container_resource_limits", app, minutes, ',resource="memory"')
    }
    if not memory:
        raise ToolError(
            f"no numbers for '{app}' in the last {minutes} minutes. Its containers may never "
            "have started, or stopped too fast to be measured"
        )

    # A restarted container is measured separately, so each start gets its own line
    cpu_points = {labels["id"]: points for labels, points in cpu}
    starts = {}
    for labels, points in sorted(memory, key=lambda item: item[1][0][0]):
        used = cpu_points.get(labels["id"], [])
        seconds = used[-1][0] - used[0][0] if used else 0
        starts.setdefault(labels["pod"], []).append({
            "measured_for_seconds": round(points[-1][0] - points[0][0]),
            "memory_mb_oldest_to_newest": [round(value / MB) for _, value in pick_points(points)],
            "memory_pattern": memory_pattern(points),
            "highest_memory_mb": round(max(value for _, value in points) / MB),
            "cpu_percent_of_one_core":
                round(100 * (used[-1][1] - used[0][1]) / seconds, 1) if seconds else None,
        })

    running = {pod["metadata"]["name"] for pod in get_pods(app)}
    existing_first = sorted(starts, key=lambda pod: pod not in running)
    return {
        "app": app,
        "minutes": minutes,
        "note": "Measured every 15 seconds, so a quick jump just before a crash can be missed.",
        "pods": [
            {
                "name": pod,
                "exists_now": pod in running,
                "memory_limit_mb": round(limits[pod] / MB) if pod in limits else None,
                "container_starts": starts[pod][-3:],
            }
            for pod in existing_first[:MAX_METRIC_PODS]
        ],
    }


# ---------- the menu the AI model sees ----------

APP_ARGUMENT = {"type": "string", "description": "The app's name"}


def make_tool(function, description, **arguments):
    return {
        "name": function.__name__,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": {"app": APP_ARGUMENT, **arguments},
            "required": ["app"],
        },
        "function": function,
    }


TOOLS = [
    make_tool(
        get_status,
        "See how many pods are ready, each pod's status, restarts and last exit, "
        "how many pods the service has on its list, and whether the app really "
        "answers when visited through the service.",
    ),
    make_tool(
        get_logs,
        "Read what the app itself printed in one pod.",
        pod={"type": "string", "description": "Pod name. If left out, picks one that isn't ready."},
        previous={"type": "boolean", "description": "True reads the logs from before the last restart."},
        lines={"type": "integer", "description": f"How many lines, 1 to {MAX_LOG_LINES}. Default 20."},
    ),
    make_tool(
        get_events,
        "See what Kubernetes reported about the app, such as problems starting "
        "containers or failed health checks.",
    ),
    make_tool(
        get_config,
        "See how the app is set up: image, start command, memory limits, health "
        "checks, labels and service. Passwords are hidden.",
    ),
    make_tool(
        get_recent_changes,
        "See what the last update to the deployment changed.",
    ),
    make_tool(
        get_metrics,
        "See how much memory and CPU each pod used over time, next to its memory "
        "limit. Use it for memory or speed problems, and before choosing a memory "
        "limit. Memory that keeps climbing until a restart suggests a leak, which a "
        "higher limit only delays.",
        minutes={"type": "integer", "description": f"How far back, 1 to {MAX_MINUTES}. Default 15."},
    ),
]


def run_tool(name, args, tools):
    """Run a tool by name. Mistakes come back as errors, so the model can read them."""
    tool = next((t for t in tools if t["name"] == name), None)
    if tool is None:
        return {"error": f"there is no tool called '{name}'"}
    try:
        return tool["function"](**args)
    except ToolError as error:
        return {"error": str(error)}
    except (TypeError, ValueError) as error:
        return {"error": f"wrong arguments: {error}"}


if __name__ == "__main__":
    for tool in TOOLS:
        print(f"\n--- {tool['name']} ---")
        print(json.dumps(tool["function"]("demo"), indent=2))
