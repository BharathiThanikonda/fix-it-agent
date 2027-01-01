# Practice: a small Kubernetes cluster on this laptop. It's free.
# Your real cluster, "fixit", is not in here, so Terraform never touches it.

terraform {
  required_providers {
    kind = {
      source  = "tehcyx/kind" # a plugin that teaches Terraform to use kind
      version = "0.13.0"
    }
  }
}

# A setting you can change without editing the rest
variable "cluster_name" {
  description = "Name of the practice cluster"
  type        = string
  default     = "practice"

  validation {
    condition     = var.cluster_name != "fixit"
    error_message = "That's the name of your real cluster. Choose another one."
  }
}

# What we want to exist
resource "kind_cluster" "practice" {
  name           = var.cluster_name
  node_image     = "kindest/node:v1.34.11"
  wait_for_ready = true

  # Its own login file, so your normal kubectl keeps using "fixit"
  kubeconfig_path = abspath("${path.module}/practice-kubeconfig")
}

# What to show at the end
output "try_it" {
  value = "kubectl --kubeconfig practice-kubeconfig get nodes"
}
