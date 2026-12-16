# Copyright 2026 The Kubernetes Authors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Check worker identities against Terraform outputs before enabling VPC CSI placement."""

import argparse
import ipaddress
import json
from pathlib import Path
import re
import subprocess
import sys


def labels_to_add(node, worker):
    name = node["metadata"]["name"]
    existing = node["metadata"].get("labels", {})
    status = node["status"]
    if status["nodeInfo"]["architecture"] != "s390x" or any(
        f"node-role.kubernetes.io/{role}" in existing for role in ("control-plane", "master")
    ):
        raise ValueError(f"{name}: expected an s390x worker")
    if not any(c["type"] == "Ready" and c["status"] == "True" for c in status.get("conditions", [])):
        raise ValueError(f"{name}: node is not Ready")
    if not any(
        a["type"] == "InternalIP" and a["address"] == worker["internal_ip"]
        for a in status.get("addresses", [])
    ):
        raise ValueError(f"{name}: Kubernetes InternalIP differs from Terraform")

    desired = {
        "ibm-cloud.kubernetes.io/vpc-instance-id": worker["instance_id"],
        "ibm-cloud.kubernetes.io/worker-id": worker["instance_id"],
        "ibm-cloud.kubernetes.io/machine-type": "upi",
        "topology.kubernetes.io/region": worker["region"],
        "topology.kubernetes.io/zone": worker["zone"],
        "failure-domain.beta.kubernetes.io/region": worker["region"],
        "failure-domain.beta.kubernetes.io/zone": worker["zone"],
        "storage.ibmcloud.k8s.io/vpc-csi-ready": "true",
    }
    conflicts = [key for key, value in desired.items() if key in existing and existing[key] != value]
    if conflicts:
        raise ValueError(f"{name}: existing labels differ: {', '.join(conflicts)}")
    return {key: value for key, value in desired.items() if key not in existing}


def validate_inventory(workers):
    if not isinstance(workers, dict) or not workers:
        raise ValueError("Terraform inventory contains no workers")
    ids, ips = set(), set()
    for name, worker in workers.items():
        if not re.fullmatch(r"worker-s390x-[1-9][0-9]*", name):
            raise ValueError(f"{name}: unexpected worker name")
        instance_id = worker["instance_id"]
        ip = ipaddress.IPv4Address(worker["internal_ip"])
        region, zone = worker["region"], worker["zone"]
        if not re.fullmatch(r"[a-z0-9-]+_[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", instance_id):
            raise ValueError(f"{name}: invalid VPC instance ID")
        if not re.fullmatch(r"[a-z]{2}-[a-z]+", region) or not re.fullmatch(re.escape(region) + r"-[0-9]+", zone):
            raise ValueError(f"{name}: invalid VPC region or zone")
        if instance_id in ids or ip in ips:
            raise ValueError(f"{name}: duplicate VPC instance ID or InternalIP")
        ids.add(instance_id)
        ips.add(ip)


def label_worker(kubectl, original, worker, dry_run):
    name = original["metadata"]["name"]
    # An ordinary kubelet status update can change the resource version between reads.
    for attempt in range(3):
        node = json.loads(kubectl("get", "node", name, "-o", "json"))
        if node["metadata"]["uid"] != original["metadata"]["uid"]:
            raise ValueError(f"{name}: node UID changed")
        labels = labels_to_add(node, worker)
        if not labels:
            return
        args = [
            "label", "node", name, "--resource-version=" + node["metadata"]["resourceVersion"],
            *(f"{key}={value}" for key, value in labels.items()),
        ]
        if dry_run:
            args.append("--dry-run=server")
        try:
            kubectl(*args)
            return
        except subprocess.CalledProcessError as error:
            if attempt == 2 or "(Conflict)" not in error.stderr:
                raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kubeconfig", required=True, type=Path)
    parser.add_argument("--inventory", required=True, type=Path, help="JSON from terraform output -json worker_csi_metadata")
    parser.add_argument("--apply", action="store_true", help="add missing labels after a server-side dry run")
    args = parser.parse_args()

    def kubectl(*argv):
        return subprocess.run(
            ["kubectl", "--kubeconfig", str(args.kubeconfig), "--request-timeout=30s", *argv],
            check=True, capture_output=True, text=True,
        ).stdout

    inventory = json.loads(args.inventory.read_text())
    workers = inventory["workers"]
    validate_inventory(workers)
    config = json.loads(kubectl("config", "view", "--minify", "-o", "json"))
    server = config["clusters"][0]["cluster"]["server"]
    if server != inventory["server"]:
        raise ValueError("Kubeconfig API endpoint differs from Terraform")
    nodes = {
        node["metadata"]["name"]: node
        for node in json.loads(kubectl("get", "nodes", "-o", "json"))["items"]
    }

    needs_labels = []
    for name, worker in sorted(workers.items()):
        if name not in nodes:
            raise ValueError(f"{name}: node has not joined")
        if labels_to_add(nodes[name], worker):
            needs_labels.append(name)
    print(f"Checked {len(workers)} workers at {server}. Need labels: {', '.join(needs_labels) or 'none'}.")
    if args.apply:
        for dry_run in (True, False):
            for name in needs_labels:
                label_worker(kubectl, nodes[name], workers[name], dry_run)
        print("CSI placement labels are ready.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(error.stderr.strip() or f"kubectl exited with status {error.returncode}")
    except (IndexError, KeyError, TypeError, ValueError, OSError) as error:
        sys.exit(f"CSI worker labeling failed: {error}")
