"""Evidence watch with PubMed / PubChem mocked: offline and deterministic."""
import csv

import pytest
from fastapi.testclient import TestClient

from app.guideline import evidence_watch as w
from app.guideline.api import app
from app.guideline.rules import load_rules

KNOWN = "18539917"  # ACCORD, already in papers.csv


def fake_get_json(url):
    if "pubchem" in url:
        return {"PropertyTable": {"Properties": [{"CID": 4091, "MolecularFormula": "C4H11N5",
                                                  "MolecularWeight": "129.16", "IUPACName": "3-(diaminomethylidene)-1,1-dimethylguanidine"}]}}
    if "esearch" in url and "standards+of+care" in url:
        return {"esearchresult": {"count": "3", "idlist": ["900", "901", "902"]}}
    if "esearch" in url:
        return {"esearchresult": {"count": "2", "idlist": ["111", KNOWN]}}
    if "esummary" in url:
        res = {
            "111": {"title": "A new trial.", "source": "J Test", "pubdate": "2026 Oct", "sortfirstauthor": "Doe J",
                    "pubtype": ["Randomized Controlled Trial"], "articleids": [{"idtype": "doi", "value": "10.1/x"}]},
            KNOWN: {"title": "ACCORD", "source": "N Engl J Med", "pubdate": "2008", "sortfirstauthor": "ACCORD",
                    "pubtype": [], "articleids": []},
            "900": {"title": "2. Diagnosis and Classification of Diabetes: Standards of Care in Diabetes-2027",
                    "source": "Diabetes Care", "pubdate": "2027 Jan 1", "sortfirstauthor": "ADA",
                    "pubtype": ["Journal Article"], "articleids": [{"idtype": "doi", "value": "10.2337/dc27-S002"}]},
            "901": {"title": "11. Chronic Kidney Disease and Risk Management: Standards of Care in Diabetes-2027",
                    "source": "Diabetes Care", "pubdate": "2027 Jan 1", "sortfirstauthor": "ADA",
                    "pubtype": [], "articleids": []},
            "902": {"title": "2. Diagnosis and Classification of Diabetes: Standards of Care in Diabetes-2026",
                    "source": "Diabetes Care", "pubdate": "2026 Jan 1", "sortfirstauthor": "ADA",
                    "pubtype": [], "articleids": []},
        }
        ids = url.split("id=")[1].split("&")[0].replace("%2C", ",").split(",")
        return {"result": {i: res[i] for i in ids if i in res}}
    raise AssertionError(url)


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    monkeypatch.setattr(w, "_get_json", fake_get_json)
    monkeypatch.setattr(w, "CACHE", tmp_path / "watch.json")
    monkeypatch.setattr(w, "REPORT", tmp_path / "new_candidates.md")


def test_every_rule_has_a_query():
    assert {r.rule_id for r in load_rules()} <= set(w.queries())


def test_search_excludes_known_papers_and_filters_designs():
    r = w.search_new("DM_UACR", days=365)
    assert [c["pmid"] for c in r["candidates"]] == ["111"]
    assert r["already_cited_in_results"] == 1
    assert "humans[mh]" in r["query"] and "randomized controlled trial[pt]" in r["query"]


def test_ada_newer_edition_detected():
    a = w.ada_check()
    assert a["cited_edition"] == 2026 and a["latest_edition_in_pubmed"] == 2027
    assert a["newer_edition_available"] is True
    assert [s["section"] for s in a["sections_used"]] == ["§2", "§11"]


def test_pubchem_only_for_named_compound():
    res = w.check(["PRE_METFORMIN", "DM_UACR"], with_ada=False)
    by = {r["rule_id"]: r for r in res["rules"]}
    assert by["PRE_METFORMIN"]["pubchem"]["cid"] == 4091
    assert "pubchem" not in by["DM_UACR"]


def test_report_written(tmp_path):
    p = w.write_report(w.check(["DM_UACR"]), tmp_path / "r.md")
    text = p.read_text()
    assert "unreviewed" in text and "PMID" in text and "ADA Standards of Care 2027 is out" in text


def test_check_never_touches_rules_or_evidence():
    before = (w.RULES_DIR / "rule_table.csv").read_text(), w.EVIDENCE_CSV.read_text()
    w.check(None, with_ada=True)
    assert ((w.RULES_DIR / "rule_table.csv").read_text(), w.EVIDENCE_CSV.read_text()) == before


def test_accept_validates_rule_and_duplicates(tmp_path, monkeypatch):
    with pytest.raises(w.WatchError):
        w.accept("111", "NOT_A_RULE", "x")
    with pytest.raises(w.WatchError):
        w.accept(KNOWN, "DM_UACR", "x")
    csv_copy = tmp_path / "papers.csv"
    csv_copy.write_text(w.EVIDENCE_CSV.read_text())
    monkeypatch.setattr(w, "EVIDENCE_CSV", csv_copy)
    monkeypatch.setattr(w, "_has_humans_mesh", lambda pmid: True)
    row = w.accept("111", "DM_UACR", "new finding")
    assert row["study_type"] == "RCT" and row["human_subjects"] == "yes"
    assert any(r["pmid"] == "111" for r in csv.DictReader(open(csv_copy)))


def test_api_endpoints():
    c = TestClient(app)
    assert c.get("/evidence/DM_UACR").json()["papers"]
    assert c.get("/evidence/NOPE").status_code == 404
    r = c.post("/evidence/check", json={"rule_ids": ["DM_UACR"], "ada": False})
    assert r.status_code == 200 and r.json()["n_candidates"] == 1
    assert c.post("/evidence/check", json={"rule_ids": ["NOPE"]}).status_code == 404
    assert c.get("/guidelines/ada").json()["newer_edition_available"] is True


def test_summaries_batched_across_rules(monkeypatch):
    calls = []

    def counting(url):
        calls.append(url)
        return fake_get_json(url)
    monkeypatch.setattr(w, "_get_json", counting)
    w.check(["DM_UACR", "DM_EGFR", "DM_BP"], with_ada=False)
    assert sum("esummary" in u for u in calls) == 1      # one batched summary call, not one per rule
    assert sum("esearch" in u for u in calls) == 3


def test_full_check_runs_in_background():
    import time as _t
    from app.guideline import api as _api
    _api._JOB.clear(); _api._JOB["status"] = "idle"
    c = TestClient(app)
    r = c.post("/evidence/check", json={})           # all rules -> background job
    assert r.status_code == 202 and r.json()["status"] == "running" and r.json()["total"] == len(w.queries())
    for _ in range(100):
        s = c.get("/evidence/latest").json()
        if s["status"] != "running":
            break
        _t.sleep(0.05)
    assert s["status"] == "done" and s["done"] == s["total"]
    assert s["result"]["n_candidates"] >= 1
