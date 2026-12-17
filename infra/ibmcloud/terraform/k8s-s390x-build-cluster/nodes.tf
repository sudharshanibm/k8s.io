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
locals {
  control_plane_nodes = {
    for idx in range(1, var.control_plane_node_count + 1) :
    "${idx}" => {
      profile = var.control_plane_node_profile
      boot_volume = {
        size = var.control_plane_boot_volume_size
      }
    }
  }

  compute_nodes = {
    for idx in range(1, var.compute_node_count + 1) :
    "${idx}" => {
      profile = var.compute_node_profile
      boot_volume = {
        size = var.compute_boot_volume_size
      }
    }
  }
}
# Keep the previous public registration while instances still reference it.
removed {
  from = ibm_is_ssh_key.k8s_ssh_key

  lifecycle {
    destroy = false
  }
}

locals {
  build_ssh_public_key = trimspace(data.ibm_sm_arbitrary_secret.ssh_public_key.payload)
}

resource "ibm_is_ssh_key" "build" {
  lifecycle {
    create_before_destroy = true
    precondition {
      condition     = sha256(local.build_ssh_public_key) == var.build_public_key_sha256
      error_message = "The build public key does not match the operator-approved key."
    }
  }

  name           = "k8s-s390x-build-admin-${substr(sha256(local.build_ssh_public_key), 0, 12)}"
  public_key     = local.build_ssh_public_key
  type           = "ed25519"
  resource_group = data.ibm_resource_group.resource_group.id
}

resource "ibm_is_instance" "control_plane" {
  for_each = local.control_plane_nodes

  name           = "control-plane-s390x-${each.key}"
  vpc            = data.ibm_is_vpc.vpc.id
  zone           = var.zone
  profile        = each.value.profile
  image          = data.ibm_is_image.os_image.id
  keys           = [ibm_is_ssh_key.build.id]
  resource_group = data.ibm_resource_group.resource_group.id

  primary_network_interface {
    subnet          = data.ibm_is_subnet.subnet.id
    security_groups = [data.ibm_is_security_group.control_plane_sg.id]
  }

  boot_volume {
    name = "boot-vol-cp-s390x-${each.key}"
    size = each.value.boot_volume.size
  }

  # Cloud-init is only used when a VSI is created.
  lifecycle {
    # VPC injects keys only at first boot. Rotate existing hosts separately.
    ignore_changes = [keys, user_data]
  }

  user_data = <<-EOF
              #cloud-config
              package_update: true
              package_upgrade: true
              
              # Create k8s-admin user with sudo access (replaces root access)
              users:
                - name: k8s-admin
                  gecos: Kubernetes Administrator
                  groups: [sudo]
                  shell: /bin/bash
                  lock_passwd: true
                  ssh_authorized_keys:
                    - ${local.build_ssh_public_key}
              
              write_files:
                - path: /etc/ssh/sshd_config.d/99-security.conf
                  content: |
                    PermitRootLogin no
                    PasswordAuthentication no
                    PubkeyAuthentication yes
                - path: /etc/sudoers.d/k8s-admin
                  content: |
                    # Passwordless sudo for k8s-admin user
                    # Required for Ansible automation - Ansible modules use Python internally
                    # Security: Access is still restricted by SSH key authentication
                    k8s-admin ALL=(ALL) NOPASSWD: ALL
                  permissions: '0440'
              
              runcmd:
                - [systemctl, reload, ssh]
                - [hostnamectl, set-hostname, "control-plane-s390x-${each.key}.s390x-vpc.cloud.ibm.com"]
              EOF
}

resource "ibm_is_instance" "compute" {
  for_each = local.compute_nodes

  name           = "worker-s390x-${each.key}"
  vpc            = data.ibm_is_vpc.vpc.id
  zone           = var.zone
  profile        = each.value.profile
  image          = data.ibm_is_image.os_image.id
  keys           = [ibm_is_ssh_key.build.id]
  resource_group = data.ibm_resource_group.resource_group.id

  primary_network_interface {
    subnet          = data.ibm_is_subnet.subnet.id
    security_groups = [data.ibm_is_security_group.worker_sg.id]
  }

  boot_volume {
    name = "boot-vol-worker-s390x-${each.key}"
    size = each.value.boot_volume.size
  }

  # Cloud-init is only used at creation. Data attachments have separate owners.
  lifecycle {
    # VPC injects keys only at first boot. Rotate existing hosts separately.
    ignore_changes = [keys, user_data, volumes]
  }

  user_data = <<-EOF
              #cloud-config
              package_update: true
              package_upgrade: true
              
              # Create k8s-admin user with sudo access (replaces root access)
              users:
                - name: k8s-admin
                  gecos: Kubernetes Administrator
                  groups: [sudo]
                  shell: /bin/bash
                  lock_passwd: true
                  ssh_authorized_keys:
                    - ${local.build_ssh_public_key}
              
              write_files:
                - path: /etc/ssh/sshd_config.d/99-security.conf
                  content: |
                    PermitRootLogin no
                    PasswordAuthentication no
                    PubkeyAuthentication yes
                - path: /etc/sudoers.d/k8s-admin
                  content: |
                    # Passwordless sudo for k8s-admin user
                    # Required for Ansible automation - Ansible modules use Python internally
                    # Security: Access is still restricted by SSH key authentication
                    k8s-admin ALL=(ALL) NOPASSWD: ALL
                  permissions: '0440'
              
              runcmd:
                - [systemctl, reload, ssh]
                - [hostnamectl, set-hostname, "worker-s390x-${each.key}.s390x-vpc.cloud.ibm.com"]
              EOF
}
