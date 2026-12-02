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


DRAFT = "REPLACE_WITH_APPROVED_COMMIT_SHA"


def full_sha(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{40}", value)) and value != "0" * 40


def render(revision):
    if not full_sha(revision):
        raise ValueError("expected a nonzero full lowercase Git commit SHA")
    path = Path(__file__).resolve().parent / "applications/karpenter.yaml"
    app = yaml.safe_load(path.read_text())
    refs = [source for source in app['spec']['sources'] if source.get('ref') == 'values']
    if len(refs) != 1 or refs[0].get('targetRevision') not in ('develop', DRAFT, revision):
        raise ValueError('expected one Git values source at develop, draft, or approved revision')
    # Produce the pinned, manual variant for maintenance/rollback only.
    app['spec']['syncPolicy'].pop('automated', None)
    refs[0]['targetRevision'] = revision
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
