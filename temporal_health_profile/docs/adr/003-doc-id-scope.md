# ADR-003: What the raw document hash covers

Status: accepted · 2026-11-29 · Phase 2

Section 5.1 says `doc_id = sha256 of normalized bytes; same bytes → same id`. Taken literally, two patients who
both answer "Yes." would share one document, and the second answer would be dropped as a duplicate. So would one
patient's identical answers on two dates.

**Decision.** `doc_id = sha256(patient_id ␟ doc_type ␟ authored_at ␟ normalized bytes)`. Normalization is NFC,
`\n` line endings and trailing whitespace stripped. Re-ingesting the same document is still a no-op (R1, N7),
and a document can never be attributed to the wrong patient.
