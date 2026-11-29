"""Rebuild evidence/PAPERS.md and evidence/rule_pmids.json from evidence/papers.csv.

Usage: python evidence/build_papers_md.py
Every PMID in papers.csv was checked against PubMed (NCBI E-utilities): title, journal, year, DOI from the record;
human_subjects from the MeSH tag "Humans".
"""
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
GROUPS = [
    ("ADA_STANDARDS", "ADA Standards of Care 2026 (guideline sections)"),
    ("GLY_SAFETY", "Safety: very high glucose / A1c (GLY_SAFETY)"),
    ("DM_RANGE_A1C", "Confirming diabetes-range results (DM_RANGE_*, DM_DISCORDANT)"),
    ("PRE_A1C", "Prediabetes: lifestyle program (PRE_A1C, PRE_FPG)"),
    ("PRE_METFORMIN", "Prediabetes: metformin for prevention"),
    ("NORMAL_RESCREEN", "Screening eligibility, rescreening, ordering a first test (NORMAL_RESCREEN, SCREEN_ORDER)"),
    ("DM_A1C_ABOVE_GOAL", "A1c goals in known diabetes (DM_A1C_ABOVE_GOAL, DM_A1C_AT_GOAL)"),
    ("DM_A1C_INDIVIDUALIZE", "Older adults: individualized A1c goals"),
    ("A1C_RELIABILITY", "When A1c may mislead (A1C_RELIABILITY)"),
    ("DM_UACR", "Kidney: UACR, eGFR, annual testing (DM_UACR, DM_EGFR, DM_EGFR_SEVERE, DM_KIDNEY_ANNUAL)"),
    ("DM_STATIN_START", "Lipids: statins (DM_STATIN_START, DM_STATIN_ASCVD, DM_STATIN_INTENSIFY, DM_LIPID_ANNUAL)"),
    ("DM_BP", "Blood pressure (DM_BP)"),
    ("TG_SEVERE", "Severe triglycerides (TG_SEVERE)"),
    ("LDL_SEVERE", "Very high LDL (LDL_SEVERE)"),
    ("DM_OVERTREATMENT", "Overtreatment in older adults (DM_OVERTREATMENT)"),
    ("LIVER_FIB4_INDET", "Liver fibrosis screening with FIB-4 (LIVER_FIB4_INDET, LIVER_FIB4_HIGH)"),
    ("METSYN", "Metabolic syndrome (METSYN)"),
    ("GRADER", "Why a deterministic engine + grader (design rationale)"),
]


def main() -> None:
    rows = list(csv.DictReader(open(HERE / "papers.csv", newline="")))
    rule_pmids: dict[str, list[str]] = {}
    for r in rows:
        for rid in r["rule_ids"].split(";"):
            if r["pmid"]:
                rule_pmids.setdefault(rid, []).append(r["pmid"])
    (HERE / "rule_pmids.json").write_text(json.dumps(rule_pmids, indent=1) + "\n")

    n_h = sum(1 for r in rows if r["human_subjects"].startswith("yes"))
    out = ["# Papers behind each rule", "",
           f"{len(rows)} references; every PMID checked against PubMed (NCBI E-utilities): title, journal, year and DOI come from the "
           f"PubMed record, and `human_subjects` from the MeSH tag **Humans** ({n_h} human-subject studies). Machine-readable: "
           "[`papers.csv`](papers.csv) and [`rule_pmids.json`](rule_pmids.json) (rule_id → PMIDs). Data sources: "
           "[`data_sources.md`](data_sources.md). Rebuild this file with `python evidence/build_papers_md.py`.", "",
           "Papers support the *rationale* for a rule; thresholds come from the guideline cited in `rules/rule_table.csv` "
           "(ADA Standards of Care 2026, USPSTF 2021, KDIGO 2022, AASLD 2023).", ""]
    seen = set()
    for key, title in GROUPS:
        if key == "ADA_STANDARDS":
            sel = [r for r in rows if "Standards of Care in Diabetes" in r["title"] and (r["pmid"] + r["title"]) not in seen]
        else:
            sel = [r for r in rows if key in r["rule_ids"].split(";") and (r["pmid"] + r["title"]) not in seen]
        if not sel:
            continue
        out += [f"## {title}", "", "| Paper | Type | Humans | Key finding | Links |", "|---|---|---|---|---|"]
        for r in sel:
            seen.add(r["pmid"] + r["title"])
            cite = f"{r['first_author']} ({r['year']}). *{r['title'].rstrip('.')}*. {r['journal']}"
            links = " · ".join(x for x in [f"[PMID {r['pmid']}]({r['pubmed_url']})" if r["pmid"] else "",
                                           f"[DOI]({r['doi_url']})" if r["doi_url"] else ""] if x)
            out.append(f"| {cite} | {r['study_type']} | {r['human_subjects']} | {r['key_finding']} | {links} |")
        out.append("")
    out += ["## Not in PubMed (preprints): design rationale", "", "| Source | Finding | Link |", "|---|---|---|",
            "| Atil et al. 2024, *Non-Determinism of \"Deterministic\" LLM Settings* | 5 LLMs, 8 tasks, temperature 0 + fixed seed: outputs still varied across runs | [arXiv:2408.04667](https://arxiv.org/abs/2408.04667) |",
            "| Ouyang et al. 2023, *LLM is Like a Box of Chocolates* | Temperature 0 reduces but does not remove non-determinism | [arXiv:2308.02828](https://arxiv.org/abs/2308.02828) |",
            "| Zheng et al. 2023, *Judging LLM-as-a-Judge* (NeurIPS) | LLM judges show position, verbosity and self-preference bias; GPT-4 still agreed with humans >80% | [arXiv:2306.05685](https://arxiv.org/abs/2306.05685) |",
            "", "These are studies of AI systems, not human subjects.", ""]
    (HERE / "PAPERS.md").write_text("\n".join(out))
    print(f"PAPERS.md: {len(rows)} papers; rule_pmids.json: {len(rule_pmids)} rules")


if __name__ == "__main__":
    main()
