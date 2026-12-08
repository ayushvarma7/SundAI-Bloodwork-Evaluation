"""Retraction check (VibeCoded PR-010): recommendations and hypotheses that cite a fact retracted since, with the
clinician's decision about each. Worst first: approved (released to the person first), unreviewed, declined.

    .venv/bin/python scripts/retraction_impact.py                     # every person in the workspace
    .venv/bin/python scripts/retraction_impact.py --person SYN-001
    .venv/bin/python scripts/retraction_impact.py --json

The workspace is found the way the app finds it: ACCUM_WORKSPACE, ACCUM_NAMESPACE, ACCUM_FACTSTORE (graphiti or
memory) and ACT_WORKDIR, else the defaults in config.yaml. Read-only. Exit code 1 when anything approved cites a
retracted fact, so it can gate a release step.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))


def main(argv=None, ws=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--person", help="only this person, e.g. SYN-001")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)

    from act.review.retraction_impact import APPROVED, impact, render_text

    if ws is None:
        from accum import config
        from accum.context import Context
        from act.review.decisions import default_workdir, open_workspace

        workspace = os.environ.get("ACCUM_WORKSPACE") or str(config.resolve_path(config.get("paths.workspace")))
        namespace = os.environ.get("ACCUM_NAMESPACE") or config.get("falkordb.graph", "accum")
        ctx = Context.create(workspace=workspace, namespace=namespace,
                             factstore=os.environ.get("ACCUM_FACTSTORE", "graphiti"))
        ws = open_workspace(ctx, workdir=default_workdir(ctx))
    findings = impact(ws.ctx, ws.store, args.person)
    if args.json:
        print(json.dumps([f.as_dict() for f in findings], indent=1, default=str))
    else:
        print(render_text(findings))
    return 1 if any(f.level == APPROVED for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
