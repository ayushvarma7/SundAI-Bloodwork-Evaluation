# evidence/: Guideline + literature linking

**Owner:** Bioinfo 2 (with CS 1 for the pipeline and caching)

## Goal

For every rule in `rules/rule_table.csv`, attach:
1. The **guideline** (from the rule table: section, ADA evidence grade).
2. **2–5 supporting papers** (PMIDs) with a one-line "why this paper." For example:
   - `PRE_A1C` → the Diabetes Prevention Program trial (lifestyle / metformin)
   - `DM_A1C_ABOVE_GOAL` → UKPDS, ADVANCE/ACCORD (A1c targets)
   - `DM_UACR` → albuminuria and CKD progression cohorts; SGLT2i renal outcome trials
   - `NORMAL_RESCREEN` / screening → the USPSTF 2021 evidence review

## Sources

- PubMed E-utilities: https://www.ncbi.nlm.nih.gov/books/NBK25501/
- Europe PMC REST: https://europepmc.org/RestfulWebService
- Check whether the organizer starter repo already wraps these APIs.

## Files

| File | Purpose |
|---|---|
| `queries.yaml` | Search query per `rule_id` |
| `fetch_evidence.py` | Runs the queries, dedupes, writes the cache |
| `cache/evidence.json` | `{rule_id: [{pmid, title, journal, year, study_type, n, why}]}`; no live API calls during the demo |
| `PAPERS.md` | Verified papers per rule (PubMed-checked PMIDs, study type, humans flag, key finding, links) |
| `papers.csv` | Same, one row per paper |
| `rule_pmids.json` | `{rule_id: [pmid, ...]}` for the evidence linker |
| `data_sources.md` | NHANES tables + codebooks, guideline links, quality measures |
| `build_papers_md.py` | Rebuilds `PAPERS.md` and `rule_pmids.json` from `papers.csv` |

## Tasks

- [ ] **(by 1:00)** Papers for 3 rules (`DM_RANGE_A1C`, `PRE_A1C`, `DM_A1C_ABOVE_GOAL`).
- [ ] **(by 2:30)** All verified rules; write the PMIDs back into the CSV.
- [ ] Tag `study_type` (guideline / meta-analysis / RCT / cohort) and human vs animal, to fit the event theme of claims vs evidence.
- [ ] Freeze the cache before 4:30.
