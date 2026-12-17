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

"""Clean aged test network leftovers while holding a single Boskos resource."""

import argparse
import datetime as dt
import json
from pathlib import Path
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request


OWNER = "s390x-boskos-preclean"
LEASE_STATE = "preclean"
CLUSTER = "https://kubernetes.default.svc"
VPC_API = "https://eu-de.private.iaas.cloud.ibm.com/v1/"
RESOURCE_API = CLUSTER + "/apis/boskos.k8s.io/v1/namespaces/test-pods/resources/"
API_VERSION = {"version": "2025-06-24", "generation": "2"}
RESOURCE_NAMES = (
    "k8s-s390x-test-vpc-eu-de-1",
    "k8s-s390x-test-vpc-eu-de-2",
    "k8s-s390x-test-vpc-eu-de-3",
)
RESOURCE_GROUP_ID = "__S390X_TEST_GROUP_ID__"  # rg-conformance-test
MIN_AGE = dt.timedelta(hours=3)
RECOVER_AFTER = dt.timedelta(minutes=20)
SA = Path("/var/run/secrets/kubernetes.io/serviceaccount")


def now():
    return dt.datetime.now(dt.timezone.utc)


def stamp(value):
    return dt.datetime.fromisoformat(value)


def request(url, *, headers=None, data=None, method=None, context=None):
    req = urllib.request.Request(url, headers=headers or {}, data=data, method=method)
    with urllib.request.urlopen(req, context=context, timeout=20) as response:
        body = response.read()
    return json.loads(body) if body else None


def kubernetes(name, patch=None):
    headers = {"Authorization": "Bearer " + (SA / "token").read_text().strip()}
    if patch is not None:
        headers["Content-Type"] = "application/json-patch+json"
    return request(
        RESOURCE_API + name,
        headers=headers,
        data=json.dumps(patch).encode() if patch is not None else None,
        method="PATCH" if patch is not None else None,
        context=ssl.create_default_context(cafile=str(SA / "ca.crt")),
    )


def transition(resource, state, owner):
    status = resource["status"] | {"state": state, "owner": owner, "lastUpdate": now().isoformat()}
    return kubernetes(resource["metadata"]["name"], [
        {"op": "test", "path": "/metadata/resourceVersion", "value": resource["metadata"]["resourceVersion"]},
        {"op": "replace", "path": "/status", "value": status},
    ])


def ibm_login():
    key_file = Path("/var/run/boskos-ibm/api-key")
    deadline = time.monotonic() + 150
    wait_logged = False
    while True:
        # Reopen the projected key file so a sync can replace an expired credential.
        key = key_file.read_text().strip()
        data = urllib.parse.urlencode({"grant_type": "urn:ibm:params:oauth:grant-type:apikey", "apikey": key})
        try:
            token = request("https://iam.cloud.ibm.com/identity/token", headers={
                "Content-Type": "application/x-www-form-urlencoded", "User-Agent": OWNER,
            }, data=data.encode())
        except urllib.error.HTTPError as error:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or error.code not in (400, 401, 429, 500, 502, 503, 504):
                raise RuntimeError(f"IBM IAM token exchange failed with HTTP {error.code}") from error
            if not wait_logged:
                print(f"IBM IAM returned HTTP {error.code}; retrying with the mounted credential", flush=True)
                wait_logged = True
            time.sleep(min(15, remaining))
        else:
            return {"Authorization": "Bearer " + token["access_token"], "User-Agent": OWNER}


def cloud_url(path, **params):
    return VPC_API + path + "?" + urllib.parse.urlencode(API_VERSION | params)


def list_cloud(kind, headers, vpc_id, group_id):
    url = cloud_url(kind, limit="100", **{"vpc.id": vpc_id, "resource_group.id": group_id})
    while url:
        if not url.startswith(VPC_API):
            raise ValueError("unexpected IBM pagination URL")
        result = request(url, headers=headers)
        for item in result[kind]:
            if item.get("vpc", {}).get("id") == vpc_id and item["resource_group"]["id"] == group_id:
                yield item
        url = (result.get("next") or {}).get("href")


def expired(item):
    return (item["name"].startswith(("config", "conformance"))
            and now() - stamp(item["created_at"]) >= MIN_AGE)


def candidates(meta, headers):
    scope = (headers, meta["vpc-id"], meta["resource-group"])
    if any(list_cloud("instances", *scope)):
        return []

    subnets = list(list_cloud("subnets", *scope))
    attached_gateways = {(subnet.get("public_gateway") or {}).get("id") for subnet in subnets}
    gateways = list_cloud("public_gateways", *scope)
    return ([("subnets", subnet) for subnet in subnets if expired(subnet)]
            + [("public_gateways", gateway) for gateway in gateways
               if gateway["id"] not in attached_gateways and expired(gateway)])


def wait_for_deletion(url, headers):
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            request(url, headers=headers)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return
            raise
        time.sleep(5)
    raise RuntimeError("IBM Cloud has not completed a pre-clean deletion")


def process(name, headers, check_only=False):
    resource = kubernetes(name)
    status = resource["status"]
    recovering = (status["state"] == LEASE_STATE and status.get("owner") == OWNER
                  and now() - stamp(status["lastUpdate"]) >= RECOVER_AFTER)
    if not recovering and (status["state"] != "free" or status.get("owner")):
        print(f"{name}: lease unavailable", flush=True)
        return

    meta = status["userData"]
    vpc = request(cloud_url("vpcs/" + meta["vpc-id"]), headers=headers)
    if (resource["spec"]["type"] != "vpc-service" or meta["region"] != "eu-de"
            or vpc["name"] != name or meta["resource-group"] != RESOURCE_GROUP_ID
            or vpc["resource_group"]["id"] != RESOURCE_GROUP_ID):
        raise ValueError(f"{name}: resource does not match the known conformance VPC")
    if recovering:
        scope = (headers, meta["vpc-id"], meta["resource-group"])
        if check_only or any(item["status"] == "deleting"
                             for kind in ("subnets", "public_gateways") for item in list_cloud(kind, *scope)):
            print(f"{name}: retaining the pre-clean lease", flush=True)
            return
        resource = transition(resource, "free", "")

    work = candidates(meta, headers)
    if not work:
        print(f"{name}: no eligible leftovers", flush=True)
        return
    if check_only:
        print(f"{name}: {len(work)} eligible leftovers (check only)", flush=True)
        return

    try:
        transition(resource, LEASE_STATE, OWNER)
    except urllib.error.HTTPError as error:
        if error.code not in (409, 422):
            raise
        print(f"{name}: lease changed before cleanup", flush=True)
        return

    for kind, item in candidates(meta, headers):
        current = kubernetes(name)["status"]
        if current["state"] != LEASE_STATE or current.get("owner") != OWNER:
            raise ValueError(f"{name}: pre-clean lease was lost")
        url = cloud_url(kind + "/" + item["id"])
        try:
            request(url, headers=headers, method="DELETE")
        except urllib.error.HTTPError as error:
            if error.code not in (404, 409):
                raise
            print(f"{name}: {kind}/{item['name']} returned HTTP {error.code}", flush=True)
            continue
        wait_for_deletion(url, headers)
        print(f"{name}: deleted {kind}/{item['name']}", flush=True)

    current = kubernetes(name)
    if current["status"]["state"] == LEASE_STATE and current["status"].get("owner") == OWNER:
        transition(current, "free", "")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    headers = ibm_login()
    for name in RESOURCE_NAMES:
        process(name, headers, args.check)


if __name__ == "__main__":
    main()
