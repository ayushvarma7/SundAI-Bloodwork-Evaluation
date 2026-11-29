"""Evidence watch: look for NEW evidence per rule (PubMed), check for a newer ADA Standards of Care edition,
and fetch PubChem records for compounds a rule names. It only reports; it never edits rules or evidence.

A person reviews the candidates and accepts a paper with `--accept PMID --rule RULE_ID`, which re-verifies it
against PubMed and appends it to evidence/papers.csv (then app.corpus.fetch can add its open-access PDF).

CLI (from backend/):
  uv run python -m app.guideline.evidence_watch                      # all rules, last 365 days -> evidence/new_candidates.md
  uv run python -m app.guideline.evidence_watch --rule DM_UACR --days 730
  uv run python -m app.guideline.evidence_watch --ada                # ADA edition check only
  uv run python -m app.guideline.evidence_watch --accept 12345678 --rule DM_UACR --why "one-line finding"

Set NCBI_API_KEY to raise the PubMed rate limit (3/s without a key, 10/s with one).
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from .rules import REPO, RULES_DIR, load_rules

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
PUBCHEM = "https://pubchem.ncbi.nlm.nih.gov/rest/pug/"
EVIDENCE_CSV = REPO / "evidence" / "papers.csv"
REPORT = REPO / "evidence" / "new_candidates.md"
CACHE = Path(os.environ.get("EVIDENCE_WATCH_CACHE", REPO / "backend" / ".cache" / "evidence_watch.json"))
# Study designs worth a reviewer's time; everything is restricted to human studies.
STUDY_FILTER = ("humans[mh] AND (randomized controlled trial[pt] OR meta-analysis[pt] OR systematic review[pt] "
                "OR practice guideline[pt] OR guideline[pt])")
ADA_QUERY = "standards of care in diabetes[ti] AND diabetes care[ta]"
# Sections of the ADA Standards our rule table cites (section number -> topic)
ADA_SECTIONS_USED = {2: "Diagnosis and Classification", 3: "Prevention or Delay", 4: "Comprehensive Medical Evaluation",
                     6: "Glycemic Goals", 9: "Pharmacologic Approaches", 10: "Cardiovascular Disease and Risk Management",
                     11: "Chronic Kidney Disease", 13: "Older Adults"}
_last_call = [0.0]


class WatchError(RuntimeError):
    pass


def _get_json(url: str) -> dict:
    """GET JSON with NCBI-friendly pacing. Single seam for tests to replace."""
    gap = 0.12 if os.environ.get("NCBI_API_KEY") else 0.4
    wait = _last_call[0] + gap - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(url, headers={"User-Agent": "bloodwork-evidence-watch/1.0"})
    last: Exception | None = None
    for attempt in range(3):  # retry rate limits (429) and transient server errors with backoff
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            last = e
            if e.code not in (429, 500, 502, 503, 504):
                break
            time.sleep(1.5 * (attempt + 1))
        except Exception as e:  # network, bad JSON
            last = e
            time.sleep(1.0)
        finally:
            _last_call[0] = time.monotonic()
    raise WatchError(f"request failed: {url[:90]}...: {last}") from last


def _eutils(tool: str, **params) -> dict:
    params.update(retmode="json", tool="bloodwork-evidence-watch")
    if os.environ.get("NCBI_API_KEY"):
        params["api_key"] = os.environ["NCBI_API_KEY"]
    return _get_json(f"{EUTILS}{tool}.fcgi?{urllib.parse.urlencode(params)}")


@lru_cache(maxsize=1)
def queries() -> dict[str, dict]:
    path = RULES_DIR / "evidence_queries.csv"
    return {r["rule_id"]: r for r in csv.DictReader(open(path, newline=""))} if path.exists() else {}


def known_pmids() -> set[str]:
    if not EVIDENCE_CSV.exists():
        return set()
    return {r["pmid"] for r in csv.DictReader(open(EVIDENCE_CSV, newline="")) if r.get("pmid")}


def _summaries(pmids: list[str]) -> list[dict]:
    if not pmids:
        return []
    res: dict = {}
    for i in range(0, len(pmids), 200):  # one call per 200 PMIDs
        res.update(_eutils("esummary", db="pubmed", id=",".join(pmids[i:i + 200]))["result"])
    out = []
    for p in pmids:
        s = res.get(p)
        if not s or "error" in s:
            continue
        out.append({
            "pmid": p, "title": s.get("title", "").rstrip("."), "journal": s.get("source", ""),
            "pubdate": s.get("pubdate", ""), "first_author": s.get("sortfirstauthor", ""),
            "pubtypes": s.get("pubtype", []),
            "doi": next((a["value"] for a in s.get("articleids", []) if a.get("idtype") == "doi"), None),
            "url": f"https://pubmed.ncbi.nlm.nih.gov/{p}/",
        })
    return out


def _search_ids(rule_id: str, days: int, limit: int, have: set[str]) -> tuple[dict, list[str]]:
    """esearch only: rule header + the fresh PMIDs (summaries fetched later, batched across rules)."""
    q = queries().get(rule_id)
    if not q:
        raise WatchError(f"no query for {rule_id} in rules/evidence_queries.csv")
    since = (date.today() - timedelta(days=days)).strftime("%Y/%m/%d")
    term = f"({q['pubmed_query']}) AND {STUDY_FILTER}"
    r = _eutils("esearch", db="pubmed", term=term, sort="pub_date", retmax=limit * 3,
                datetype="pdat", mindate=since, maxdate=date.today().strftime("%Y/%m/%d"))["esearchresult"]
    ids = r.get("idlist", [])
    fresh = [p for p in ids if p not in have][:limit]
    return ({"rule_id": rule_id, "query": term, "since": since, "total_matches": int(r.get("count", 0)),
             "already_cited_in_results": len([p for p in ids if p in have])}, fresh)


def search_new(rule_id: str, days: int = 365, limit: int = 8) -> dict:
    """New human RCTs / meta-analyses / reviews / guidelines for one rule, excluding papers we already cite."""
    item, fresh = _search_ids(rule_id, days, limit, known_pmids())
    item["candidates"] = _summaries(fresh)
    return item


def _edition_year(title: str) -> int | None:
    m = re.search(r"Standards of Care in Diabetes\W{0,3}(20\d\d)", title)
    return int(m.group(1)) if m else None


def _cited_ada_edition() -> int | None:
    years = [int(y) for r in load_rules() for y in re.findall(r"ADA Standards of Care (20\d\d)", r.source)]
    return max(years) if years else None


def ada_check() -> dict:
    """Is there an ADA Standards of Care edition newer than the one rule_table.csv cites? List its sections we use."""
    r = _eutils("esearch", db="pubmed", term=ADA_QUERY, sort="pub_date", retmax=60)["esearchresult"]
    docs = _summaries(r.get("idlist", []))
    by_year: dict[int, list[dict]] = {}
    for d in docs:
        y = _edition_year(d["title"])
        if y:
            by_year.setdefault(y, []).append(d)
    latest = max(by_year) if by_year else None
    cited = _cited_ada_edition()
    sections = []
    for d in by_year.get(latest, []):
        m = re.match(r"\s*(\d+)\.", d["title"])
        n = int(m.group(1)) if m else None
        if n in ADA_SECTIONS_USED:
            sections.append({"section": f"§{n}", "topic": ADA_SECTIONS_USED[n], "pmid": d["pmid"],
                             "title": d["title"], "doi": d["doi"], "url": d["url"]})
    sections.sort(key=lambda s: int(s["section"][1:]))
    newer = bool(latest and cited and latest > cited)
    return {"cited_edition": cited, "latest_edition_in_pubmed": latest, "newer_edition_available": newer,
            "action": (f"ADA Standards of Care {latest} is out: re-verify every rule citing {cited} "
                       f"(sections below) before the next release." if newer else
                       "Rule table cites the latest ADA edition found in PubMed."),
            "sections_used": sections}


def pubchem(compound: str) -> dict:
    """Official PubChem record for a compound a rule names (reference only; never shown in patient text)."""
    name = urllib.parse.quote(compound)
    props = _get_json(f"{PUBCHEM}compound/name/{name}/property/MolecularFormula,MolecularWeight,IUPACName/JSON")
    p = props["PropertyTable"]["Properties"][0]
    cid = p["CID"]
    return {"compound": compound, "cid": cid, "formula": p.get("MolecularFormula"),
            "molecular_weight": p.get("MolecularWeight"), "iupac_name": p.get("IUPACName"),
            "url": f"https://pubchem.ncbi.nlm.nih.gov/compound/{cid}"}


def check(rule_ids: list[str] | None = None, days: int = 365, limit: int = 8, with_ada: bool = True,
          progress=None) -> dict:
    """Search every rule (one esearch each), then ONE batched esummary for all fresh PMIDs.
    `progress(done, total)` is called after each rule so a caller can show a counter."""
    ids = rule_ids or list(queries())
    have = known_pmids()
    per_rule, errors, fresh_by_rule = [], [], {}
    compounds: dict[str, dict] = {}
    for n, rid in enumerate(ids, 1):
        try:
            item, fresh = _search_ids(rid, days, limit, have)
            fresh_by_rule[rid] = fresh
            comp = (queries().get(rid) or {}).get("pubchem_compound")
            if comp:
                compounds.setdefault(comp, pubchem(comp))
                item["pubchem"] = compounds[comp]
            per_rule.append(item)
        except WatchError as e:
            errors.append({"rule_id": rid, "error": str(e)})
        if progress:
            progress(n, len(ids))
    all_fresh = list(dict.fromkeys(p for v in fresh_by_rule.values() for p in v))
    try:
        summ = {s["pmid"]: s for s in _summaries(all_fresh)}
    except WatchError as e:
        summ = {}
        errors.append({"rule_id": "*", "error": f"summaries: {e}"})
    for item in per_rule:
        item["candidates"] = [summ[p] for p in fresh_by_rule.get(item["rule_id"], []) if p in summ]
    out = {"checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "days": days,
           "rules": per_rule, "errors": errors,
           "n_candidates": sum(len(r["candidates"]) for r in per_rule),
           "note": "Candidates are unreviewed. Nothing here changes a rule or a plan until a reviewer accepts a paper."}
    if with_ada:
        try:
            out["ada"] = ada_check()
        except WatchError as e:
            out["ada"] = {"error": str(e)}
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(out, indent=1))
    return out


def write_report(result: dict, path: Path | None = None) -> Path:
    path = path or REPORT
    lines = ["# New evidence candidates (unreviewed)", "",
             f"Checked {result['checked_at']} · last {result['days']} days · human RCTs, meta-analyses, systematic "
             "reviews and guidelines only · papers already in `papers.csv` are excluded.", "",
             "Accept one with: `cd backend && uv run python -m app.guideline.evidence_watch --accept PMID --rule RULE_ID "
             "--why \"one-line finding\"`", ""]
    ada = result.get("ada") or {}
    if ada and "error" not in ada:
        flag = "⚠️ " if ada["newer_edition_available"] else "✓ "
        lines += ["## ADA Standards of Care", "", flag + ada["action"], "",
                  f"Cited in rule table: **{ada['cited_edition']}** · latest in PubMed: **{ada['latest_edition_in_pubmed']}**", ""]
        if ada["sections_used"]:
            lines += ["| Section | Topic | Link |", "|---|---|---|"]
            lines += [f"| {s['section']} | {s['topic']} | [PMID {s['pmid']}]({s['url']}) |" for s in ada["sections_used"]]
            lines.append("")
    for r in result["rules"]:
        lines += [f"## `{r['rule_id']}` ({len(r['candidates'])} new of {r['total_matches']} matches since {r['since']})", ""]
        if r.get("pubchem"):
            pc = r["pubchem"]
            lines += [f"PubChem: [{pc['compound']} (CID {pc['cid']})]({pc['url']}) · {pc['formula']}", ""]
        if not r["candidates"]:
            lines += ["No new candidates.", ""]
            continue
        lines += ["| PMID | Paper | Type | Date |", "|---|---|---|---|"]
        for c in r["candidates"]:
            t = ", ".join(x for x in c["pubtypes"] if x in ("Randomized Controlled Trial", "Meta-Analysis",
                                                              "Systematic Review", "Practice Guideline", "Guideline")) or "—"
            lines.append(f"| [{c['pmid']}]({c['url']}) | {c['first_author']}. *{c['title']}*. {c['journal']} | {t} | {c['pubdate']} |")
        lines.append("")
    for e in result["errors"]:
        lines.append(f"- ⚠️ `{e['rule_id']}`: {e['error']}")
    path.write_text("\n".join(lines) + "\n")
    return path


def _has_humans_mesh(pmid: str) -> bool:
    """True if the PubMed record carries the MeSH heading 'Humans' (efetch XML)."""
    import xml.etree.ElementTree as ET
    params = {"db": "pubmed", "id": pmid, "retmode": "xml", "tool": "bloodwork-evidence-watch"}
    if os.environ.get("NCBI_API_KEY"):
        params["api_key"] = os.environ["NCBI_API_KEY"]
    try:
        with urllib.request.urlopen(f"{EUTILS}efetch.fcgi?{urllib.parse.urlencode(params)}", timeout=30) as r:
            root = ET.fromstring(r.read())
    except Exception as e:
        raise WatchError(f"efetch failed for {pmid}: {e}") from e
    return "Humans" in [m.text for m in root.findall(".//MeshHeading/DescriptorName")]


def accept(pmid: str, rule_id: str, why: str) -> dict:
    """Re-verify a candidate against PubMed (Humans MeSH, metadata) and append it to evidence/papers.csv."""
    if rule_id not in {r.rule_id for r in load_rules()}:
        raise WatchError(f"unknown rule {rule_id}")
    if pmid in known_pmids():
        raise WatchError(f"PMID {pmid} is already in papers.csv")
    s = _summaries([pmid])
    if not s:
        raise WatchError(f"PMID {pmid} not found in PubMed")
    s = s[0]
    humans = _has_humans_mesh(pmid)
    ptypes = set(s["pubtypes"])
    stype = ("Meta-analysis" if "Meta-Analysis" in ptypes else "RCT" if "Randomized Controlled Trial" in ptypes else
             "Systematic review" if "Systematic Review" in ptypes else
             "Guideline / recommendation" if ptypes & {"Practice Guideline", "Guideline"} else "Other")
    year = re.match(r"(\d{4})", s["pubdate"])
    row = {"rule_ids": rule_id, "pmid": pmid, "doi": s["doi"] or "", "first_author": s["first_author"],
           "year": year.group(1) if year else "", "journal": s["journal"], "title": s["title"], "study_type": stype,
           "human_subjects": "yes" if humans else "check", "key_finding": why, "pubmed_url": s["url"],
           "doi_url": f"https://doi.org/{s['doi']}" if s["doi"] else ""}
    rows = list(csv.DictReader(open(EVIDENCE_CSV, newline="")))
    w = csv.DictWriter(open(EVIDENCE_CSV, "w", newline=""), fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(rows + [row])
    return row


def sync_ada(result: dict | None = None) -> list[dict]:
    """Add/refresh one papers.csv row per ADA Standards section the rule table cites, linked to those rules."""
    ada = result or ada_check()
    sec_rules: dict[str, list[str]] = {}
    for r in load_rules():
        if "ADA" not in r.source:
            continue
        for n in re.findall(r"§(\d+)", r.section):
            sec_rules.setdefault(f"§{n}", []).append(r.rule_id)
    rows = list(csv.DictReader(open(EVIDENCE_CSV, newline="")))
    fields = list(rows[0])
    keep = [r for r in rows if not r["title"].endswith(f"Standards of Care in Diabetes-{ada['latest_edition_in_pubmed']}")]
    added = []
    for s in ada["sections_used"]:
        rules = sec_rules.get(s["section"], [])
        if not rules:
            continue
        added.append({"rule_ids": ";".join(sorted(rules)), "pmid": s["pmid"], "doi": s["doi"] or "",
                      "first_author": "American Diabetes Association Professional Practice Committee",
                      "year": str(ada["latest_edition_in_pubmed"] - 1), "journal": "Diabetes Care",
                      "title": s["title"], "study_type": "Guideline / recommendation", "human_subjects": "yes",
                      "key_finding": f"ADA Standards of Care {ada['latest_edition_in_pubmed']} {s['section']} "
                                     f"({s['topic']}): source of the thresholds in these rules",
                      "pubmed_url": s["url"], "doi_url": f"https://doi.org/{s['doi']}" if s["doi"] else ""})
    w = csv.DictWriter(open(EVIDENCE_CSV, "w", newline=""), fieldnames=fields, lineterminator="\n")
    w.writeheader()
    w.writerows(keep + added)
    return added


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rule", action="append", help="rule_id (repeatable); default all")
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--limit", type=int, default=8)
    ap.add_argument("--ada", action="store_true", help="only the ADA edition check")
    ap.add_argument("--accept", metavar="PMID")
    ap.add_argument("--why", default="")
    ap.add_argument("--sync-ada", action="store_true", help="link rules to the current ADA section records in papers.csv")
    a = ap.parse_args()
    if a.accept:
        if not a.rule or len(a.rule) != 1 or not a.why:
            ap.error("--accept needs exactly one --rule and a --why")
        row = accept(a.accept, a.rule[0], a.why)
        print(f"added PMID {row['pmid']} to evidence/papers.csv for {a.rule[0]}; "
              "rebuild with: python evidence/build_papers_md.py")
        return
    if a.sync_ada:
        added = sync_ada()
        print(f"linked {len(added)} ADA sections in evidence/papers.csv; rebuild with: python evidence/build_papers_md.py")
        return
    if a.ada:
        print(json.dumps(ada_check(), indent=1))
        return
    res = check(a.rule, a.days, a.limit)
    p = write_report(res)
    ada = res.get("ada", {})
    print(f"{res['n_candidates']} new candidates across {len(res['rules'])} rules -> {p.relative_to(REPO)}")
    if ada and "error" not in ada:
        print("ADA:", ada["action"])
    for e in res["errors"]:
        print("error:", e)


if __name__ == "__main__":
    main()
