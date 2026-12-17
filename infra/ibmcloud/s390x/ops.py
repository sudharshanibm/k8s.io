# Copyright 2026 The Kubernetes Authors.
# SPDX-License-Identifier: Apache-2.0

"""Local checks and inventory generation for the s390x build cluster.
Reads JSON or text from stdin. Does not change a cluster, cloud or Terraform state.
"""

import datetime
import hashlib
import ipaddress
import json
import os
import re
import secrets
import shlex
import sys
from pathlib import Path

os.umask(0o077)


def need(ok, msg):
    if not ok:
        raise SystemExit("STOP: " + msg)


def write(file, obj):
    with file.open("x") as f:
        json.dump(obj, f, indent=2)
        f.write("\n")


def digest(path):
    value = path.read_text().strip()
    need(
        value.startswith("ssh-ed25519 ") and "\n" not in value,
        "expected one Ed25519 public key",
    )
    return hashlib.sha256(value.encode()).hexdigest()


def indexed(name, n):
    return {f'{name}["{i}"]' for i in range(1, n + 1)}


instances = (
    {'ibm_is_instance.bastion["primary"]'}
    | indexed("ibm_is_instance.control_plane", 5)
    | indexed("ibm_is_instance.compute", 10)
)
disks = indexed("ibm_is_volume.worker_runtime", 10)
attachments = indexed("ibm_is_instance_volume_attachment.worker_runtime", 10)
members = indexed("ibm_is_lb_pool_member.k8s_api_members", 5)
floating = {'ibm_is_floating_ip.bastion_fip["primary"]'}
fixed = {
    "ibm_is_lb.public",
    "ibm_is_lb_pool.k8s_api_pool",
    "ibm_is_lb_listener.k8s_api_listener",
}
key = "ibm_is_ssh_key.build"
all_addrs = instances | disks | attachments | members | floating | fixed | {key}


def targets(lines):
    seen = set(lines)
    need(
        all_addrs.issubset(seen),
        "missing build resources: " + str(sorted(all_addrs - seen)),
    )
    extra = {i for i in seen - all_addrs if not i.startswith("data.")}
    need(not extra, "unexpected build state addresses: " + str(sorted(extra)))
    print(*sorted(instances | disks), sep="\n")


def review(plan, mode):
    need(mode in ("rebuild", "rebuild-key", "register"), "bad plan mode")
    need(
        not plan.get("errored")
        and plan.get("complete", True)
        and not plan.get("deferred_changes"),
        "incomplete plan",
    )
    need(not plan.get("resource_drift"), "drift found, reconcile before replacement")
    data = {
        v["address"]: v["change"]
        for v in plan["resource_changes"]
        if v["mode"] == "managed"
    }
    need(plan.get("applyable", True), "plan is not applicable")
    need(set(data) == all_addrs, "managed addresses do not match the build stack")
    for a, c in sorted(data.items()):
        act = c["actions"]
        if act != ["no-op"]:
            print(a, ",".join(act))
        if a == key and mode != "rebuild":
            need(
                act == ["create", "delete"],
                "key replacement must create before destroy",
            )
            after = c.get("after") or {}
            approved = digest(Path(os.environ["ADMIN"] + ".pub"))
            need(
                after.get("type") == "ed25519"
                and hashlib.sha256(after["public_key"].strip().encode()).hexdigest()
                == approved,
                "key mismatch",
            )
        elif mode != "register" and a in instances | disks | attachments:
            need(sorted(act) == ["create", "delete"], "expected replacement " + a)
            if a in disks:
                after = c["after"]
                need(
                    after.get("profile") == "10iops-tier"
                    and after.get("capacity") == 100,
                    "runtime disk shape",
                )
            if a in instances:
                need(
                    c["before"]["name"] == c["after"]["name"], "unexpected host rename"
                )
        elif mode != "register" and a in members | floating:
            need(act in (["update"], ["no-op"]), "cannot replace " + a)
            prev, after = c["before"], c["after"]
            allowed = {"target_address"} if a in members else {"target"}
            diff = {
                k for k in after if prev.get(k) != after[k] and after[k] is not None
            }
            need(
                all(
                    after.get(k) == prev.get(k)
                    for k in ("name", "port", "lb", "pool", "address", "resource_group")
                    if k in prev and prev.get(k) is not None
                ),
                "protected member or IP attribute changed",
            )
            need(not diff - allowed, "other change on " + a + " " + str(diff - allowed))
        else:
            need(act == ["no-op"], "unexpected action on " + a)
    print(
        "Address and action checks passed. Review all values and unknowns in the saved plan."
    )


