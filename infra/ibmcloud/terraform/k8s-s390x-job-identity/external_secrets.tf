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

# External Secrets has a dedicated service ID. Create the API key outside
# Terraform so the operator credential never becomes the cluster credential.
resource "ibm_iam_service_id" "external_secrets" {
  name        = "s390x-prow-external-secrets"
  description = "Read s390x CI secrets from the existing Secrets Manager store"
}

resource "ibm_iam_service_policy" "read_cluster_secrets" {
  iam_service_id = ibm_iam_service_id.external_secrets.id
  roles          = ["SecretsReader"]

  resources {
    service              = "secrets-manager"
    resource_instance_id = var.secrets_manager_id
  }
}

output "external_secrets_iam_id" {
  value = ibm_iam_service_id.external_secrets.iam_id
}
