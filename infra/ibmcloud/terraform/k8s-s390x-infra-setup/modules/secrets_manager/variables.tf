/*
Copyright 2025 The Kubernetes Authors.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
*/
variable "resource_group_id" {
  description = "The ID of the IBM Cloud resource group where resources will be created"
  type        = string
}

variable "build_ssh_public_key" {
  description = "Public half of the operator-managed Ed25519 build key."
  type        = string
  validation {
    condition     = can(regex("^ssh-ed25519 [A-Za-z0-9+/=]+( [^\n]*)?$", trimspace(var.build_ssh_public_key)))
    error_message = "Supply the dedicated build public key only."
  }
}