def inventory(dst, doc):
    dst = Path(dst).resolve()
    need(not dst.exists(), "use a fresh inventory directory")
    out = {k: v["value"] for k, v in doc.items()}
    lb = out["api_load_balancer_hostname"]
    need(
        lb == os.environ["LB"] and re.fullmatch(r"[A-Za-z0-9.-]+", lb),
        "endpoint mismatch",
    )
    ip = lambda s: str(ipaddress.IPv4Address(s))
    bast = ip(out["bastion_public_ips_map"]["primary"])
    runtime = out["worker_runtime_storage"]
    csi = out["worker_csi_metadata"]
    need(csi["server"] == "https://" + lb + ":6443", "CSI endpoint mismatch")
    worker_names = {"worker-s390x-" + str(i) for i in range(1, 11)}
    need(
        set(runtime) == set(csi["workers"]) == worker_names,
        "missing worker storage or identities",
    )
    admin = os.environ["ADMIN"]
    hosts = os.environ["KNOWN"]
    for p in (admin, hosts, str(dst), os.environ["K"]):
        need(
            re.fullmatch(r"/[A-Za-z0-9._/-]+", p),
            "use simple absolute paths without spaces",
        )
    need(
        Path(admin).is_file() and Path(hosts).is_file(),
        "operator identity or known_hosts file missing",
    )
    policy = Path(os.environ["K"]) / "prow/workload-boundaries.yaml"
    need(policy.is_file(), "missing admission policy file")
    opts = [
        "-F",
        "/dev/null",
        "-o",
        "BatchMode=yes",
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "ControlMaster=no",
        "-o",
        "ControlPath=none",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "UserKnownHostsFile=" + hosts,
    ]
    proxy = shlex.join(
        ["ssh"] + opts + ["-i", admin, "-W", "%h:%p", "k8s-admin@" + bast]
    )
    children = {"bastion": {"hosts": {"bastion-s390x-primary": {"ansible_host": bast}}}}
    ips = {bast}
    for group, output, prefix, kind, total in [
        ("masters", "control_plane_node_ips_map", "control-plane", "master", 5),
        ("workers", "worker_node_ips_map", "worker", "worker", 10),
    ]:
        mapping = out[output]
        need(
            set(mapping) == {str(i) for i in range(1, total + 1)},
            "unexpected " + group + " keys",
        )
        entries = {}
        for i in range(1, total + 1):
            name = f"{prefix}-s390x-{i}"
            addr = ip(mapping[str(i)])
            need(addr not in ips, "duplicate address")
            ips.add(addr)
            info = {
                "ansible_host": addr,
                "node_type": kind,
                "ansible_ssh_common_args": shlex.join(["-o", "ProxyCommand=" + proxy]),
            }
            if group == "masters":
                info["k8s_advertise_address"] = addr
            else:
                vol = runtime[name]
                path = (
                    "/mnt/s390x-infra-tier10"
                    if i == 5
                    else f"/mnt/s390x-tier10-worker{i}"
                )
                need(
                    vol["mount_path"] == path
                    and vol["containerd_root"] == path + "/containerd",
                    "mount mismatch",
                )
                need(
                    re.fullmatch(
                        r"[a-f0-9]{4}-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}",
                        vol["attachment_id"],
                    ),
                    "bad attachment ID",
                )
                ci = csi["workers"][name]
                need(
                    ci["internal_ip"] == addr
                    and ci["region"] == "eu-de"
                    and ci["zone"] == "eu-de-1"
                    and ci["instance_id"],
                    "bad worker metadata",
                )
            entries[name] = info
        children[group] = {"hosts": entries}
    need(
        len({v["attachment_id"] for v in runtime.values()})
        == len({v["instance_id"] for v in csi["workers"].values()})
        == 10,
        "duplicate disk or instance",
    )
    dst.mkdir(mode=0o700)
    write(dst / "inventory.json", {"all": {"children": children}})
    write(
        dst / "cluster.json",
        {
            "ansible_user": "k8s-admin",
            "ansible_become": True,
            "ansible_ssh_extra_args": shlex.join(opts),
            "ansible_ssh_private_key_file": admin,
            "ssh_private_key": admin,
            "loadbalancer": lb,
            "extra_cert": lb,
            "apiserver_port": 6443,
            "kubeconfig_path": str(dst / "admin.yaml"),
            "worker_runtime_storage": runtime,
            "bootstrap_token": secrets.token_hex(3) + "." + secrets.token_hex(8),
            "s390x_prow_build": True,
            "enable_issuer_discovery": True,
            "s390x_prow_policy_file": str(policy),
        },
    )
    write(dst / "csi.json", csi)
    print("Inventory ready. Verify host keys independently before SSH.")


