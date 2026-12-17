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

variable "ibmcloud_api_key" {
  sensitive = true
  type      = string
}

variable "secrets_manager_id" {
  type = string
}

provider "ibm" {
  ibmcloud_api_key = var.ibmcloud_api_key
  region           = "eu-de"
}

data "ibm_resource_group" "tests" {
  name = "rg-conformance-test"
}

resource "ibm_iam_access_group" "job" {
  name = "s390x-vpc-conformance"
}

resource "ibm_iam_access_group_policy" "vpc" {
  access_group_id = ibm_iam_access_group.job.id
  roles           = ["Editor"]
  resources {
    service           = "is"
    resource_group_id = data.ibm_resource_group.tests.id
  }
}

resource "ibm_iam_access_group_policy" "view_group" {
  access_group_id = ibm_iam_access_group.job.id
  roles           = ["Viewer"]
  resources {
    resource_type = "resource-group"
    resource      = data.ibm_resource_group.tests.id
  }
}

resource "ibm_sm_iam_credentials_secret" "job" {
  depends_on    = [ibm_iam_access_group_policy.vpc, ibm_iam_access_group_policy.view_group]
  instance_id   = var.secrets_manager_id
  region        = "eu-de"
  name          = "s390x-conformance-api-key"
  description   = "VPC provisioning in rg-conformance-test only"
  access_groups = [ibm_iam_access_group.job.id]
  reuse_api_key = true
  ttl           = "97200"
  rotation {
    auto_rotate = true
    interval    = 1
    unit        = "day"
  }
}

output "secret_id" {
  value = ibm_sm_iam_credentials_secret.job.secret_id
}
