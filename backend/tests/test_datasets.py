"""Dataset import: NHANES parquet (real) + synthetic trajectories."""
import asyncio

from app.cases.ingest import ingest_any
from app.data.datasets import nhanes_records, synthetic_records


def test_nhanes_records_cleaned():
    recs = nhanes_records()
    assert len(recs) > 8000                                    # adults with >= 1 usable lab
    by_id = {r["case_id"]: r for r in recs}
    assert len(by_id) == len(recs)                             # one case per SEQN
    for r in recs:
        names = {l["name"] for l in r["labs"]}
        if not r["fasted"]:
            assert "fasting_glucose" not in names              # non-fasters' glucose dropped
        assert "99999" not in r["patient"]["medications"]      # NHANES missing-value code stripped
        assert "told_diabetes" not in r["usual_care"]          # diagnosis lives in patient.has_diabetes
    # diabetes medication counts as known diabetes even if the survey answer says no
    on_meds = [r for r in recs if r["usual_care"]["rx_metformin"] == 1]
    assert on_meds and all(r["patient"]["has_diabetes"] for r in on_meds)


def test_records_ingest_without_errors():
    recs = nhanes_records()[:200] + synthetic_records()[:40]
    cases, warnings = asyncio.run(ingest_any(recs, save=False, replace_existing=True))
    assert len(cases) == 240
    assert not [w for w in warnings if "skipped" in w]
    syn = next(c for c in cases if c.case_id.startswith("syn-"))
    assert syn.extra["series_id"] and syn.panel_date is not None