def checked(obj):
    n = obj["metadata"]["name"]
    need(n in names and obj["spec"]["type"] == "vpc-service", "unexpected lease")
    s = obj["status"]
    d = s["userData"]
    need(
        d["vpc-name"] == n
        and d["region"] == "eu-de"
        and d["zone"] == "eu-de-" + n[-1]
        and d["resource-group-name"] == "rg-conformance-test"
        and d["vpc-id"]
        and d["resource-group"],
        "lease identity mismatch",
    )
    return n, s, d


def now():
    return (
        datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    )


names = {"k8s-s390x-test-vpc-eu-de-" + str(i) for i in range(1, 4)}


def leases(doc):
    items = doc["items"]
    records = [checked(o) for o in items]
    need(
        len(items) == len({d["vpc-id"] for n, s, d in records}) == 3
        and {n for n, s, d in records} == names
        and len({d["resource-group"] for n, s, d in records}) == 1,
        "expected the three distinct test VPCs",
    )
    need(
        all(s["state"] == "free" and not s.get("owner") for n, s, d in records),
        "wait for every lease to be free",
    )
    return [
        {
            "apiVersion": "boskos.k8s.io/v1",
            "kind": "ResourceObject",
            "metadata": {"name": n, "namespace": "test-pods"},
            "spec": {"type": "vpc-service"},
            "status": {
                "state": "maintenance",
                "owner": "",
                "userData": d,
                "lastUpdate": now(),
            },
        }
        for n, s, d in records
    ]


def release(current, backup):
    n, s, d = checked(current)
    expected = {i["metadata"]["name"]: i["status"]["userData"] for i in leases(backup)}
    need(
        d == expected[n] and s["state"] == "maintenance" and not s.get("owner"),
        "identity mismatch or resource in use",
    )
    return [
        {
            "op": "test",
            "path": "/metadata/resourceVersion",
            "value": current["metadata"]["resourceVersion"],
        },
        {"op": "test", "path": "/status/state", "value": "maintenance"},
        {"op": "replace", "path": "/status/state", "value": "free"},
        {"op": "replace", "path": "/status/lastUpdate", "value": now()},
    ]


def main():
    cmd, *args = sys.argv[1:]
    if cmd == "targets":
        targets(sys.stdin.read().splitlines())
    elif cmd == "review":
        review(json.load(sys.stdin), args[0])
    elif cmd == "inventory":
        inventory(args[0], json.load(sys.stdin))
    elif cmd == "hash":
        print(digest(Path(args[0])))
    elif cmd == "leases":
        folder = Path(args[0])
        records = leases(json.load(sys.stdin))
        folder.mkdir(mode=0o700)
        for item in records:
            write(folder / (item["metadata"]["name"] + ".json"), item)
    elif cmd == "release":
        print(
            json.dumps(
                release(json.load(sys.stdin), json.loads(Path(args[0]).read_text()))
            )
        )
    else:
        raise SystemExit("Use targets, review, inventory, hash, leases or release.")


if __name__ == "__main__":
    main()
