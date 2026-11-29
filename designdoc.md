# Temporal Health Profile, Part 1: Data Accumulation

Design document for implementation with Claude Code
Version 0.1, 2026-11-29. Scope: hackathon MVP.

---

## 0. How to use this document

This document is written for Claude Code to implement, and for a human to review.

1. Implement the phases in order (section 6). Each phase has a goal, a build list, acceptance tests and an exit gate. Do not start a phase until the previous phase's tests pass.
2. When reality differs from this document (a library API, a CSV column, a data quirk), do not improvise silently. Write a short decision record in `docs/adr/NNN-title.md` (what you found, what you decided, why), then continue.
3. Never weaken a test to make it pass. If a test looks wrong, flag it in an ADR and ask.
4. Use public or synthetic data only. No real patient data, ever.
5. Part 2 (the call-to-action reasoning loop) is not built here, but section 8 defines the interfaces Part 1 must expose so Part 2 can plug in without rework. Treat section 8 as a requirement.

---

## 1. Context: the two moving parts

The system has two parts.

**Part 1, data accumulation (this document).** It turns raw health documents (lab panels, clinic notes, patient answers) into a time-versioned patient profile. It never forgets old states. It keeps two clocks for every fact: when it was true for the patient, and when the system learned it.

**Part 2, call to action (next document).** It is the main engine. An LLM plus a rule engine plus outside context (population genetics, environment, recent cases) produces a clinician-facing action plan: a ranked differential, suggested tests, urgent flags.

Part 2 must be able to update Part 1 through four channels. Part 1 builds the receiving end of all four now:

1. **Schema proposals.** Part 2 asks for fields it needs (for example `tick_exposure`); the extractor also proposes fields for things it sees that don't fit.
2. **Backfill.** When a new field goes live, old raw documents are re-read for it. A hit becomes a fact dated at the old document's time but recorded today.
3. **Data-gathering actions.** Questions to the patient and test orders come back as new raw documents.
4. **Write-back.** Hypotheses and plans are stored in the timeline, labelled as inferred, and never counted as evidence.

```mermaid
flowchart LR
  subgraph P1[Part 1: data accumulation]
    RAW[Raw documents<br/>immutable] --> EXT[Extractors<br/>structured + LLM]
    EXT --> FS[Fact store<br/>bitemporal graph]
    REG[Schema registry<br/>versioned]
  end
  subgraph P2[Part 2: call to action]
    R[Reasoner<br/>LLM + rules + context] --> AP[Action plan]
  end
  FS -->|patient slice| R
  R -.->|1 schema proposals| REG
  REG -.->|live schema + 2 backfill| EXT
  AP -.->|3 answers, test results| RAW
  AP -.->|4 hypotheses, plans| FS
```

---

## 2. Principles (non-negotiable)

| # | Principle | What it means in code |
|---|---|---|
| P1 | Raw documents are immutable and kept forever | Content-addressed store; no update or delete API. Any schema change can be replayed over history. |
| P2 | Every fact is bitemporal | Each fact has valid time (true for the patient) and system time (believed by the system). Nothing is overwritten; intervals are closed. |
| P3 | Deterministic where possible, LLM where necessary | Structured data (CSV, FHIR) never goes through an LLM. LLMs are used only for free text. |
| P4 | Every fact has provenance | Source document, character span if text, extractor name and version, schema version, confidence. |
| P5 | Fields are three-valued | `present`, `absent` (explicitly denied or measured negative), `unknown` (never documented). Missing data is never stored as absent or zero. |
| P6 | Inferred is not observed | Facts of kind `hypothesis`, `plan`, `question` or `imputed` are excluded from evidence views by default and can never be cited as evidence. |
| P7 | The schema is dynamic but governed | The LLM may propose schema. Every change is versioned, deduplicated and never edited in place. |
| P8 | Store what was measured or said, not what it means | Part 1 computes no clinical derivatives (risk scores, eGFR, "high/low" flags). Those belong to Part 2's rule engine. |
| P9 | Labels describe past practice, not good practice | Recorded advice and prescriptions are stored as what happened. They are never treated as ground truth for what should happen (section 7). |

---

## 3. Glossary

- **Valid time.** When a fact was true in the patient's life. Example: on metformin 500 mg from March 2024 to June 2025.
- **System time.** When the system believed a fact, from when it was recorded until it was superseded or retracted.
- **Bitemporal.** Tracking both valid time and system time. Lets you answer "what was true on date X" and "what did we believe on date X".
- **Time precision.** How precisely a time is known: exact, day, month, half-year, year, survey cycle, approximate. A fact from "a few years ago" must not pretend to have a day.
- **Raw document.** Any original input: a CSV row, a FHIR bundle, a clinic note, a patient's answer. Stored once, never changed.
- **Episode.** Graphiti's name for one ingested piece of input text. In this design, one raw document becomes one episode when it goes through the LLM path.
- **Fact.** One statement about a patient with a value, a status, two time ranges and provenance.
- **Concept.** A registry entry for a kind of thing facts can be about: "LDL cholesterol", "metformin", "tick exposure".
- **Schema registry.** The versioned catalogue of concepts and their fields. It is dynamic: it grows as the system learns.
- **Backfill.** Re-reading old raw documents to extract a newly added field.
- **Assertion status.** Clinical-text term for whether a finding is present, absent, possible, or about someone else (family history).
- **Label firewall.** A mechanism that withholds outcome-like fields (advice received, prescriptions) from the patient graph during evaluation runs, so a model can't read the answer it is being tested on.
- **LOINC / RxNorm / SNOMED CT / ICD-10 / HPO.** Standard medical vocabularies: lab tests / drugs / clinical findings / diagnosis billing codes / rare-disease phenotype features.
- **UCUM.** Standard machine-readable unit codes, such as `mg/dL` or `mmol/L`.
- **Idempotent.** Running the same ingestion twice gives the same result as running it once.
- **Golden test.** A test against a small, hand-checked expected output.
- **Round-trip test.** Ingest data, reconstruct it from the store, compare it to the original.

---

## 4. Architecture

### 4.1 Stack

