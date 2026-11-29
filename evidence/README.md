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
| `new_candidates.md` | **Unreviewed** new papers per rule + ADA edition check, from the evidence watch (below) |

## Tasks

- [ ] **(by 1:00)** Papers for 3 rules (`DM_RANGE_A1C`, `PRE_A1C`, `DM_A1C_ABOVE_GOAL`).
- [ ] **(by 2:30)** All verified rules; write the PMIDs back into the CSV.
- [ ] Tag `study_type` (guideline / meta-analysis / RCT / cohort) and human vs animal, to fit the event theme of claims vs evidence.
- [ ] Freeze the cache before 4:30.

## Evidence watch (new papers, ADA updates, PubChem)

`backend/app/guideline/evidence_watch.py` searches PubMed for new human RCTs, meta-analyses, systematic reviews and guidelines per rule (queries in `rules/evidence_queries.csv`, editable), skips papers already in `papers.csv`, checks whether an ADA Standards of Care edition newer than the one `rules/rule_table.csv` cites is in PubMed, and pulls PubChem records for compounds a rule names (only metformin today). **It only reports.** A reviewer accepts a paper, which re-verifies it against PubMed (incl. the MeSH "Humans" tag) and appends it to `papers.csv`.

```bash
cd backend
uv run python -m app.guideline.evidence_watch --days 365            # all rules -> evidence/new_candidates.md
uv run python -m app.guideline.evidence_watch --rule DM_UACR --days 730
uv run python -m app.guideline.evidence_watch --ada                 # ADA edition check
uv run python -m app.guideline.evidence_watch --sync-ada            # link rules to the current ADA section records
uv run python -m app.guideline.evidence_watch --accept PMID --rule RULE_ID --why "one-line finding"
python ../evidence/build_papers_md.py                                # rebuild PAPERS.md after accepting
```

API (rule-engine service): `GET /evidence/{rule_id}`, `POST /evidence/check` `{"rule_ids": [...], "days": 365}`, `GET /guidelines/ada`. Set `NCBI_API_KEY` for a higher PubMed rate limit.
