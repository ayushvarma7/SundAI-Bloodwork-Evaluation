# evidence/: Guideline + literature linking

**Owner:** Bioinfo 2 (with CS 1 for the pipeline and caching)

## Goal

For every rule in `rules/rule_table.csv`, attach:
1. The **guideline** itself (DOI, section, COR/LOE), which comes from the rule table.
2. **2–5 supporting papers** (PMIDs) that back the threshold or the action, with a one-line "why this paper" note.

## Sources

- PubMed E-utilities (`esearch`, `esummary`, `efetch`): https://www.ncbi.nlm.nih.gov/books/NBK25501/
- Europe PMC REST API: https://europepmc.org/RestfulWebService
- Check whether the organizer starter repo already wraps these APIs.

## Files

| File | Purpose |
|---|---|
| `queries.yaml` | Search query per `rule_id` (hand-tuned, versioned) |
| `fetch_evidence.py` | Runs the queries, dedupes, writes the cache |
| `cache/evidence.json` | `{rule_id: [{pmid, title, journal, year, study_type, n, why}]}`; the backend serves this file, with no live API calls during the demo |

## Tasks

- [ ] **(by 1:00)** Get a search strategy working for 2 rules (e.g., `LDL_190`, `HBA1C_DIAB`). Prefer guideline documents, meta-analyses, and RCTs.
- [ ] **(by 2:30)** Cover all verified rules, hand-check the top papers, and write the PMIDs back into `rule_table.csv`.
- [ ] Tag each paper with its `study_type` (guideline / meta-analysis / RCT / cohort / other) and human vs animal. This fits the event theme of claims vs evidence.
- [ ] Freeze `cache/evidence.json` before 4:30.

## Definition of done

Every verified rule has ≥1 guideline citation and ≥2 PMIDs that a human has checked, and the backend serves them from the cache.