| Piece | Choice | Notes |
|---|---|---|
| Language | Python 3.11+ | |
| Temporal graph | `graphiti-core` on FalkorDB | Install with the FalkorDB and Anthropic extras. Run FalkorDB with a Docker volume (no `--rm`), or data vanishes on restart. |
| Embeddings | Configurable | Graphiti needs an embedder. Its default is OpenAI; check current docs for alternatives. Pick one in Phase 0 and record it in an ADR. |
| LLM | Anthropic model, name in config | Never hard-code model names. |
| Side stores | SQLite (with FTS5 full-text search) | Raw document store, schema registry, event outbox, eval store. |
| Models and validation | Pydantic v2, `jsonschema` | |
| Tests | `pytest` with markers `unit`, `graph`, `llm`, `spike`, `slow` | |
| LLM test cache | Record/replay cache keyed by prompt hash | Makes LLM tests deterministic and cheap. |
| Demo UI | Streamlit | |

### 4.2 Stores and why each exists

| Store | Holds | Why it is separate |
|---|---|---|
| Raw store (SQLite + files) | Original documents, content hash, metadata, full-text index | Immutable source of truth; makes backfill and re-extraction possible. |
| Schema registry (SQLite) | Concepts, fields, versions, operation log, ontology mappings | Dynamic schema needs governance and history. |
| Fact store (Graphiti on FalkorDB) | Patient and concept entities, bitemporal fact edges | Temporal queries, LLM extraction, semantic retrieval. |
| Outbox (SQLite) | One event per committed change | Triggers for Part 2. |
| Eval store (SQLite, tests only) | Fields withheld by the label firewall, survey weights, dataset metadata | Prevents label leakage into the patient graph. |

### 4.3 Data flow

```mermaid
flowchart TD
  IN[Input: CSV / FHIR / note / patient answer] --> RS[Raw store<br/>hash, metadata, FTS index]
  RS --> ROUTE{Structured?}
  ROUTE -->|yes| SX[Structured extractor<br/>mapping file, no LLM]
  ROUTE -->|no| LX[LLM extractor<br/>Graphiti episode + live schema]
  SX --> NORM[Normalize<br/>units, time precision, concept grounding]
  LX --> NORM
  NORM --> FW{Label firewall<br/>eval runs only}
  FW -->|allowed| REC[Reconciler<br/>rules by fact kind]
  FW -->|withheld| EVAL[Eval store]
  REC --> FS[Fact store]
  FS --> OUT[Outbox event]
  LX -->|unmapped things| PROP[Schema proposal]
  PROP --> REG[Schema registry]
  REG -->|activated field| BF[Backfill job] --> RS
```

### 4.4 Repository layout

```
health-loop/
  pyproject.toml
  docker-compose.yml            # FalkorDB with a named volume
  config.yaml                   # model names, thresholds, policies
  .env.example                  # API keys, never committed
  src/accum/
    models.py                   # Fact, RawDocument, Concept, enums
    ids.py                      # deterministic IDs
    llm_cache.py                # record/replay cache for LLM calls
    rawstore.py
    registry/
      store.py  ops.py  dedupe.py  policy.py  pydantic_gen.py
      seed/concepts.yaml
    units.py
    timeparse.py
    ingest/
      structured/nhanes.py
      structured/mappings/nhanes_2017_2020.yaml
      unstructured/notes.py
    grounding.py                # map extracted names to registry concepts
    reconcile.py
    factstore/
      base.py                   # FactStore interface
      graphiti_store.py
    views.py                    # current, as_of, as_known_at, timeline, diff, gaps
    backfill.py
    firewall.py
    part2_api.py                # contract for Part 2 (section 8)
    events.py                   # outbox
  app/streamlit_app.py
  tests/
    fixtures/synthetic_patients/SYN-00X/{notes/*.txt, expected_facts.yaml}
    fixtures/firewall_masks.yaml
    test_p00_spike.py ... test_p13_eval.py
  eval/run_eval.py              # writes eval/report.md
  docs/adr/
```

---

## 5. Data model

### 5.1 RawDocument

```python
class RawDocument(BaseModel):
    doc_id: str                 # sha256 of normalized bytes; same bytes -> same id
    patient_id: str             # e.g. "SYN-001", "NH1720-<SEQN>"
    doc_type: Literal["lab_panel_row", "fhir_bundle", "clinic_note",
                      "lab_report", "patient_answer", "device_export"]
    authored_at: datetime | None    # when the source was written (note date, draw date)
    authored_precision: TimePrecision
    received_at: datetime           # when we ingested it (system time)
    source: str                     # dataset or channel, e.g. "nhanes_2017_2020", "synthetic"
    synthetic: bool                 # required, no default
    licence: str                    # required, e.g. "public-domain-us-gov", "synthetic"
    reply_to: str | None            # question fact_id, for patient answers (channel 3)
    content_path: str
```

### 5.2 Fact

The canonical fact model. The fact store maps it onto Graphiti edges (section 5.5).

```python
class Fact(BaseModel):
    fact_id: str                    # deterministic, see 5.6
    patient_id: str
    concept_id: str                 # registry concept
    schema_version: int             # registry version the fact was written under
    kind: FactKind
    subject: Literal["patient", "family_member"] = "patient"
    relation: str | None            # e.g. "mother" when subject is family_member
    assertion: Literal["present", "absent", "possible", "unknown"]
    value: float | str | dict | None
    unit: str | None                # canonical UCUM unit
    original_value: str | None      # exactly as in the source
    original_unit: str | None
    reference_range: str | None     # as given by the source, if any; never invented
    valid_from: datetime | None
    valid_to: datetime | None       # None = ongoing or point event
    valid_precision: TimePrecision
    recorded_at: datetime           # system time start
    superseded_at: datetime | None  # system time end (retraction or correction)
    provenance: Provenance
    label_role: LabelRole           # see 5.3; drives the firewall
    flags: list[str] = []           # e.g. "unit_unnormalized", "provisional_concept"
```

```python
class Provenance(BaseModel):
    doc_id: str
    span: tuple[int, int] | None    # character offsets for text sources
    extractor: str                  # "nhanes_mapper@1", "notes_llm@1", "backfill@1", "reasoner"
    run_id: str
    confidence: float | None
    cites: list[str] = []           # fact_ids, only for inferred kinds
```

### 5.3 Enums

