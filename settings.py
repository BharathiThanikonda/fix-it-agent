"""All the settings you may want to change, in one place."""

from pathlib import Path

MODEL = "gemini-3.5-flash-lite"

# Turns text into numbers, to search the repair guides by meaning
SEARCH_MODEL = "gemini-embedding-2"
VECTOR_SIZE = 768      # numbers per text
GUIDES_TO_SHOW = 2     # best guides given to the agent

MAX_STEPS = 8          # most times the agent may ask the model per run
MAX_TRIES = 5          # most times to try one request if we hit the rate limit
MAX_WAIT_SECONDS = 60  # give up instead of waiting longer than this

# Your own login. Only make_login.py and run_evals.py use it, never the agent.
# Always named, so we can never use a different cluster by accident.
KUBE_CONTEXT = "kind-fixit"
NAMESPACE = "default"

# The agent's own login, with limited access. See k8s/agent/access.yaml
AGENT_ACCOUNT = "default:fixit-agent"  # namespace:name
AGENT_CONTEXT = "fixit-agent"
AGENT_LOGIN = Path(__file__).with_name("agent-kubeconfig")  # never goes to Git

MAX_FIXES = 1          # most fixes the agent may ask for per run
MAX_MEMORY_MB = 256    # the agent can never set a memory limit above this
FIX_WAIT_SECONDS = 60  # how long to wait for a fix to finish

PROMETHEUS = "/api/v1/namespaces/monitoring/services/prometheus:9090/proxy"

ALERT_PORT = 9095      # where alert_listener.py waits. Also set in k8s/monitoring/alertmanager.yaml
