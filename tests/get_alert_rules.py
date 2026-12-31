"""Prints the alert rules from the Kubernetes file, so promtool can test the real ones."""

from pathlib import Path

import yaml

for item in yaml.safe_load_all(Path("k8s/monitoring/prometheus.yaml").read_text()):
    if item["kind"] == "ConfigMap":
        print(item["data"]["alerts.yml"])