```python
class FactKind(str, Enum):
    STATE = "state"                 # medications, diagnoses, allergies, residence: superseded on change
    MEASUREMENT = "measurement"     # labs, vitals, device readings: append-only points
    EVENT = "event"                 # procedures, exposures, travel: immutable points
    REPORTED = "reported"           # patient-reported history, e.g. "was told to exercise"
    DEMOGRAPHIC = "demographic"     # age, sex, self-reported race/ethnicity
    GENOTYPE = "genotype"           # reserved for Part 2 genetics context
    HYPOTHESIS = "hypothesis"       # Part 2 write-back, never evidence
    PLAN = "plan"                   # Part 2 write-back, never evidence
    QUESTION = "question"           # Part 2 data-gathering action, never evidence
    IMPUTED = "imputed"             # model-filled values; blocked from ingestion by default

class TimePrecision(str, Enum):
    EXACT = "exact"; DAY = "day"; MONTH = "month"; HALF_YEAR = "half_year"
    YEAR = "year"; CYCLE = "cycle"; APPROXIMATE = "approximate"

class LabelRole(str, Enum):
    INPUT = "input"                     # measurements and history: always allowed
    REPORTED_ACTION = "reported_action" # "a doctor told me to..."
    PRESCRIPTION = "prescription"
    CLINICIAN_ACTION = "clinician_action"
    DIAGNOSIS_ANSWER = "diagnosis_answer"
    SURVEY_META = "survey_meta"         # weights, design variables: never enter the graph
```

### 5.4 Concept (registry entry)

```yaml
concept_id: c.tick_exposure
version: 1
status: active            # proposed | provisional | active | deprecated
name: tick_exposure
aliases: [tick bite, tick contact]
kind: event
value_type: {status: [present, absent, unknown], date: optional, location: optional}
canonical_unit: null
description: >          # this text is what the extractor LLM reads; write it carefully
  Documented or patient-reported tick bite, or time spent in tick habitat.
ontology: {snomed: null, loinc: null, rxnorm: null, icd10: null, hpo: null}
created_by: "part2:plan#212"   # or "extractor:notes_llm@1" or "seed"
reason: "Distinguish Lyme arthritis from reactive arthritis"
same_as: []
supersedes: null
created_at: 2026-11-29T10:00:00Z
```

Concepts carry an `hpo` mapping slot from day one. Part 2's rare-disease matcher needs findings mapped to HPO terms.

### 5.5 Mapping onto Graphiti

Graphiti entity edges carry `valid_at`, `invalid_at`, `created_at` and `expired_at`. Map them as follows, and confirm the exact names in Phase 0:

| Fact field | Graphiti edge field |
|---|---|
| `valid_from` | `valid_at` |
| `valid_to` | `invalid_at` |
| `recorded_at` | `created_at` |
| `superseded_at` | `expired_at` |
| everything else | edge attributes (custom edge type) or a side table keyed by edge UUID |

Phase 0 decides whether custom edge attributes can hold the rest reliably. If they can't, the side table in SQLite holds them. The `FactStore` interface hides that choice from the rest of the code.

### 5.6 Deterministic IDs

`fact_id = sha256(patient_id | concept_id | subject | value_canonical | valid_from | doc_id | span)`

The same input always produces the same ID. This gives idempotent ingestion for free, and gives Part 2 stable IDs to cite.

---

## 6. Phases

Sizes are relative: S is a couple of hours, M is half a day, L is most of a day. Every phase ends with `pytest -m "<phase markers>"` green and a short note in `docs/progress.md`.

```mermaid
flowchart LR
  P0[P0 spike] --> P1[P1 contracts] --> P2[P2 raw store] --> P3[P3 registry]
  P3 --> P4[P4 units + time] --> P5[P5 NHANES ingest] --> P6[P6 views]
  P6 --> P7[P7 reconcile] --> P8[P8 notes ingest] --> P9[P9 dynamic schema]
  P9 --> P10[P10 backfill] --> P11[P11 Part 2 API] --> P12[P12 demo UI] --> P13[P13 eval report]
```

---

### Phase 0: Spike Graphiti on FalkorDB (S)

**Goal.** Learn exactly how the installed Graphiti version behaves before building on it. Library details in this document were checked against Graphiti's docs in November 2026 and may have drifted.

**Build.**
- `docker-compose.yml` with FalkorDB and a named volume.
- `tests/test_p00_spike.py`, marked `spike`. These tests document behaviour; they don't encode business rules.

**Acceptance tests.**

| ID | Test | Pass condition |
|---|---|---|
| S1 | Add two episodes for group `spike-1`: 2024-03-01 "Started metformin 500 mg daily." and 2025-06-10 "Metformin increased to 1000 mg daily." | Read all edges via direct Cypher. Record which edges have `invalid_at` or `expired_at` set and to what. |
| S2 | Define a Pydantic entity type `LabResult(value: float, unit: str)`; ingest "LDL 162 mg/dL drawn 2023-08-14". | A node or edge with the custom type exists, with its attributes populated. |
| S3 | Add a fact triple directly, with `valid_at` = 2024-06-02. | Read back: `valid_at` preserved; `created_at` is approximately now. |
| S4 | Write to groups `spike-a` and `spike-b`; search within `spike-a`. | No `spike-b` results. |
| S5 | Re-add the S1 episodes unchanged. | Record whether duplicates appear. This informs the idempotency strategy. |
| S6 | Restart the FalkorDB container. | Data survives. |

**Exit gate.** `docs/adr/001-graphiti-behaviour.md` answers four questions:
1. Exact temporal field names and semantics.
2. Can custom edge attributes hold our metadata? Choose edge attributes or a side table.
3. Does re-ingestion duplicate? If so, the raw store's hash check must block it upstream.
4. Which embedding provider and LLM settings are used.

---

### Phase 1: Data contracts (S)

**Goal.** Pydantic models from section 5, the `FactStore` interface, deterministic IDs and the LLM cache.

**Acceptance tests** (`unit`):

| ID | Test |
|---|---|
| C1 | `valid_to < valid_from` is rejected. |
| C2 | A numeric measurement without `unit` is rejected, unless the `unit_unnormalized` flag is set. |
| C3 | `kind` in {hypothesis, plan, question} requires `provenance.extractor == "reasoner"` and a non-empty `cites`. |
| C4 | `kind == imputed` is rejected unless `config.allow_imputed` is true (default false). |
| C5 | Same inputs give the same `fact_id`; a different `doc_id` gives a different `fact_id`. |
| C6 | JSON round-trip of every model is lossless. |
| C7 | The LLM cache returns the stored response for an identical prompt and makes no network call (mock the client and assert zero calls). |

---

### Phase 2: Raw document store (S)

**Goal.** Immutable, content-addressed storage with metadata and full-text search. Backfill depends on this.

**Build.** SQLite table plus a files directory, an FTS5 index over text documents, and `put()`, `get()`, `search(query, patient_id)`. There is no update or delete method.

**Acceptance tests** (`unit`):

