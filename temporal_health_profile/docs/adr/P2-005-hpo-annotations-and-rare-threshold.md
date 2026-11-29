# ADR P2-005: HPO annotation subset, its licence, and the rare-matcher threshold

Status: licence open, needs a human before shipping · threshold accepted · 2026-11-29 · designdoc2 P2-5,
section 13 risks

## 1. The annotation subset

**Found / built.** `scripts/build_hpo_subset.py` downloads `phenotype.hpoa` and `hp.obo` from
`https://github.com/obophenotype/human-phenotype-ontology/releases/latest/download/` into `data/hpo_raw/`
(gitignored), and writes `config/hpo_annotations_subset.tsv`. It keeps rows with aspect `P` that are not negated
(`NOT`) and whose disease name matches one of 21 curated family patterns (Ehlers-Danlos, Marfan, Loeys-Dietz,
hemochromatosis, Fabry, familial hypercholesterolemia, Lynch, and so on). Columns: `database_id, disease_name,
hpo_id, hpo_label`. The committed file is built from `phenotype.hpoa` version 2026-09-02 (HPO release
2026-09-01): 5,711 annotations for 175 OMIM/ORPHA diseases.

## 2. Licence

**What the files record.**
* The subset header says: "Source: https://hpo.jax.org (Human Phenotype Ontology). Licence:
  https://hpo.jax.org/license (see ADR P2-005; requires human confirmation before shipping)."
* `hp.obo` carries `remark: Please see license of HPO at http://www.human-phenotype-ontology.org`.
* The HPO GitHub repository's `LICENSE.md` only says "Please read the license explanation at the HPO website
  (https://hpo.jax.org/app/license)". GitHub's API reports the licence as "Other" (`NOASSERTION`).

**What could not be verified.** On 2026-11-29, both `https://hpo.jax.org/license` (the URL the script writes)
and `https://hpo.jax.org/app/license` returned HTTP 404 to an automated fetch. The site may render the page
in the browser only. So the licence text was **not read** in this session. Our working understanding, to be
confirmed by a human, is that HPO allows use with attribution (citing the HPO project and release), and does
not allow distributing modified ontology content under the HPO name.

**Decided (for the hackathon).**
* Only a curated subset is committed, with the source, version and licence pointer in its header. Rows are
  copied unchanged (filtered, not edited). Labels come from `hp.obo` unchanged.
* The rare matcher's output is labelled as a matcher, not a diagnosis (`rare_matcher.py` docstring).

**Open.** Before shipping: a human reads the current HPO licence page, confirms that redistributing a filtered
subset of `phenotype.hpoa` in this repository is allowed, records the required citation in the README and the
subset header, and fixes the licence URL in `scripts/build_hpo_subset.py` if it has moved.

## 3. Threshold

**Found.** designdoc2 5.7 sets `unexplained_cluster: {min_findings: 3, min_rare_score: 0.35, persist_days: 90}`.
The matcher (v0) scores each disease by Jaccard overlap: shared HPO codes / union of the patient's codes and the
disease's codes. Real annotation lists are long (OMIM:225320, the cardiac valvular form of Ehlers-Danlos, has
14 phenotype rows in the subset), so a patient with a handful of findings cannot reach 0.35. Measured with test
B4 (`tests/part2/test_p2_05_triage.py`, which prints the score): **SYN-003's top score is 0.1875**. 0.1875 is
3/16: recomputing from the subset with SYN-003's five coded findings (HP:0031610, HP:0000977, HP:0000974,
HP:0000978, HP:0012532) gives OMIM:225320 at 0.1875 (3 shared of 16), then OMIM:225310 at 0.182, ORPHA:75497 at
0.154 and OMIM:130010 at 0.150.

**Decided.** `config/triage.yaml` uses `min_rare_score: 0.15`, with a comment pointing here. With it, SYN-003
gets `unexplained_cluster`, depth `full`, and `zebra_hunter` in seat 3 (B4 passes).

**Consequences.**
* Jaccard v0 is crude. It penalizes diseases with long annotation lists, ignores annotation frequency and the
  ontology's hierarchy (a parent term never matches a child), and treats every finding the same.
* The margin is thin. SYN-003 clears 0.15 by 0.0375, and the "soft skin" finding (HP:0000977) is marked
  `optional` in SYN-003's golden labels: if extraction misses it, OMIM:225320 drops to 2/16 = 0.125 and the top
  candidate becomes OMIM:225310 at 0.20 (the smaller patient set raises its Jaccard). The flag still fires, but
  through a different disease, which shows how unstable the ranking is. 0.15 was picked to pass one positive scenario, not tuned on negatives.
* The threshold is tied to this subset. If the subset, the family list, the HPO release or the scoring changes,
  re-measure SYN-003 (and a negative case) before keeping 0.15.
* A better matcher (information-content or hierarchy-aware similarity) would need a new threshold, not this one.
