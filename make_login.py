"""Makes the agent's own login file. It lasts 8 hours, then run this again.

Run:       .venv/bin/python make_login.py
On Azure:  CLUSTER=azure .venv/bin/python make_login.py

You run this, not the agent. It uses your own login to ask Kubernetes for a
temporary token for the "fixit-agent" account, which k8s/agent/access.yaml creates.
"""

import json
import os
import subprocess
import sys

import settings

HOURS = 8


def kubectl(*args):
    return subprocess.run(
        ["kubectl", *settings.YOUR_LOGIN, "--context", settings.KUBE_CONTEXT, *args],
        capture_output=True, text=True, check=True, timeout=20,
    ).stdout


def main():
    namespace, account = settings.AGENT_ACCOUNT.split(":")
    try:
        token = kubectl("-n", namespace, "create", "token", account, f"--duration={HOURS}h").strip()
        # Only the cluster's address and certificate. Your own login is not copied
        config = json.loads(kubectl("config", "view", "--raw", "--minify", "-o", "json"))
    except subprocess.CalledProcessError as error:
        sys.exit(f"Could not make the login: {error.stderr.strip()}\n"
                 "Is the access file applied? kubectl apply -f k8s/agent/access.yaml")

    name = settings.AGENT_CONTEXT
    login = {
        "apiVersion": "v1",
        "kind": "Config",
        "clusters": [{"name": name, "cluster": config["clusters"][0]["cluster"]}],
        "users": [{"name": name, "user": {"token": token}}],
        "contexts": [{"name": name, "context": {"cluster": name, "user": name}}],
        "current-context": name,
    }
    # Write a new file that only you can read, then put it in place
    new = settings.AGENT_LOGIN.with_suffix(".new-kubeconfig")
    new.unlink(missing_ok=True)
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        json.dump(login, file)
    new.replace(settings.AGENT_LOGIN)
    print(f"Saved {settings.AGENT_LOGIN.name}. The agent can use it for {HOURS} hours.")


if __name__ == "__main__":
    main()