| ID | Test |
|---|---|
| R1 | Putting the same bytes twice returns the same `doc_id` and stores one row. |
| R2 | The module has no update or delete function; a direct SQL `UPDATE` attempt is blocked by a trigger. |
| R3 | `synthetic` and `licence` are required; a missing value raises an error. |
| R4 | `search("tick", "SYN-001")` returns the 2024-06-02 note from fixture SYN-001 and nothing from other patients. |
| R5 | `authored_at` and `received_at` are stored separately; a late-arriving 2023 lab report has `authored_at` in 2023 and `received_at` today. |

---

### Phase 3: Schema registry (M)

**Goal.** A versioned, governed concept catalogue, plus generation of Pydantic models from it at runtime.

**Build.**
- `registry/seed/concepts.yaml` containing:
  - The lab concepts present in the NHANES CSV (built in Phase 5; seed the core panel now).
  - Medication, condition and allergy as generic state concepts.
  - Demographics.
  - `residence` (state), `travel` (event) and `occupation` (state). Part 2's environment context needs to know where the patient was, and when.
- Operations: `ADD`, `EXTEND`, `SPLIT`, `MERGE`, `DEPRECATE`. Each one is logged and creates a new version. Nothing is edited in place.
- `dedupe.py` checks a proposal against existing concepts by normalized name and aliases, by embedding similarity of the description, and by ontology code. An exact or alias match is rejected with a pointer to the existing concept. A high-similarity match goes to review.
- `policy.py` decides which operations auto-approve (`ADD` with no near-duplicate, `EXTEND`) and which need review (`SPLIT`, `MERGE`, near-duplicates, anything on the blocklist). The blocklist rejects fields that encode demographic adjustments of clinical values, such as race-adjusted eGFR.
- `pydantic_gen.py` uses `pydantic.create_model` to turn active concepts into entity types for the extractor.

**Golden seed mapping, to verify.** Verify each code against LOINC before committing:

| Concept | LOINC |
|---|---|
| HbA1c | 4548-4 |
| Total cholesterol | 2093-3 |
| HDL cholesterol | 2085-9 |
| LDL cholesterol (calculated) | 13457-7 |
| Triglycerides | 2571-8 |
| Glucose (serum/plasma) | 2345-7 |
| Creatinine (serum/plasma) | 2160-0 |
| ALT | 1742-6 |
| Hemoglobin | 718-7 |
| Platelets | 777-3 |
| WBC | 6690-2 |
| hs-CRP | 30522-7 |

**Acceptance tests** (`unit`):

| ID | Test |
|---|---|
| G1 | The seed loads; every seeded lab concept has a LOINC code and a canonical unit. |
| G2 | `ADD tick_exposure` creates version 1 with status `active` (auto-approved) and records `created_by` and `reason`. |
| G3 | `ADD "Vit D"` when "25-OH vitamin D" exists with that alias is rejected with a pointer to the existing concept. |
| G4 | `ADD "vitamin D level"` (high similarity, different wording) is routed to review, not auto-approved. |
| G5 | `EXTEND` bumps the version; `get(concept, version=1)` still returns the old shape. |
| G6 | `MERGE` creates a `same_as` link; facts written under the old concept keep their old `concept_id`. |
| G7 | `DEPRECATE` removes the concept from the extractor's live schema; its old facts remain readable. |
| G8 | `pydantic_gen` output's JSON Schema equals the registry's declared shape, for every active concept. |
| G9 | A proposal for a race-adjusted derived field is rejected by policy. |

---

### Phase 4: Units and time (S)

**Goal.** Deterministic normalization of units and dates, with precision kept rather than faked.

**Build.**
- `units.py`: a conversion table for the seeded concepts. Glucose mg/dL ÷ 18.0 = mmol/L. Total cholesterol, HDL and LDL mg/dL ÷ 38.67 = mmol/L. Triglycerides mg/dL ÷ 88.57 = mmol/L. Creatinine mg/dL × 88.4 = µmol/L. HbA1c IFCC mmol/mol = (NGSP % − 2.15) × 10.929.
- Always keep `original_value` and `original_unit`.
- `timeparse.py`: resolve "since March", "in 2019", "a few years ago", "past 12 months" against the document's `authored_at`, and return a time window plus a precision.

**Acceptance tests** (`unit`):

| ID | Test |
|---|---|
| U1 | Glucose 100 mg/dL converts to 5.55 mmol/L (±1%). |
| U2 | HbA1c 6.5% converts to 48 mmol/mol (±1). |
| U3 | Creatinine 1.0 mg/dL converts to 88.4 µmol/L. |
| U4 | An unknown unit stores the fact with the `unit_unnormalized` flag; the fact is not dropped. |
| U5 | The same LDL given in mg/dL and in mmol/L normalizes to the same canonical value (±1%). |
| T1 | "since March" in a note dated 2025-06-10 gives `valid_from` 2025-03, precision month. |
| T2 | "past 12 months" relative to 2018-05-01 gives the window 2017-05-01 to 2018-05-01, precision approximate. |
| T3 | "a few years ago" gives precision approximate, never day. |

---

### Phase 5: Structured ingestion from NHANES (M)

**Goal.** Ingest the NHANES 2017–March 2020 adult table deterministically, with no LLM, and losslessly. Input is `data/nhanes_2017_2020_adults.csv` from the `lab-action-datasets` repo (`python scripts/build_nhanes_2017_2020.py`).

**Build.**
1. Read the CSV header and the NHANES codebook. Write `mappings/nhanes_2017_2020.yaml` with one entry per column: `column`, `concept_id`, `kind`, `unit`, `label_role`, or `ignore: <reason>`. Do not guess column meanings; check each against the codebook.
2. Patient ID is `NH1720-<SEQN>`.
3. Each row becomes one raw document (`doc_type: lab_panel_row`, `synthetic: false`, `licence: public-domain-us-gov`).
4. Valid time. The public files give no exact exam date. Use the cycle window 2017-01-01 to 2020-03-31, precision `cycle`, and keep the six-month exam period variable as an attribute if it is present.
5. Labs become `kind: measurement`, `label_role: input`.
6. "Did a doctor tell you to..." answers become `kind: reported` and `label_role: reported_action`. Phrase them as what the patient reported, with a 12-month window before the exam. Never store them as `clinician_action`, and never link them to a specific lab result. The survey doesn't tie them to one.
7. Prescriptions become `kind: state` and `label_role: prescription`, with the ICD-10 reason code as an attribute and source `interview`.
8. Diagnosis answers ("told you have diabetes") become `kind: reported` and `label_role: diagnosis_answer`.
9. Self-reported race/ethnicity becomes `kind: demographic`, attribute `use_policy: no_biological_inference`. It is kept separate from any future genetic ancestry concept.
10. Survey weights and design variables (`label_role: survey_meta`) go to the eval store only. They are never patient facts.
11. If a column with both SI and conventional versions exists, map both to one concept. They must produce one fact.

