# IBM Cloud s390x build cluster

Use this directory in the `latest-updates` branch of [sudharshanibm/k8s.io](https://github.com/sudharshanibm/k8s.io/tree/latest-updates).
Work from a clean checkout. The helpers prepare local files only. Follow the team's
change procedure for access, backups, maintenance windows and release to CI.

## Prepare the installer

From the repository root, use a protected, encrypted workspace outside Git.
Choose a new directory with no spaces in its path.

```bash
umask 077
export RUN="$(mktemp -d "$HOME/s390x-run.XXXXXXXX")"
export OP="$PWD/infra/ibmcloud/s390x"
export T="$PWD/infra/ibmcloud/terraform/k8s-s390x-build-cluster"
export K="$PWD/kubernetes/ibm-s390x"
bash "$OP/prepare-ansible.sh" "$RUN/k8s-ansible"
```

The script checks out [the standalone HA installer](https://github.com/sudharshanibm/k8s-ansible/tree/265bdf50241ecd71dd8fa07d4a8bd683571a03e9)
and applies `ha.patch` locally. It verifies the resulting Git tree. Keep the
staged changes. The playbook is `install-k8s-ha.yaml` and the release settings
are in `examples/k8s-build-cluster/s390x.yaml`.

## Prepare site inputs

The [build stack](../terraform/k8s-s390x-build-cluster) uses the existing VPC.
The [job identity](../terraform/k8s-s390x-job-identity) has a separate state.
Verify the IBM account, existing secret metadata and resource group before
rendering. Initialize both backends separately with the approved credentials.
Use the existing secret ID, never its value.

```bash
ID="$PWD/infra/ibmcloud/terraform/k8s-s390x-job-identity"
export S390X_JOB_SECRET_ID="$(terraform -chdir="$ID" output -raw secret_id)"
export S390X_TEST_GROUP_ID="$(ibmcloud resource group rg-conformance-test --id)"
python3 "$OP/render-prow.py" "$RUN/prow"
kubectl kustomize "$RUN/prow" > "$RUN/prow.yaml"
```

Render before deployment. The Prow source contains two required substitutions.
Do not point Argo CD directly at the unrendered fork. Keep generated files out
of Git and compare the rendered resources with the intended Argo CD revision.

## Operator checks

Use Bash with pipefail and Python 3.10 or newer. Never print raw plans, state,
or kubeconfigs in build logs. The following commands only inspect local files
or stream Terraform outputs from the initialized build backend.

```bash
set -o pipefail
python3 "$OP/ops.py" hash "${ADMIN:?set the operator key path}.pub"
terraform -chdir="$T" state list | python3 "$OP/ops.py" targets
terraform -chdir="$T" show -json "$RUN/build.plan" |
  python3 "$OP/ops.py" review rebuild
terraform -chdir="$T" output -json |
  python3 "$OP/ops.py" inventory "$RUN/ha"
```

- `targets` expects the existing five control planes, ten workers, one
  bastion and ten runtime disks. A replacement discards runtime disk contents.
- `review` checks allowed addresses and actions. Use `rebuild` for host and disk
  replacement, `register` for a standalone build key registration change, or
  `rebuild-key` when both have been planned. Inspect all changes, data lookups,
  output values and unknown attributes independently before applying a plan.
- `inventory` requires exported `LB` (the independently verified API hostname),
  `ADMIN` (the local key path), `KNOWN` (verified SSH host keys) and `K` above.
  Protect the generated bootstrap token. Use a new directory on each invocation.
- `leases DIR` reads a saved Boskos ResourceList on standard input. It requires
  three free, unowned leases. It writes new objects in maintenance.
  `release BACKUP` reads one current object on standard input and emits a
  conditional patch for an unowned maintenance record. It cannot check IBM
  resources. Inspect cloud inventory and current job ownership first.

See [worker storage](../../../kubernetes/ibm-s390x/vpc-csi), [Prow configuration](https://github.com/kubernetes/test-infra/pull/38477)
and [VPC deployer](https://github.com/kubernetes-sigs/provider-ibmcloud-test-infra/pull/155).
