#!/usr/bin/env python3
"""Render ONLY the controller Application at an approved immutable Git commit.

No API calls, credentials or sync operations. Verify that the commit is merged
and contains the referenced values before registering the rendered Application.
Workers are deliberately excluded from this first-install path.
"""
import argparse
from pathlib import Path
import re

import yaml


def render(revision):
    if not re.fullmatch(r"[0-9a-f]{40}", revision) or revision == "0" * 40:
        raise ValueError("expected a nonzero full lowercase Git commit SHA")
    path = Path(__file__).resolve().parent / "applications/karpenter.yaml"
    app = yaml.safe_load(path.read_text())
    for source in app["spec"]["sources"]:
        if source.get("ref") == "values":
            source["targetRevision"] = revision
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    try:
        app = render(args.revision)
    except ValueError as exc:
        parser.exit(2, str(exc) + "\n")
    print(yaml.safe_dump(app, sort_keys=False), end="")