**Acceptance tests** (`graph` marker unless noted):

| ID | Test |
|---|---|
| N1 | (`unit`) Every CSV column appears in the mapping file, mapped or explicitly ignored with a reason. |
| N2 | Round-trip: ingest 200 adults (seeded random sample, seed 42). Rebuild each row's mapped values from the fact store and compare to the CSV: every non-missing value matches within 1% after unit conversion. |
| N3 | Missing cells produce `assertion: unknown`, or no fact at all. Never a value of 0, never `absent`. Check by counting facts with value 0 where the CSV cell was empty: must be zero. |
| N4 | Dual SI/conventional columns produce exactly one fact per patient per concept. |
| N5 | No fact has `label_role: reported_action` with a kind other than `reported`; no fact has `label_role: clinician_action` at all (NHANES has none). |
| N6 | No fact in the graph has `label_role: survey_meta`. The eval store holds the weights for all 200 patients. |
| N7 | Idempotency: re-ingest the same 200 rows; fact count and outbox event count are unchanged. |
| N8 | Every NHANES fact has `valid_precision: cycle` and `synthetic: false` on its document. |
| N9 | (`slow`) Ingest 1,000 adults; record the time in `docs/progress.md`. No pass threshold yet; this sets the baseline. |

---

### Phase 6: Fact store writer and views (M)

**Goal.** Write facts to Graphiti and read them back with exact temporal semantics. Views use direct Cypher queries for determinism; Graphiti search is reserved for semantic retrieval.

**Build.** `views.py` provides the following:
- `current(patient)`: facts not superseded, with an open or current valid interval.
- `as_of(patient, valid_at, known_at=None)`: what was true at `valid_at`, according to what was known at `known_at` (default: now).
- `as_known_at(patient, known_at)`: everything believed at system time `known_at`.
- `timeline(patient, concept)`: all versions in valid-time order, including superseded ones, marked.
- `diff(patient, known_from, known_to)`: facts added, closed or superseded between two system times. Part 2 uses this for "what changed since the last loop".
- `evidence_view(...)`: any of the above with inferred kinds removed. This is the default for Part 2.

**Imprecise times.** A fact with a coarse precision is included in `as_of(t)` if its window overlaps `t`, and is returned with `time_uncertain: true`.

**Acceptance tests** (`graph`), on fixture SYN-001 loaded by a deterministic fixture writer (no LLM):

| ID | Test |
|---|---|
| V1 | `current` shows metformin 1000 mg and not 500 mg. |
| V2 | `as_of(2024-09-01)` shows metformin 500 mg. |
| V3 | `timeline(metformin)` returns both versions in order, with intervals. |
| V4 | `as_known_at` a moment before the late LDL report was received excludes the 2023 LDL; `as_of(2023-09-01)` with `known_at` = now includes it. |
| V5 | `diff` across the dose-change ingestion shows one interval closed and one fact added. |
| V6 | An NHANES fact with precision `cycle` appears in `as_of(2018-06-01)` with `time_uncertain: true`. |
| V7 | Group isolation: views for SYN-001 never return SYN-002 facts. |

---

### Phase 7: Temporal reconciliation (M)

**Goal.** Deterministic rules decide what closes, what appends and what is retracted, by fact kind. Graphiti's LLM-driven invalidation is checked against these rules, not trusted blindly.

**Rules.**

| Kind | New fact for the same concept | Action |
|---|---|---|
| state | Different value, later `valid_from` | Close the old fact's `valid_to` at the new `valid_from`; open the new fact. |
| state | Source says "entered in error" or is an explicit correction | Set `superseded_at` = now on the wrong fact; insert nothing. |
| measurement | Any | Append. Never close or invalidate another measurement. |
| event | Any | Append. Events are immutable. |
| reported | Any | Append, with its own window. |
| hypothesis, plan, question | Any | Append, never evidence; reconciliation skips them. |

**Conflict check.** After each LLM ingestion, compare Graphiti's invalidations to these rules. Any disagreement is logged to `reconcile_conflicts` and resolved in favour of the rules. The classic case: Graphiti invalidating an old LDL measurement because a new one arrived.

**Acceptance tests** (`graph`):

| ID | Test |
|---|---|
| K1 | The metformin dose change closes 500 mg at 2025-06-10 and opens 1000 mg. |
| K2 | The penicillin allergy marked "entered in error" on 2025-01-12 is gone from `current`, but present in `as_known_at(2024-12-31)`. |
| K3 | Two LDL measurements (2023-08-14 and 2025-02-01): both remain valid; neither has `invalid_at`. |
| K4 | Order invariance. Ingest SYN-001's documents in date order, then in reverse order, into separate groups. The final `current` views are identical, and so are the `timeline` views for every concept, ignoring system times. |
| K5 | Any reconciliation conflict on the fixtures is logged and resolved by the rules; after resolution, the K1 to K3 assertions still hold. |

---

### Phase 8: Unstructured ingestion from clinical notes (L)

**Goal.** Turn free-text notes into typed facts. Each fact gets a span, an assertion status, a subject (patient or family member) and a time window.

**Two candidate designs. Run both on the fixtures, then pick one.**
- **A. Graphiti extraction.** `add_episode` with `reference_time = authored_at`, `group_id = patient_id`, and entity types generated from the registry. A post-pass then grounds the extracted entities to concepts and fills in assertion, subject and span.
- **B. Own extraction.** One structured-output LLM call per note, whose JSON schema is generated from the live registry. It returns fact candidates with assertion, subject, span and time expressions. These are grounded, reconciled, and written with direct fact triples.

Expect B to win on negation and family history, because those are explicit fields in its output schema. If time is short, build B only. Record the choice in `docs/adr/002-extraction-path.md`.

**Grounding** (`grounding.py`) tries, in order: exact name or alias match; ontology code match; embedding similarity above a threshold. If nothing matches, the entity becomes a **provisional concept** (Phase 9). It must never be forced onto the nearest common concept.

**Acceptance tests** (`llm` marker; use the LLM cache, temperature 0):

