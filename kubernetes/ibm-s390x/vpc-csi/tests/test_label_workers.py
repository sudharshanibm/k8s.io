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

"""Check identity and topology validation without connecting to Kubernetes."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import unittest

spec = spec_from_file_location("label_workers", Path(__file__).resolve().parents[1] / "label-workers.py")
labels = module_from_spec(spec)
spec.loader.exec_module(labels)


class WorkerLabels(unittest.TestCase):
    def setUp(self):
        self.worker = {
            "instance_id": "0000_00000000-0000-0000-0000-000000000001",
            "internal_ip": "192.0.2.1", "region": "eu-de", "zone": "eu-de-1",
        }
        self.node = {
            "metadata": {"name": "worker-s390x-1", "labels": {}},
            "status": {
                "nodeInfo": {"architecture": "s390x"},
                "conditions": [{"type": "Ready", "status": "True"}],
                "addresses": [{"type": "InternalIP", "address": self.worker["internal_ip"]}],
            },
        }

    def test_repeated_checks_do_not_change_existing_labels(self):
        missing = labels.labels_to_add(self.node, self.worker)
        self.assertEqual(missing["storage.ibmcloud.k8s.io/vpc-csi-ready"], "true")
        self.node["metadata"]["labels"].update(missing)
        self.assertEqual(labels.labels_to_add(self.node, self.worker), {})

    def test_rejects_reused_inventory(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            labels.validate_inventory({"worker-s390x-1": self.worker, "worker-s390x-2": self.worker})

    def test_rejects_stale_worker_address(self):
        self.worker["internal_ip"] = "192.0.2.2"
        with self.assertRaisesRegex(ValueError, "InternalIP"):
            labels.labels_to_add(self.node, self.worker)

    def test_rejects_conflicting_zone(self):
        self.node["metadata"]["labels"]["topology.kubernetes.io/zone"] = "eu-de-2"
        with self.assertRaisesRegex(ValueError, "existing labels"):
            labels.labels_to_add(self.node, self.worker)

    def test_rejects_control_plane(self):
        self.node["metadata"]["labels"]["node-role.kubernetes.io/control-plane"] = ""
        with self.assertRaisesRegex(ValueError, "expected an s390x worker"):
            labels.labels_to_add(self.node, self.worker)
