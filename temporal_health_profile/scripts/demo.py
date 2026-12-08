"""Headless run of the section 10 demo script, from a fresh database, with a check per step.

    python scripts/demo.py            # exits nonzero if a step fails
The same steps are clickable in the UI: streamlit run app/streamlit_app.py
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from accum import config  # noqa: E402
from accum.backfill import run_queued  # noqa: E402
from accum.context import Context  # noqa: E402
from accum.fixtures import load_patient  # noqa: E402
from accum.ingest.structured.nhanes import read_csv, sample_rows  # noqa: E402
from accum.ingest.structured.nhanes_split import rows_in_split  # noqa: E402
from accum.llm_cache import has_credentials  # noqa: E402
from accum.models import now_utc  # noqa: E402
from accum.part2_api import Part2API  # noqa: E402
from accum.pipeline import ingest_nhanes_rows  # noqa: E402
from accum.registry.store import FieldProposal  # noqa: E402

D = lambda *a: datetime(*a, 23, 59, tzinfo=timezone.utc)  # noqa: E731
results: list[tuple[str, str, str]] = []


def step(name: str, ok: bool | None, detail: str = "") -> None:
    status = "PASS" if ok else ("BLOCKED" if ok is None else "FAIL")
    results.append((name, status, detail))
    print(f"[{status}] {name} {('- ' + detail) if detail else ''}")


def doses(views):
    return sorted(v.fact.value.get("dose") for v in views
                  if v.fact.concept_id == "c.medication" and v.fact.value.get("dose"))


def main() -> int:
    ws = config.resolve_path("var/demo_ws")
    ctx0 = Context.create(workspace=ws, namespace="demo")
    ctx0.factstore.drop_namespace()
    ctx0.close()
    shutil.rmtree(ws, ignore_errors=True)
    ctx = Context.create(workspace=ws, namespace="demo")
    api = Part2API(ctx)

    # 1. SYN-001, slider and as-known-at both September 2024
    load_patient(ctx, "SYN-001", only=["d1", "d2", "d3", "d4"])
    v = ctx.views.as_of("SYN-001", D(2024, 9, 1), known_at=D(2024, 9, 1))
    pen = [x for x in v if x.fact.concept_id == "c.allergy" and x.fact.item_key == "penicillin"]
    step("1. Sept 2024 / known Sept 2024: metformin 500 mg, penicillin allergy listed",
         doses(v) == ["500 mg"] and bool(pen), f"doses={doses(v)}, penicillin={'yes' if pen else 'no'}")

    # 2. As known today: allergy gone but in history
    v_now = ctx.views.as_of("SYN-001", D(2024, 9, 1), known_at=now_utc())
    gone = not [x for x in v_now if x.fact.concept_id == "c.allergy" and x.fact.item_key == "penicillin"]
    hist = [x for x in ctx.views.timeline("SYN-001", "c.allergy") if x.retracted]
    step("2. Known today: penicillin allergy gone (entered in error), still in history", gone and bool(hist))

    # 3. Ingest the 2025-06-10 note live
    load_patient(ctx, "SYN-001", only=["d5"])
    tl = {x.fact.value.get("dose"): x for x in ctx.views.timeline("SYN-001", "metformin")}
    step("3. 2025-06-10 note: 500 mg closes, 1000 mg opens",
         tl["500 mg"].closed and tl["500 mg"].fact.valid_to == datetime(2025, 6, 10, tzinfo=timezone.utc)
         and not tl["1000 mg"].closed)

    # 4. Late lab report
    lp = load_patient(ctx, "SYN-001", only=["d6"])
    ldl = [x.fact for x in ctx.views.as_of("SYN-001", D(2023, 9, 1)) if x.fact.concept_id == "c.ldl_c"]
    step("4. Late lab: LDL appears in Aug 2023, recorded today",
         any(f.valid_from.date().isoformat() == "2023-08-14" and f.recorded_at.date() == now_utc().date() for f in ldl))

    # 5. Act as Part 2: request tick_exposure, backfill, toggle as-known-at
    t_before = now_utc()
    res = api.request_fields([FieldProposal(
        name="tick_exposure", aliases=["tick bite", "tick contact"], kind="event",
        value_type={"status": ["present", "absent", "unknown"], "date": "optional", "location": "optional"},
        description="Documented or patient-reported tick bite, or time spent in tick habitat.")],
        requested_by="part2:demo", reason="Distinguish Lyme arthritis from reactive arthritis")
    step("5a. Request tick_exposure (auto-approved, backfill queued)", res[0].status == "active")
    reports = run_queued(ctx, patients=["SYN-001"], strict=False)
    missing = (ctx.llm.missing_credentials() if hasattr(ctx.llm, "missing_credentials")
               else [] if has_credentials() else ["ANTHROPIC_API_KEY"])
    if missing and reports and reports[0].errors:
        step("5b. Backfill finds the June 2024 note and shows it in the past", None,
             f"needs {', '.join(missing)} (narrow LLM extraction); job recorded as incomplete")
    else:
        before = [x for x in ctx.views.as_known_at("SYN-001", t_before) if x.fact.concept_id == "c.tick_exposure"]
        after = [x for x in ctx.views.as_of("SYN-001", D(2024, 6, 5)) if x.fact.concept_id == "c.tick_exposure"]
        step("5b. Backfill finds the June 2024 note and shows it in the past", not before and bool(after))

    # 6. 200 NHANES adults + eval report
    csv_path = config.resolve_path(config.get("nhanes.csv"))
    if csv_path.exists():
        header, rows = read_csv(csv_path)
        stats = ingest_nhanes_rows(ctx, sample_rows(rows_in_split(rows, "train"), 200, 42), header)
        step("6a. Load 200 NHANES adults", stats["rows"] == 200, f"{stats['facts']} facts")
    else:
        step("6a. Load 200 NHANES adults", False, "CSV missing")
    report = ROOT / "eval" / "report.md"
    step("6b. Eval report present (python eval/run_eval.py)", report.exists(), str(report.relative_to(ROOT)))

    failed = [r for r in results if r[1] == "FAIL"]
    blocked = [r for r in results if r[1] == "BLOCKED"]
    print(f"\n{len(results) - len(failed) - len(blocked)} passed, {len(failed)} failed, {len(blocked)} blocked")
    return 1 if failed or blocked else 0


if __name__ == "__main__":
    sys.exit(main())