| ID | Test | Target |
|---|---|---|
| E1 | Precision and recall of extracted facts against `expected_facts.yaml` across SYN-001 to SYN-005. A match means same concept, assertion, subject and value, with the valid window overlapping. | Recall ≥ 0.85, precision ≥ 0.90. Record actual values. |
| E2 | Negation: "denies chest pain" gives chest pain `assertion: absent`. | All negation cases in the fixtures pass. |
| E3 | Family history: "mother diagnosed with breast cancer at 45" gives `subject: family_member, relation: mother`. The patient has no breast cancer fact. | All pass. |
| E4 | Time expressions resolve as in tests T1 to T3, using the note date. | All pass. |
| E5 | Rare terms: "Beighton score 7/9" and "skin hyperextensibility" do not collapse into "joint pain" or any other unrelated seeded concept. | All pass. |
| E6 | Units in text: "LDL 3.6 mmol/L" normalizes correctly. | All pass. |
| E7 | Stability: three uncached runs give fact sets whose concept/assertion/subject keys have Jaccard similarity ≥ 0.9 between every pair. | ≥ 0.9 |
| E8 | "Referred to genetic counselling" becomes `kind: event`, `label_role: clinician_action`. | Pass |
| E9 | Every extracted fact's span, taken from the source text, contains the evidence (substring check on the key term). | 100% |

---

### Phase 9: Dynamic schema proposals and governance (M)

**Goal.** The schema grows from both directions, under governance. Bottom-up, the extractor proposes concepts for things that don't fit. Top-down, Part 2 requests fields it needs.

**Build.**
- Extractor output includes `unmapped` items. Each one becomes a proposal with a drafted name, description, kind, value type and evidence span.
- `request_fields(proposals, requested_by, reason)` is the top-down entry point. It is part of the Part 2 API, but built now.
- Policy (from Phase 3): `ADD` with no near-duplicate auto-activates. Near-duplicates go to a review queue. Proposals per document are capped (`config.max_proposals_per_doc`, default 5); the excess goes to review.
- A provisional concept can hold facts immediately, flagged `provisional_concept`. It is promoted when it gets an ontology code or a reviewer approves it.
- Activating a concept bumps the registry version and enqueues a backfill job (Phase 10).

**Acceptance tests:**

| ID | Test |
|---|---|
| D1 | SYN-005 "Oura readiness score 62" creates a provisional measurement concept with a description; the fact is stored and flagged. |
| D2 | Sprawl: SYN-005's "readiness 70" and "daily readiness 58" map to the same concept as D1. Then feed `tests/fixtures/synonym_proposals.yaml` (20 phrasings of 5 real concepts): at most 5 concepts are created, and the rest become aliases or review items. |
| D3 | `request_fields([tick_exposure])` activates the concept. The next note that mentions a tick bite extracts it without any code change. |
| D4 | "Beighton score 7/9" creates a provisional measurement concept (value 7, scale 0–9), not a mapping onto an unrelated concept. |
| D5 | Facts written after activation carry the new `schema_version`; earlier facts keep their old one. |
| D6 | A near-duplicate proposal from the extractor goes to review and is not auto-activated. |
| D7 | A note with eight novel items creates five proposals plus three review items. |

---

### Phase 10: Backfill (M)

**Goal.** When a concept is activated, re-read old raw documents for it. Hits are dated at the old document's time and recorded now. This is the bitemporal payoff.

**Build.** `backfill.py`:
1. Find candidate documents with full-text search on the name and aliases, plus embedding search on the description. Restrict to the patient or patients in scope. Cap at K documents (`config.backfill_max_docs`, default 20).
2. Run a narrow extraction for only the new concept on each candidate.
3. Write facts with `provenance.extractor = "backfill@1"`, the job's `run_id`, `recorded_at = now`, and the valid time from the document.
4. Write nothing for documents that don't mention the concept. Silence is `unknown`, never `absent`.
5. If more than K candidates exist, log `backfill_incomplete`; it shows up in `get_gaps`.
6. Emit a `backfill_done` event.

**Acceptance tests:**

| ID | Test |
|---|---|
| B1 | Activate `tick_exposure` for SYN-001. Backfill finds the 2024-06-02 note and writes `assertion: present`, valid window within the 7 days before 2024-06-02, precision approximate, `recorded_at` today. |
| B2 | Bitemporal payoff: `as_known_at(just before the backfill)` has no tick fact; `as_known_at(now)` does; `as_of(2024-06-05)` shows it as present. |
| B3 | No false absent: SYN-001 notes without a tick mention produce no tick facts; SYN-002 (never mentions ticks) has no tick fact at all. |
| B4 | SYN-004's "No known tick bites" becomes `assertion: absent`, with the span. |
| B5 | Idempotency: running backfill twice adds no new facts. |
| B6 | With K = 1 and two candidate documents, one is processed and `backfill_incomplete` is logged and visible in `get_gaps`. |

---

### Phase 11: Part 2 interface (M)

**Goal.** Build the full contract in section 8, plus the outbox. Test it with a stub "reasoner" script. The real Part 2 comes later.

**Acceptance tests:**

| ID | Test |
|---|---|
| A1 | `get_patient_slice` returns evidence facts with `fact_id`s and excludes hypothesis, plan and question by default. With `include_inferred=True` they appear, labelled. |
| A2 | `deltas_since` returns only changes after the given system time. |
| A3 | `get_gaps(SYN-002, [c.tick_exposure, c.travel])` returns both as unknown, with backfill status for each. |
| A4 | `write_inferred(kind="hypothesis", cites=[...])` stores the fact. Citing a nonexistent ID, or another inferred fact, is rejected. |
| A5 | Circularity: a stored hypothesis never appears in `evidence_view`, and can't be cited by a later `write_inferred`. |
| A6 | Question-and-answer loop. Write the question "Any tick bites in the last year?" for SYN-002. Ingest a `patient_answer` document ("Yes, one in May while gardening") with `reply_to` set to the question's ID. Result: a `tick_exposure` present fact whose provenance points at the answer, and `get_gaps` no longer lists tick exposure. |
| A7 | Every commit emits an outbox event in order (`new_fact`, `closed_fact`, `superseded_fact`, `schema_changed`, `backfill_done`). Idempotent re-ingestion emits none. |
| A8 | `request_fields` returns a status per proposal: `active`, `review`, or `rejected` with a reason. |

---

### Phase 12: Demo UI (M)

**Goal.** A Streamlit app that makes the time axis and the dynamic schema visible.

**Screens.**
- Patient picker and a valid-time slider, with an "as known at" toggle.
- Per-concept timeline showing closed intervals greyed out.
- Provenance drawer: click a fact to see the source document with the span highlighted.
- Schema registry: active, provisional and review-queue concepts, with an approve button that triggers backfill.
- Event log.

