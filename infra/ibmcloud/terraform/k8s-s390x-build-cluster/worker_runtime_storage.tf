/*
Copyright 2026 The Kubernetes Authors.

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

variable "create_worker_runtime_disks" {
  description = "Manage a persistent 100 GiB runtime disk for each worker"
  type        = bool
  default     = false
}

locals {
  worker_runtime_mounts = {
    for worker in keys(local.compute_nodes) : worker => (
      worker == "5" ? "/mnt/s390x-infra-tier10" : "/mnt/s390x-tier10-worker${worker}"
    ) if var.create_worker_runtime_disks
  }
}

resource "ibm_is_volume" "worker_runtime" {
  for_each       = local.worker_runtime_mounts
  name           = "k8s-s390x-build-worker-${each.key}-runtime"
  profile        = "10iops-tier"
  capacity       = 100
  zone           = var.zone
  resource_group = data.ibm_resource_group.resource_group.id
}

resource "ibm_is_instance_volume_attachment" "worker_runtime" {
  for_each                           = ibm_is_volume.worker_runtime
  instance                           = ibm_is_instance.compute[each.key].id
  name                               = each.value.name
  volume                             = each.value.id
  delete_volume_on_instance_delete   = false
  delete_volume_on_attachment_delete = false
}

output "worker_runtime_storage" {
  description = "Attachment ID, mount point and containerd root for each worker"
  value = {
    for worker, mount in local.worker_runtime_mounts : ibm_is_instance.compute[worker].name => {
      attachment_id   = ibm_is_instance_volume_attachment.worker_runtime[worker].volume_attachment_id
      mount_path      = mount
      containerd_root = "${mount}/containerd"
    }
  }
}
