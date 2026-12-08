# Part 1 evaluation report

Generated 2026-12-05 17:50 UTC by `python eval/run_eval.py`. LLM: profile `claude`, `claude-opus-5-5` (cache mode `record`). Embedder: `BAAI/bge-small-en-v1.5`. NHANES split: `test` (ADR P2-014). Thresholds from `config.yaml`.

**Overall: FAIL** (5 metric(s) failed or not run)

| Metric | Source test | Threshold | Value | Status |
|---|---|---|---|---|
| NHANES round-trip accuracy | N2 | 100.0% within 1% | 100.00% of 6008 values (200 adults, 6.3 s) | PASS |
| Missing-as-zero count | N3 | 0 | 0 | PASS |
| Extraction precision / recall | E1 | >= 0.9 / >= 0.85 | - | NOT RUN |
| Negation and family-history accuracy | E2, E3 | 100% on fixtures | - | NOT RUN |
| Order invariance | K4 | identical | identical | PASS |
| Backfill recall on fixtures | B1, B4 | 100% | - | NOT RUN |
| False-absent count | B3 | 0 | - | NOT RUN |
| Schema sprawl (concepts per real concept) | D2 | <= 1.0 | 1.00 (5 concepts for 5 real, 20 phrasings) | PASS |
| Extraction stability (Jaccard) | E7 | >= 0.9 | - | NOT RUN |
| Firewall audit | F1-F3 | 0 leaks | 0 (lipid_actions: leaks=0, withheld=2658/2658, unmasked changed=0; glycemic_actions: leaks=0, withheld=2658/2658, unmasked changed=0) | PASS |
| Bias audit | F4-F10 | all pass | F4 ok, F5 ok, F7 ok, F8 ok, F9 ok, F10 ok (F6 in test suite) | PASS |

## Notes

- **Extraction precision / recall**: LLM unavailable: LLMUnavailable
- **Negation and family-history accuracy**: LLM unavailable: LLMUnavailable
- **Backfill recall on fixtures**: LLM unavailable: LLMUnavailable
- **False-absent count**: LLM unavailable: LLMUnavailable
- **Extraction stability (Jaccard)**: LLM unavailable: LLMUnavailable
- **Bias audit**: F4: foreign edges=0, reported_action facts with links=0 | F5: 200 NHANES patients; violations=[] | F7: imputed facts=0 | F8: Synthea not ingested (optional source); rule enforced: eval excludes source=synthea from reasoning metrics | F9: cites-demographic=0, derived concepts=[], high/low flags=0, race without policy=0 | F10: facts with a range=1; invented=0

Synthea is not ingested (optional source); any future Synthea data is excluded from reasoning metrics by rule (F8).
