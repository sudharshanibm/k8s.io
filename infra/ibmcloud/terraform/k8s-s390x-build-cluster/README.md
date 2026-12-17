# IBM Cloud s390x build cluster

Start with the [s390x setup and inventory tools](../../s390x). Provision the
[foundation](../k8s-s390x-infra-setup) separately for a new environment.
For a rebuild, confirm the existing state, region, VPC, subnet, groups,
Secrets Manager instance and API endpoint. Keep the load balancer, listener,
pool and floating IP. Do not destroy the entire stack.

Use a dedicated operator shell with COS HMAC credentials, Terraform 1.13,
`TF_VAR_ibmcloud_api_key` and `TF_VAR_secrets_manager_id`. Use an independent
copy of the operator's Ed25519 public key to verify the public value stored in
Secrets Manager. Keep the private key outside Terraform and job inputs.

```bash
# From the repository root, with ADMIN set to the local key path
T="$PWD/infra/ibmcloud/terraform/k8s-s390x-build-cluster"
export TF_VAR_build_public_key_sha256="$(python3 infra/ibmcloud/s390x/ops.py hash "${ADMIN:?}.pub")"
export TF_VAR_create_worker_runtime_disks=true
terraform -chdir="$T" init -input=false
terraform -chdir="$T" validate
terraform -chdir="$T" plan -input=false -detailed-exitcode
```

A clean production baseline returns zero. Stop on unexpected drift. The
bootstrap stack also takes `build_ssh_public_key` when it is managed separately.
IBM Cloud uses the SSH registration and cloud-init at first boot. Update
authorized keys separately on existing machines and test an independent
connection before removing any old authorization.

### Worker runtime storage

Keep the disk flag enabled on a cluster with managed worker disks. Disabling
it plans their removal. Each worker has one 100 GiB 10iops-tier disk. The HA
playbook mounts it by UUID and sets the containerd root to
`/mnt/s390x-tier10-workerN/containerd`. Worker 5 uses
`/mnt/s390x-infra-tier10/containerd`. Re-export the storage and CSI inventories
after replacement. Treat application data on retained volumes separately.

### Installing Kubernetes

Use the pinned standalone HA playbook, generated inventory and explicit
release inputs from the [setup tools](../../s390x). Install the Prow policy
before accepting jobs. Validate the API, all 15 nodes, worker pools and
[CSI registrations](../../../../kubernetes/ibm-s390x/vpc-csi) before handoff.
