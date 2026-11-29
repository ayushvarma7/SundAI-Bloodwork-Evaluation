# ADR-007: Concept dedupe needs lexical rules, not only embeddings

Status: accepted · 2026-11-29 · Phases 3 and 9

With `bge-small-en-v1.5`, embedding similarity alone let the D2 synonym fixture (20 phrasings of 5 concepts)
create 6–7 concepts:
* "readiness" against "Oura readiness score" scores 0.77.
* "RHR" against "resting heart rate" scores 0.59 on names.
* Descriptions full of boilerplate ("from a wearable") also pulled unrelated concepts together at 0.81–0.90.

**Decision.** `dedupe.check` order:
1. Exact name or alias → **reject** with a pointer (G3).
2. Same ontology code → reject with a pointer.
3. **Lexical near-duplicate → review**:
   * Name-token subsumption, ignoring generic words (score, daily, level, brand "oura", …), e.g. "readiness" ⊂
     "Oura readiness score".
   * Acronyms of at least 3 letters against a name's initials ("RHR", "HRV RMSSD"). Two-letter acronyms are
     excluded because "tick contact" → "TC" collided with total cholesterol.
4. Embedding similarity of names or descriptions ≥ 0.80 → review.
5. Otherwise → auto-approve (`ADD`).

Every rule can only send a proposal to review, never auto-create one, so a false positive costs a reviewer click.
Result: D2 gives 5 concepts for 5 real ones (sprawl 1.00). G2 (`tick_exposure` auto-approves), G3 and G4 still
pass.
