# Copyright 2026 The Kubernetes Authors.
# SPDX-License-Identifier: Apache-2.0

"""Materialize Prow manifests outside Git using site-specific resource identifiers."""

import os
import re
import shutil
import sys
from pathlib import Path


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python3 render-prow.py NEW_DIRECTORY")
    os.umask(0o077)
    repo = Path(__file__).resolve().parents[3]
    target = Path(sys.argv[1]).resolve()
    if target == repo or repo in target.parents or target.exists():
        raise SystemExit("Choose a new directory outside the source tree.")
    values = {
        "secrets.yaml": (
            "S390X_JOB_SECRET_ID",
            r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}",
        ),
        "boskos-preclean.py": ("S390X_TEST_GROUP_ID", r"[a-f0-9]{32}"),
    }
    src = repo / "kubernetes/ibm-s390x/prow"
    rendered = {}
    for name, (key, pattern) in values.items():
        value = os.getenv(key, "")
        if not re.fullmatch(pattern, value):
            raise SystemExit(f"Missing or malformed {key}. Use the ID only.")
        template = (src / name).read_text()
        token = f"__{key}__"
        if template.count(token) != 1:
            raise SystemExit(f"Unexpected template in {name}")
        rendered[name] = template.replace(token, value)
    shutil.copytree(src, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name, content in rendered.items():
        (target / name).write_text(content)


if __name__ == "__main__":
    main()
