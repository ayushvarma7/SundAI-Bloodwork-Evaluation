# ADR-005: Bitemporal fact versions and reconciliation details

Status: accepted · 2026-11-29 · Phases 1, 6 and 7

## Fact versions

"Close the old fact's `valid_to`" (Phase 7) and "nothing is overwritten" (P2) conflict if a fact is edited in
place: `as_known_at` a moment before the close would then show the closed interval. **Decision:** a logical
fact (`fact_id`, deterministic per 5.6) has **versions**. Closing a state supersedes the believed version
(`superseded_at = now`) and records version n+1 with the new `valid_to` (`recorded_at = now`). The only
mutation on a stored version is setting `superseded_at`. `Fact` gains `version: int` and
`attributes: dict` (sections 5.5 and 6 already rely on attributes).

## Reconciliation

* State chains (patient, concept, subject, relation, item; the item is `value.name`, e.g. the drug) are
  **recomputed from scratch** on every change. Each fact's `valid_to` = the `valid_from` of the first later fact
  with a different value, or an explicit end given by the source. This is order-invariant by construction (K4).
* **Compatible restatements** do not close an interval: "tolerating metformin" (no dose) after "metformin
  500 mg daily" is the same state. Values are compared after carrying the most specific compatible value forward.
* **Corrections** ("entered in error") are stored in a `retractions` table. A matching state fact (same concept,
  item, subject, valid before the correction's date) is superseded whenever it is present. If it arrives later
  (reverse-order ingestion), it is recorded and superseded at once. Nothing is inserted.
* Measurements, events and reported facts are append-only. Inferred kinds are appended and never reconciled.
* System time for ingestion is the document's `received_at` (when the system learned it). Backfill uses the job
  time.

## Point facts and windows

For point kinds (measurement, event, reported, demographic), `(valid_from, valid_to)` is the window in which the
point happened. Exact or day precision is a true point (`valid_to = None`). Coarse precision keeps the window
(e.g. the NHANES cycle). On the graph, Graphiti's `invalid_at` ("stopped being true") is set **only for state
intervals**; a point's window end is stored as `window_end`. So "neither LDL has `invalid_at`" (K3) holds.

## Views

* `as_of(t, known_at)`: states whose interval contains t; points that happened by t. Coarse precision whose
  window overlaps t → `time_uncertain`.
* `current` = `as_of(now, now)`.
* `timeline`: one row per logical fact at its latest belief; closed intervals and retracted facts are marked.
* `diff`: versions recorded (added = v1, closed = v>1) or superseded in a system-time range.
* `get_gaps` returns only unknown concepts by default (A6: "no longer lists"), or all with `include_known=True`.

## NHANES prescriptions

NHANES is cross-sectional (bias B3), so a prescription is known only to hold at the interview. It is a state
with an explicit window `[cycle start, cycle end)`, precision `cycle`, flagged `observed_window`. It does not
show as "current" in 2026, and no trajectory is invented.
