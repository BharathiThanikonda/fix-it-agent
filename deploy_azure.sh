#!/usr/bin/env bash
# Puts the demo app, Prometheus and the agent's access on the Azure cluster.
# Run it after "terraform apply" and after saving the login (terraform output get_login).
set -euo pipefail
cd "$(dirname "$0")"

IMAGE=ghcr.io/bharathithanikonda/demo-app:v1

# Always this file and this name, so it can never reach the cluster on your laptop
azure() { kubectl --kubeconfig terraform/azure/azure-kubeconfig --context fixit-aks "$@"; }

# The same file as on the laptop, but Azure has to download the image from GitHub
azure set image --local -f k8s/deployment.yaml demo="$IMAGE" -o yaml | azure apply -f -
azure apply -f k8s/service.yaml

# Prometheus, for the agent's get_metrics tool
azure apply -f k8s/monitoring/kube-state-metrics.yaml
azure apply -f k8s/monitoring/prometheus.yaml

# The agent's limited account
azure apply -f k8s/agent/access.yaml

azure rollout status deployment/demo --timeout=180s
azure -n monitoring rollout status deployment/kube-state-metrics --timeout=180s
azure -n monitoring rollout status deployment/prometheus --timeout=180s
azure get pods