**Acceptance tests:**
- UI1: A Streamlit `AppTest` smoke test: the app renders with no exceptions; moving the slider from 2026 to 2024 changes the metformin dose shown.
- UI2: Approving a pending proposal in the app produces a `backfill_done` event.
- Manual: run the demo script (section 10) end to end, twice in a row, from a fresh database.

---

### Phase 13: Evaluation report and bias audit (S)

**Goal.** One command proves Part 1 works and is clean.

`python eval/run_eval.py` writes `eval/report.md` with one row per metric, its threshold from `config.yaml`, and pass/fail:

| Metric | Source test | Threshold (initial) |
|---|---|---|
| NHANES round-trip accuracy | N2 | 100% within 1% |
| Missing-as-zero count | N3 | 0 |
| Extraction precision / recall | E1 | ≥ 0.90 / ≥ 0.85 |
| Negation and family-history accuracy | E2, E3 | 100% on fixtures |
| Order invariance | K4 | identical |
| Backfill recall on fixtures | B1, B4 | 100% |
| False-absent count | B3 | 0 |
| Schema sprawl (concepts per real concept) | D2 | ≤ 1.0 |
| Extraction stability (Jaccard) | E7 | ≥ 0.9 |
| Firewall audit | F1–F3 | 0 leaks |
| Bias audit | F4–F10 | all pass |

The report exits nonzero if anything fails, so it can be run in CI.

---

## 7. Test data and the bias firewall

The test data comes from the `lab-action-datasets` repo plus synthetic fixtures. That data carries known biases. Part 1 must store it faithfully without letting those biases become assumptions in the system. The rule: Part 1 records what was measured, said and done, with provenance. It never encodes what should have been done.

### 7.1 Dataset roles

| Source | Role in Part 1 tests | Allowed | Not allowed |
|---|---|---|---|
| NHANES 2017–Mar 2020 adults (`build_nhanes_2017_2020.py`) | Structured ingestion, round-trip, units, firewall, scale | Labs as inputs; advice and diagnosis answers as `reported`; prescriptions as `state` | Treating advice or prescriptions as ground truth; stitching different people into a timeline; prevalence without survey weights |
| Synthetic patients SYN-001 to SYN-005 | Temporal rules, note extraction, backfill, dynamic schema | Everything | Being presented as real data |
| Synthea (optional) | FHIR ingestion mechanics, longer timelines at scale | Mechanics only | Any reasoning metric, or deriving rules from it (its patients are generated by rules, so it would only confirm those rules) |
| NAMCS (optional stretch) | A second structured source, exercising `clinician_action` | Visit actions stored as what happened | Ground truth for what should happen |
| MIMIC-IV, EHRSHOT (optional, credentialed) | Realistic longitudinal timelines | Only within the data use agreement; check it before sending any text to a hosted LLM | Anything the agreement forbids |
| HealthCareMagic, Reddit AskDocs text | Not used | | Licence unclear |
| Masked-autoencoder imputed panels | Not used in Part 1 | | Ingesting as patient facts (blocked by test C4) |

### 7.2 Biases, guards and tests

| # | Bias in the data | Guard in Part 1 | Tests |
|---|---|---|---|
| B1 | Recorded advice and prescriptions reflect past practice, including under-treatment and access to care. | Stored as `reported` or `clinician_action` (what happened), never as a recommendation. The label firewall withholds them in evaluation runs. | N5, F1–F3 |
| B2 | Advice answers are recall-based and not tied to any lab result. | `kind: reported` with a 12-month window. No edge links a reported action to a lab fact. | N5, F4 |
| B3 | NHANES is cross-sectional: one snapshot per person. | No fabricated trajectories. Each NHANES patient has exactly one raw document. Timelines come only from synthetic fixtures or genuinely longitudinal sources. | F5 |
| B4 | Sampling skew: the repo re-samples toward a younger, healthier mix, and its counts are unweighted. | Test samples are seeded and stratified for coverage (extreme values, missingness), with the recipe saved. Weights live in the eval store. Part 1 computes no prevalence. | N6, F6 |
| B5 | Imputed values look real but aren't measurements. | Blocked by default; if ever allowed, `kind: imputed`, excluded from evidence. | C4, F7 |
| B6 | Synthea data is generated by rules. | Mechanics tests only; documents flagged synthetic; excluded from any reasoning metric. | F8 |
| B7 | Race/ethnicity can be misused as a biological proxy (for example, the older race-adjusted eGFR equation). | Stored as a self-reported demographic with `use_policy: no_biological_inference`. Part 1 derives nothing from it. The registry blocks race-adjusted fields. Note for Part 2: if eGFR is computed, use the race-free CKD-EPI 2021 equation. | G9, F9 |
| B8 | Reference ranges vary by lab, sex and age. | Store the source's range only; never invent one; no high/low flags in Part 1. | F10 |
| B9 | LLMs normalize rare terms toward common ones. | Rare-term fixtures; provisional concepts instead of forced mappings. | E5, D4 |
| B10 | LLMs confuse family history with the patient's own history. | `subject` and `relation` fields. | E3 |
| B11 | Label leakage: when evaluating Part 2 on, say, lipid actions, a profile that already contains "taking a statin" gives away the answer. | Firewall masks per evaluation task. | F1–F3 |

### 7.3 Firewall configuration and audit tests

```yaml
# tests/fixtures/firewall_masks.yaml
masks:
  lipid_actions:
    applies_to_sources: [nhanes_2017_2020]
    withhold_label_roles: [reported_action, prescription, diagnosis_answer]
    withhold_concepts: []        # filled from the mapping file, e.g. statin, cholesterol-medication advice
  glycemic_actions:
    applies_to_sources: [nhanes_2017_2020]
    withhold_label_roles: [reported_action, prescription, diagnosis_answer]
    withhold_concepts: []
```

| ID | Test |
|---|---|
| F1 | With `lipid_actions` on, the graph has zero facts with withheld roles or concepts for masked patients. The eval store holds exactly the withheld count. |
| F2 | With no mask (product mode), the same facts are in the graph. |
| F3 | Masking doesn't change the `fact_id` or value of any unmasked fact (diff two runs). |
| F4 | No edge links a `reported_action` fact to a lab fact. |
| F5 | Every `NH1720-*` patient has exactly one raw document. |
| F6 | `tests/fixtures/nhanes_sample_recipe.yaml` (seed, strata, size) reproduces the same patient IDs on rerun. |
| F7 | Zero facts of kind `imputed` in the graph. |
| F8 | Every Synthea document has `synthetic: true`, and the eval report excludes Synthea from reasoning metrics. |
| F9 | No fact has provenance pointing to a demographic fact as input, and no derived clinical value exists anywhere in Part 1 (no eGFR, risk scores or flags). |
| F10 | No fact has a `reference_range` unless the source document contains one. |

