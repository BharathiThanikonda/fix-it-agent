# A small Kubernetes cluster on Azure (AKS).
# THIS COSTS MONEY while it exists. Run "terraform destroy" when you finish.

terraform {
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm" # a plugin that teaches Terraform to use Azure
      version = "5.16.0"
    }
  }
}

# Uses your "az login", so there is no password in this file
provider "azurerm" {
  features {}
}

variable "location" {
  description = "Which Azure region to build in"
  type        = string
  default     = "centralus"
}

variable "node_count" {
  description = "How many machines. Each one costs money"
  type        = number
  default     = 1

  validation {
    condition     = contains([1, 2], var.node_count)
    error_message = "Use 1 or 2 machines, to keep the cost low."
  }
}

# A folder on Azure that holds everything below
resource "azurerm_resource_group" "fixit" {
  name     = "fixit-rg"
  location = var.location
}

# The Kubernetes cluster
resource "azurerm_kubernetes_cluster" "fixit" {
  name                = "fixit-aks"
  location            = azurerm_resource_group.fixit.location
  resource_group_name = azurerm_resource_group.fixit.name
  dns_prefix          = "fixit"
  kubernetes_version  = "1.36"
  sku_tier            = "Free" # Azure runs the control plane for free

  # The machines your pods run on. This is the part you pay for
  default_node_pool {
    name            = "default"
    node_count      = var.node_count
    vm_size         = "Standard_D2as_v6" # 2 CPUs, 8 GB memory. v5 is not allowed on a new account
    os_disk_size_gb = 32
  }

  # Manual: Azure can't add more machines (and cost) by itself
  node_provisioning_profile {
    mode = "Manual"
  }

  # Azure gives the cluster its own identity, so we don't store a password
  identity {
    type = "SystemAssigned"
  }
}

# Saves the login in its own file, so your normal kubectl keeps using "fixit"
output "get_login" {
  value = "az aks get-credentials --resource-group ${azurerm_resource_group.fixit.name} --name ${azurerm_kubernetes_cluster.fixit.name} --file azure-kubeconfig"
}
