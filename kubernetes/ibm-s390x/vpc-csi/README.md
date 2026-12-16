# IBM VPC block CSI on s390x

The [kube-system overlay](../kube-system) deploys the [upstream driver](https://github.com/kubernetes-sigs/ibm-vpc-block-csi-driver/tree/3fff6454169aca35961993b49fae98ade600ad24), pinned by commit and staging image digest. The controller and node agents use labeled s390x workers. Workers reserved by NoSchedule taints are excluded. Snapshot support is disabled.

The non-default `ibmc-vpc-block-retain-general-purpose` class provisions ext4 volumes at first use. Deleting a claim retains its volume. These volumes are independent of the [worker runtime disks](../../../infra/ibmcloud/terraform/k8s-s390x-build-cluster#worker-runtime-storage).

## Prepare workers

From the repository root, export the current worker identities and check them against the target cluster.

```sh
terraform -chdir=infra/ibmcloud/terraform/k8s-s390x-build-cluster output -json worker_csi_metadata > worker-csi.json
python3 kubernetes/ibm-s390x/vpc-csi/label-workers.py --inventory worker-csi.json --kubeconfig "$KUBECONFIG"
```

Review the intended workers, then repeat the second command with `--apply`. The script checks the endpoint, architecture, readiness, IPs and existing labels before adding missing labels. Re-export the inventory after replacing a worker. Keep the inventory outside Git.

## Deploy and verify

The ExternalSecret uses the dedicated IBM Cloud credential through `secretstore-ibm-k8s`.
It owns `storage-secret-store` in `kube-system`. Both driver service accounts can
read this named Secret. The node agent reads instance metadata from its Node.
The reload CronJob rolls the two workloads when the configuration changes.
Argo CD ignores their generated credential checksums. Pruning the workloads,
driver, class or ExternalSecret requires explicit confirmation.

```sh
kubectl kustomize kubernetes/ibm-s390x/kube-system
python3 -m unittest discover -s kubernetes/ibm-s390x/vpc-csi/tests
```

After Argo CD sync, verify the credential, rollouts and driver registrations. Test a disposable claim and consumer on an eligible worker. Manage retained PVs and cloud volumes separately.

```sh
kubectl -n kube-system wait --for=condition=Ready externalsecret/storage-secret-store --timeout=2m
kubectl -n kube-system rollout status deployment/ibm-vpc-block-csi-controller
kubectl -n kube-system rollout status daemonset/ibm-vpc-block-csi-node
kubectl get csinode,storageclass
```

Check the driver identities after syncing. Each should be able to read the
storage configuration and should be denied cluster-wide Secret listing.

```sh
for account in ibm-vpc-block-controller-sa ibm-vpc-block-node-sa vpc-csi-credential-reload; do
  identity="system:serviceaccount:kube-system:$account"
  kubectl auth can-i get secret/storage-secret-store -n kube-system --as="$identity"
  kubectl auth can-i list secrets --all-namespaces --as="$identity"
done
```
