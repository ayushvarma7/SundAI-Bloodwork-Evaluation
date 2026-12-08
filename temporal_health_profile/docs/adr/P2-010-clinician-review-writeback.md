# ADR P2-010: Clinician review write-back is a deterministic Part 1 mapper

Status: accepted · 2026-11-29 · Part 2 changes R1, FB1–FB5

**Found.** The design doc asks for review decisions to become Part 1 facts "by a deterministic mapper in Part 1's
structured ingestion path", but leaves open how a measurement correction works: Part 1 reconciliation only
retracts *state* facts (by concept and item), and measurements are append-only.

**Decided.**
* `clinician_review` documents are JSON (written by `act.feedback.writeback.review_document`) and are routed by
  `accum.pipeline.ingest_document` to `accum.ingest.structured.clinician_review` (`clinician_review_mapper@1`). No
  LLM. Idempotent through the `processed` table, like NHANES.
* Each item and hypothesis decision becomes one `c.clinician_assessment` fact (kind `clinician_assessment`,
  label role `clinician_action`). Human facts are evidence-eligible (not in `INFERRED_KINDS`).
* Confirm → `c.condition` present. Rule-out → `c.condition` absent with attributes
  `{ruled_out_by_clinician, reopen_after, hid, codes}`. Future case cards read that attribute.
* Corrections use a new `Reconciler.retract_fact(patient, fact_id, ...)`, a system-time close for one fact
  id of any kind. `entered_in_error` retracts only. `wrong_value` retracts and writes a corrected fact with the
  same concept, kind, valid time and reference range. The value is normalised to the canonical unit, the original
  value is kept, and the corrected fact carries attribute `corrects`. Every event carries `source` and
  `doc_type: clinician_review` (R4). A trigger can then tell a data correction (`superseded_fact` of a
  measurement, plus the corrected `new_fact`) from a decision-only review (`clinician_assessment` facts and
  `c.condition` rule-outs or confirms).
* FB1 plan facts cite the Part 1 fact ids behind an entry: panel citations are resolved through
  `snapshot.fact_alias`, and rule items cite their input `fact_ids`. Card-only entries have no evidence to
  cite, so they are skipped and reported (`write_back_detailed`). `write_inferred` refuses uncited writes.
* FB5 added findings go to a `clinician_note` raw document through normal extraction. Without an API key the
  document is stored and extraction is reported as pending.
