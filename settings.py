"""All the settings you may want to change, in one place."""

import os
import sys
from pathlib import Path

FOLDER = Path(__file__).parent

MODEL = "gemini-3.5-flash-lite"

# Turns text into numbers, to search the repair guides by meaning
SEARCH_MODEL = "gemini-embedding-2"
VECTOR_SIZE = 768      # numbers per text
GUIDES_TO_SHOW = 2     # best guides given to the agent

MAX_STEPS = 8          # most times the agent may ask the model per run
MAX_TRIES = 5          # most times to try one request if we hit the rate limit
MAX_WAIT_SECONDS = 60  # give up instead of waiting longer than this

# Which cluster to work on: the one on this laptop, unless you start a command
# with CLUSTER=azure. Each cluster has its own login files, so they can't be mixed up.
CLUSTER = os.environ.get("CLUSTER", "kind")
if CLUSTER not in ("kind", "azure"):
    sys.exit(f"CLUSTER must be kind or azure, not '{CLUSTER}'")

# Your own login. Only make_login.py and run_evals.py use it, never the agent.
# Always named, so we can never use a different cluster by accident.
KUBE_CONTEXT = {"kind": "kind-fixit", "azure": "fixit-aks"}[CLUSTER]
YOUR_LOGIN = {
    "kind": [],  # kubectl's normal file
    "azure": ["--kubeconfig", str(FOLDER / "terraform/azure/azure-kubeconfig")],
}[CLUSTER]
NAMESPACE = "default"

# The agent's own login, with limited access. See k8s/agent/access.yaml
AGENT_ACCOUNT = "default:fixit-agent"  # namespace:name
AGENT_CONTEXT = "fixit-agent"
AGENT_LOGIN = FOLDER / {  # never goes to Git
    "kind": "agent-kubeconfig",
    "azure": "agent-azure-kubeconfig",
}[CLUSTER]

MAX_FIXES = 1          # most fixes the agent may ask for per run
MAX_MEMORY_MB = 256    # the agent can never set a memory limit above this
FIX_WAIT_SECONDS = 60  # how long to wait for a fix to finish

PROMETHEUS = "/api/v1/namespaces/monitoring/services/prometheus:9090/proxy"

ALERT_PORT = 9095      # where alert_listener.py waits. Also set in k8s/monitoring/alertmanager.yaml