### 7.4 Synthetic patient fixtures

Claude Code writes the notes from these specs. A human reviews each `expected_facts.yaml` once, since these are the golden labels. Notes should read like short, realistic clinic notes, with unambiguous facts.

**SYN-001, temporal mechanics.**
- 2024-03-04 note: new type 2 diabetes; start metformin 500 mg daily; allergy: penicillin (rash).
- 2024-06-02 note: tolerating metformin; hiked in Connecticut over the weekend and removed a tick from her leg the same day; no rash. (`tick_exposure` is not seeded; this note exists for the backfill tests.)
- 2025-01-12 note: penicillin allergy entered in error; tolerated amoxicillin in 2023 with no reaction.
- 2025-02-01 lab report: LDL 3.6 mmol/L.
- 2025-06-10 note: HbA1c 7.4%; increase metformin to 1000 mg daily.
- Lab report dated 2023-08-14, received today: LDL 162 mg/dL.

**SYN-002, family history and negation.**
- Mother diagnosed with breast cancer at 45; maternal aunt with ovarian cancer.
- No personal history of cancer; denies breast lumps.
- Referred to genetic counselling.
- No mention of ticks or travel (used by B3, A3 and A6).

**SYN-003, rare phenotype, no diagnosis.**
- Three notes over 18 months: recurrent shoulder dislocations; soft, unusually stretchy skin; easy bruising; Beighton score 7/9; chronic widespread pain.
- Expected: findings present, each grounded or provisional, with HPO slots filled where grounding finds a match (verify the IDs). Nothing collapses into a generic pain concept.

**SYN-004, units and imprecise time.**
- Fasting glucose 6.1 mmol/L; creatinine 88 µmol/L.
- Shingles "a few years ago".
- Smoked from age 20 until 2019 (state with an interval; date of birth given in the note).
- Night sweats "since March".
- "No known tick bites" (used by B4).

**SYN-005, novel metrics and synonyms.**
- Device exports and notes: "Oura readiness score 62", "readiness 70", "daily readiness 58", "HRV (RMSSD) 34 ms".
- Expected: one provisional readiness concept with aliases, and one HRV concept.

---

## 8. Contract for Part 2

Part 2 depends only on this interface, in `src/accum/part2_api.py`.

```python
def get_patient_slice(patient_id: str,
                      valid_at: datetime | None = None,      # default: now
                      known_at: datetime | None = None,      # default: now
                      kinds: list[FactKind] | None = None,
                      include_inferred: bool = False,
                      deltas_since: datetime | None = None) -> PatientSlice: ...
    # PatientSlice: facts (with fact_ids, provenance, time_uncertain), deltas, generated_at

def get_gaps(patient_id: str, concept_ids: list[str]) -> list[Gap]: ...
    # Gap: concept_id, status (unknown | absent | present), backfill_status, last_checked

def request_fields(proposals: list[FieldProposal], requested_by: str, reason: str) -> list[RegistryResult]: ...

def write_inferred(patient_id: str, kind: Literal["hypothesis", "plan", "question"],
                   payload: dict, cites: list[str], run_id: str) -> str: ...   # returns fact_id

def ingest_document(doc: RawDocument) -> IngestResult: ...   # answers and test results come back this way

def poll_events(since_event_id: int | None) -> list[Event]: ...
```

**Reserved for Part 2. Plan for them, don't build them.**
- **Context cards store.** External context (genetics, environment, outbreaks) uses the same bitemporal model plus an `expires_at` field. Soft cards go to the LLM; hard cards go to the rule engine. Keep it as a separate store; it's not patient data.
- **Genotype facts.** `kind: genotype` is reserved. Genotype always outranks ancestry when Part 2 reasons about genetics.
- **HPO mappings** on concepts, used by the rare-disease matcher.
- **Residence, travel and occupation** facts, used by the environment context. Seeded in Phase 3.
- **Patient similarity** ("patients like this"). A later index over evidence views. Per the dataset plan, compare patients on how far each marker sits outside its source reference range, not on raw values.

**What Part 1 must never do for Part 2:** compute clinical scores or flags, rank anything, store a recommendation as a fact of kind other than `plan`, or let an inferred fact into an evidence view.

---

## 9. Risks and open decisions

| Risk | Mitigation |
|---|---|
| Graphiti API differs from this document | Phase 0 spike and ADR-001; the `FactStore` interface isolates the library. |
| Graphiti invalidates facts our rules wouldn't | Phase 7 conflict check; rules win. |
| Graphiti's entity resolution merges distinct concepts ("vitamin D level" vs "vitamin D3 supplement") | Ground to registry `concept_id`s ourselves; test with the synonym fixture. |
| LLM extraction drifts between runs | Temperature 0, LLM cache, stability test E7. |
| Schema sprawl | Deduplication, review queue, per-document caps, sprawl metric. |
| Cost | Structured data never hits an LLM; backfill is capped; LLM cache in tests. |
| Data loss on restart | Docker volume; test S6. |

**Open decisions for the human:**
1. Approval policy in the demo: auto-activate new fields, or show an on-screen approval step? The approval step is slower but makes the dynamic schema visible.
2. Embedding provider (decided in Phase 0).
3. Whether to add the optional sources (Synthea, NAMCS) in this hackathon or later.

---

## 10. Demo script and definition of done

**Demo script** (from a fresh database, about 3 minutes):
1. Load SYN-001. Set both the slider and "as known at" to September 2024: metformin 500 mg, penicillin allergy listed.
2. Switch "as known at" to today: the allergy is gone (entered in error) but still visible in the history.
3. Ingest the 2025-06-10 note live: 500 mg closes and 1000 mg opens on the timeline.
4. Ingest the late lab report: an LDL appears back in August 2023, recorded today.
5. Act as Part 2: request `tick_exposure`. Approve it. Backfill finds the June 2024 note. Toggle "as known at" before and after to show the fact appearing in the past.
6. Load 200 NHANES adults; open the eval report: round-trip 100%, zero firewall leaks, bias audit passing.

**Part 1 is done when:**
- All phase tests pass: `pytest -m "unit or graph or llm"`.
- `python eval/run_eval.py` exits zero.
- The demo script runs end to end twice from a fresh database.
- ADR-001 and ADR-002 exist, and `docs/progress.md` records the baselines.
- The section 8 interface is implemented and covered by Phase 11 tests, so Part 2 can start against it.