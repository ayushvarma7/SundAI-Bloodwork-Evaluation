# Temporal Health Profile, Part 2: Call to Action

Design document for implementation with Claude Code
Version 0.1, 2026-11-29. Scope: hackathon MVP. Companion to `part1-data-accumulation-design.md`.

---

## 0. How to use this document

This document is written for Claude Code to implement, and for a human to review.

1. Implement the phases in order (section 7). Each phase has a goal, a build list, acceptance tests and an exit gate. Do not start a phase until the previous phase's tests pass.
2. **The rules track is already built. Do not modify anything under `backend/app/guideline/`, `rules/`, or `safe_expr.py`.** Part 2 only consumes the rules track's output. Phase 0 discovers its exact entry points.
3. When reality differs from this document (an API, a file, a field), do not improvise silently. Write a decision record in `docs/adr/P2-NNN-title.md` (what you found, what you decided, why), then continue.
4. Never weaken a test to make it pass. If a test looks wrong, write an ADR and ask.
5. Synthetic and public data only. No real patient data, ever.
6. Every LLM test must run first against the scripted fake model (section 10.3), which is free and deterministic. Only then run it against the real model with the record/replay cache.
7. Part 1 needs a few small changes for Part 2. They are listed in section 6, along with the Part 2 phase that needs each one. Do each change before the phase that needs it, with its own tests.

---

## 1. Context and scope

### 1.1 What already exists

| Piece | Status | What Part 2 uses from it |
|---|---|---|
| Part 1, data accumulation | Built | `part2_api.py`: `get_patient_slice`, `get_gaps`, `request_fields`, `write_inferred`, `ingest_document`, `poll_events`. Bitemporal facts, schema registry, raw store, record/replay LLM cache. |
| Rules track | Built (by a teammate) | Rule definitions as JSON (`Rule.to_dict()`, section 5.1), the expression checker `safe_expr.py`, and whatever evaluation entry point exists (found in Phase 0). |

### 1.2 What this document builds

```
Trigger → Context builder → Input snapshot ─┬─ Rules track adapter (consume only) → Rule plan ─┐
                                            └─ LLM track (doctor panel)          → Panel plan ─┤
                                                                                               ▼
                       Write back ◄── Review and deliver ◄── Final adjudicator loop ◄── Consolidate
```

1. **Trigger and snapshot.** Wake up on Part 1 events. Freeze one input snapshot: the patient slice plus the selected world context.
2. **Rules track adapter.** Build rule variables from the snapshot, call the existing rule engine, wrap the fired rules, send urgent alerts.
3. **LLM track.** Triage from data only, choose a depth, fill the doctor seats, run isolated doctors, merge their drafts, verify, critique and patch.
4. **Consolidation.** Plain code; the only place the two tracks' plans meet.
5. **Final adjudicator loop.** Routes the remaining conflicts: re-ask the panel, request data, flag a rule, or show both positions. Runs an arbitrary number of passes, with stop conditions.
6. **Review and delivery.** Clinician review screen; a view for the person.
7. **End-to-end feedback.** Review decisions change the data structures: new facts, new schema concepts, new vocabulary, rule candidates for the rules team, card updates, panel statistics.

### 1.3 Users

Two kinds of people use the system, and both are first-class:

1. People with a clinical concern.
2. Healthy people tracking and improving their health.

For healthy people, "nothing needs a doctor" is a real answer. Their main risk is overdiagnosis, not a missed disease. The output is decision support that a licensed clinician reviews before anything clinical reaches the person.

---

## 2. Principles (non-negotiable)

| # | Principle | What it means in code |
|---|---|---|
| Q1 | The two tracks are independent until consolidation | The LLM track never sees fired rules, and the rules track never sees LLM output. Enforced by an import-boundary test (section 9.1) and prompt scans. |
| Q2 | **Doctors never interact** | No doctor prompt ever contains another doctor's output, directly or paraphrased. No cross-examination round. Re-asks use a fixed template with structured fields only. Enforced by canary nonces and prompt scans (section 9.2). |
| Q3 | Same inputs for everyone | One frozen snapshot per run: the patient slice plus world cards. Every track and every loop pass reads that snapshot, until a data request cuts a new one. |
| Q4 | Rules are never edited or dropped by Part 2 | Rule items appear in the final plan with their own text. The loop can only add data or flag applicability. |
| Q5 | Inferred is never evidence | Panel hypotheses, plans and questions can't be cited as evidence. Clinician decisions are human facts and can be. |
| Q6 | Routing uses the data only | Mode, depth and seats come from data signals (out-of-range values, baseline changes, symptoms, goals), never from fired rules. |
| Q7 | Everything that can be configuration is configuration | Doctors, seats, lenses, cards, vocabulary, variables, thresholds, budgets and model tiers live in versioned YAML or CSV files, with no code changes needed to extend them (section 11). |
| Q8 | Every run is reproducible | A run record stores the snapshot hash, card IDs, configuration versions, prompt versions, model IDs, and every prompt and response. |
| Q9 | Race and ethnicity never reach an LLM | They may be used only as rule variables or in card selection. They never appear in any prompt. Enforced by a prompt scan. |
| Q10 | Tokens are spent where uncertainty is | Depth routing, compact case cards, cached shared prefixes, capped outputs, code merges, and patching only failed items. |
| Q11 | Nothing is silently dropped | Consolidation keeps every item, labeled by source. Unresolved conflicts are shown to the clinician. |

---

## 3. Glossary

- **Snapshot.** The frozen input for one run: a patient slice from Part 1 (as of a time), the selected world cards, and the variables built for the rules. Identified by a content hash.
- **World context / card.** A short, sourced piece of outside knowledge (environment, outbreak, genetics, biological variation, screening schedule) with a validity window and conditions for when it applies.
  - **Soft card.** Nudges reasoning; goes to the LLM track.
  - **Hard card.** A deterministic fact for the rules track, used only if a rule variable asks for it.
- **Lens.** The set of information blocks a given doctor receives on top of the shared core.
- **Seat.** One of the panel positions. Each seat has candidate doctors and data-driven conditions for choosing among them.
- **Depth.** How much panel a case gets: `quick` (one cheap call), `small` (three seats) or `full` (five seats).
- **Case card.** A compact, ID-tagged text rendering of the snapshot. It is the only patient data the LLM sees.
- **Draft.** One doctor's independent output.
- **Digest.** The code-merged view of all drafts, with support counts and disputes.
- **Panel adjudicator.** An LLM role inside the LLM track that resolves disputes between drafts. It is not a doctor, and its output never reaches a doctor.
- **Final adjudicator.** An LLM role after consolidation that routes conflicts between the rule plan and the panel plan. It never deletes anything.
- **RCV (reference change value).** The smallest change between two results that exceeds normal within-person biological variation plus lab measurement error.
- **Canary nonce.** A random token each doctor must echo in its draft. If it ever shows up in another doctor's prompt, isolation has been broken.
- **Pass.** One iteration of the final adjudicator loop.
- **Pass 0.** The two independent plans before any feedback. Stored permanently.

---

## 4. Architecture

### 4.1 End-to-end flow

```mermaid
flowchart TD
  P1[(Part 1: facts, registry, raw store)] -->|outbox events| TRG[Trigger<br/>batch, filter, no self-trigger]
  WL[(World card library)] --> CB
  P1 -->|get_patient_slice| CB[Context builder<br/>relevance filter, freeze cards]
  TRG --> CB
  CB --> SNAP[Input snapshot<br/>slice + cards + run record]
  SNAP --> VB[Variable builder]
  VB --> RA[Rules adapter<br/>calls existing engine]
  RA -->|urgent| ALERT[Urgent alert sink]
  RA --> RP[Rule plan]
  SNAP --> TRI[Triage: data-only flags<br/>baseline / RCV, mode, depth]
  TRI --> SEAT[Seat filling]
  SEAT --> QP[Quick pass]
  SEAT --> DOC[Isolated doctors x3 or x5]
  DOC --> DIG[Digest, code]
  DIG --> PADJ[Panel adjudicator<br/>disputes only]
  PADJ --> VER[Verify, code]
  QP --> VER
  VER <--> PATCH[Patch failing items]
  VER --> CRIT[Critic, cheap model]
  CRIT --> PP[Panel plan]
  RP --> CONS[Consolidate, code]
  PP --> CONS
  CONS --> STOP{Stop check}
  STOP -->|conflicts left| FADJ[Final adjudicator<br/>blind positions, routes]
  FADJ -->|re-ask| DOC
  FADJ -->|request data| P1
  FADJ -->|flag rule| CONS
  STOP -->|done| REV[Review and deliver]
  REV --> FB[Feedback write-back]
  FB --> P1
  FB --> REGS[(Registries: vocab, cards,<br/>rule candidates, stats)]
```

### 4.2 Component ownership

| Component | Track | LLM? | Phase |
|---|---|---|---|
| Rules adapter + variable builder | Rules | No | P2-2 |
| Context builder + card library | Shared | No | P2-3 |
| Trigger, snapshot, run record, budget | Shared | No | P2-4 |
| Baseline/RCV, triage, depth, seats | LLM | No | P2-5 |
| Case card, lens blocks, prompt builder | LLM | No | P2-6 |
| Doctor runner | LLM | Yes | P2-7 |
| Digest + panel adjudicator + test ranking | LLM | Partly | P2-8 |
| Verify, critic, patch | LLM | Partly | P2-9 |
| Quick pass | LLM | Yes | P2-10 |
| Consolidation | Shared | No | P2-11 |
| Final adjudicator loop | Shared | Partly | P2-12 |
| Review UI and delivery | Shared | No | P2-13 |
| Feedback write-back | Shared | Partly | P2-14 |
| Evaluation harness | Shared | Partly | P2-15 |

### 4.3 Stores added by Part 2

| Store | Holds | Format |
|---|---|---|
| Run store | Run records, snapshots, every prompt and response, drafts, plans, passes, decisions | SQLite + JSON blobs, append-only |
| World card library | Context cards, the biological-variation table | `config/cards/*.yaml`, `config/biovariation.csv`, versioned |
| Doctor and seat configuration | Personas, lenses, seats, depth rules | `config/doctors/*.yaml`, `config/seats.yaml`, `config/triage.yaml` |
| Vocabulary registry | Action families, Part 2 action-type extensions, target aliases | `config/vocab/*.yaml` plus a SQLite registry for proposals |
| Variable map | Rule variable → Part 1 concept, unit, window, derivation | `config/variables.yaml` |
| Feedback queues | Rule candidates, applicability flags, card proposals, vocabulary proposals | `exports/feedback/<date>/*.csv`, plus SQLite |
| Alert sink | Urgent alerts | SQLite table, plus a UI banner |

### 4.4 Repository layout (additions)

```
health-loop/
  config/
    variables.yaml  triage.yaml  seats.yaml  budget.yaml  models.yaml  consolidation.yaml
    doctors/  generalist.yaml  generalist_prevention.yaml  specialist_cardiometabolic.yaml
              prevention_specialist.yaml  zebra_hunter.yaml  coach.yaml  context.yaml  steward.yaml
    cards/    environment/*.yaml  outbreak/*.yaml  genetics/*.yaml  screening/*.yaml
    biovariation.csv
    vocab/    action_families.yaml  action_types_ext.yaml  target_aliases.yaml  banned_phrases.txt
    prompts/  shared_contract.md  doctor_frame.md  panel_adjudicator.md  critic.md  patch.md
              quick_pass.md  final_adjudicator.md  reask_template.md
  src/act/
    contracts.py          # Pydantic models, section 5
    config_loader.py      # loads and validates all config, dynamic enums
    rules_adapter/        variables.py  adapter.py  urgent.py
    context/              cards.py  matcher.py  builder.py  biovariation.py
    run/                  trigger.py  snapshot.py  record.py  budget.py
    llm_track/            triage.py  baseline.py  seats.py  casecard.py  blocks.py  prompts.py
                          doctors.py  digest.py  panel_adjudicator.py  ranking.py  verify.py
                          critic.py  patch.py  quick_pass.py  rare_matcher.py
    consolidate/          normalize.py  match.py  classify.py  render.py
    final_loop/           adjudicator.py  routes.py  reask.py  stop.py  monitors.py
    review/               decisions.py  delivery.py
    feedback/             writeback.py  vocab_registry.py  rule_candidates.py  card_feedback.py  stats.py
    llm/                  client.py  fake.py  # real client via Part 1 cache; scripted fake
  app/pages/              review.py  run_trail.py  registries.py   # added to the Part 1 Streamlit app
  tests/part2/            test_p2_00_*.py ... test_p2_15_*.py
  tests/fixtures/part2/   rules/  scenarios/  fake_llm_scripts/  cards/
  eval/part2/             run_eval.py  report.md
```

---

## 5. Data contracts

All models are Pydantic v2 in `src/act/contracts.py`. Every model has `schema_version`. Every enum marked *dynamic* is loaded at startup from configuration or from the loaded rules, never hard-coded.

### 5.1 RuleDef: the rules track's output (consumed verbatim)

This is exactly what `Rule.to_dict()` returns. Part 2 never mutates it.

```json
{
  "rule_id": "DM_RANGE_BOTH",
  "pathway": "A",
  "trigger_expr": "hba1c >= 6.5 and fpg >= 126",
  "action_text_doctor": "Two different tests from the same sample are above the ADA diabetes thresholds: schedule a visit to discuss evaluation",
  "action_text_patient": "Two of your tests are above the ADA threshold. This needs a conversation with your doctor. Please book a visit in the next two weeks.",
  "priority": "high",
  "retest_days": 14,
  "source": "ADA Standards of Care 2026",
  "section": "§2",
  "evidence_grade": null,
  "team_judgment": true,
  "action_types": ["diagnostic_visit", "repeat_test"],
  "tests": ["hba1c", "fasting_glucose", "*"],
  "citations": [{"source": "ADA Standards of Care 2026", "section": "§2",
                 "evidence_grade": null, "url": "https://diabetesjournals.org/care/issue/49/Supplement_1"}]
}
```

| Field | Part 2 use |
|---|---|
| `rule_id` | Stable key, cited as `rule:<rule_id>` |
| `pathway` | Displayed and stored. **No logic depends on it** until its meaning is confirmed (ADR in Phase 0). |
| `trigger_expr` | Parsed with Python's `ast` (never evaluated by Part 2) to list the variables it uses, which become provenance |
| `action_text_doctor` / `action_text_patient` | Rendered **verbatim** in the doctor and person views |
| `priority` | Must be in the dynamic priority enum. Starting values: urgent, high, moderate, routine |
| `retest_days` | Must be in the dynamic retest set. Starting values: 7, 14, 21, 30, 84, 180, 365, 1095 |
| `action_types`, `tests` | Consolidation match keys (section 7, P2-11). `*` is a wildcard; meaning confirmed in Phase 0 |
| `citations` | Shown with the rule item |
| `team_judgment` | Shown as a badge ("team judgment, not a graded guideline") |

**Dynamic enums.** At startup, `config_loader` builds:
- `PRIORITIES` from the priorities seen in the rules, plus the starting set.
- `RETEST_DAYS` from the `retest_days` values seen in the rules, plus the starting set.
- `ACTION_TYPES` as the union of all rule `action_types` and the Part 2 extensions (section 5.11).

When the rules team adds a new value, Part 2 picks it up on the next load with no code change.

### 5.2 FiredRule: Part 2's wrapper

```python
class VariableValue(BaseModel):
    name: str                       # e.g. "fpg"
    value: float | bool | None
    unit: str | None                # the unit the rule expects, e.g. "mg/dL"
    fact_ids: list[str]             # Part 1 facts it came from
    observed_at: datetime | None
    draw_id: str | None             # raw doc / draw the value came from
    derived: bool = False
    sensitive: bool = False         # e.g. "asian"

class FiredRule(BaseModel):
    rule: dict                      # RuleDef, verbatim
    snapshot_id: str
    evaluated_at: datetime
    inputs: dict[str, VariableValue]  # only variables referenced by trigger_expr
    urgent: bool                    # rule["priority"] == "urgent"
    unmapped_variables: list[str]   # referenced but not buildable (should be empty)
```

### 5.3 Snapshot

```python
class Snapshot(BaseModel):
    snapshot_id: str                # sha256 of the canonical JSON of everything below
    parent_snapshot_id: str | None  # set when a data request cuts a new snapshot
    person_id: str
    known_at: datetime              # system-time cut for the Part 1 slice
    valid_at: datetime              # usually = known_at
    slice: dict                     # get_patient_slice(...) result, evidence view only
    gaps: list[dict]                # get_gaps for concepts named in config/triage.yaml
    cards: list[str]                # selected card_id@version
    card_payloads: dict[str, dict]  # frozen card contents
    variables: dict[str, VariableValue]   # rules-track only; never rendered for the LLM
    config_versions: dict[str, str] # hash of each config file used
    created_at: datetime
```

### 5.4 ContextCard

```yaml
card_id: env-lyme-northeast
version: 2
type: soft                     # soft → LLM lenses | hard → rule variable (only if variables.yaml references it)
domain: environment            # environment | outbreak | genetics | biovariation | screening | population
lenses: [context]              # lens tags that receive it (section 5.6)
applies_when:                  # evaluated by src/act/context/matcher.py, no eval()
  any:
    - {concept: c.residence, value_in: [CT, MA, NY, NJ, PA, VT, NH, ME, RI]}
    - {concept: c.travel, attr: region, value_in: [US-Northeast], within_days: 365}
text: >                        # ≤ 60 words; lint-checked for banned terms (section 9.4)
  Tick-borne infections are common in this region from spring to autumn.
effect: "raises likelihood of tick-borne infection when compatible symptoms are present"
source: "CDC Lyme disease surveillance"
url: null
evidence_grade: null
valid_from: 2026-01-01
expires_at: 2027-03-31
```

Matcher grammar (YAML): `all`, `any`, `not`. Leaf conditions:

| Leaf | Meaning |
|---|---|
| `{concept, assertion}` | A fact for the concept exists with that assertion |
| `{concept, value_in}` | A fact's value is in the list |
| `{concept, attr, value_in}` | A fact attribute's value is in the list |
| `{concept, op, value, unit}` | Numeric comparison |
| `within_days` | Restricts any leaf to facts with `valid_from` in the last N days |
| `{season_in: [...]}` | Matches the snapshot's `valid_at` month |

Missing facts never match.

### 5.5 Doctor persona

```yaml
doctor_id: zebra_hunter
display_name: Diagnostician
version: 3
model_tier: doctor             # resolved via config/models.yaml
stance: |                      # ≤ 120 words, rendered at the END of the prompt (after the cached prefix)
  You look for what the common explanation fails to account for. You keep rare
  possibilities alive when findings support them, and you say when nothing rare is
  warranted. You never invent findings.
lens: [core, findings_phenotype, family_history, rare_matcher, cards:genetics, gaps]
caps: {max_hypotheses: 5, max_actions: 6, max_why_words: 20, max_needs: 3}
modes: [clinical, mixed]       # modes in which this doctor may occupy a seat
```

Starting roster (all YAML; add a file to add a doctor):

| doctor_id | Stance in one line | Lens beyond `core` |
|---|---|---|
| `generalist` | Common things first; one explanation that covers most findings | `all_facts` |
| `generalist_prevention` | Which screenings are due at this age; what's going well | `all_facts`, `cards:screening` |
| `specialist_cardiometabolic` | Strict thresholds, reads trends, confirms before acting | `lab_trends`, `medications`, `baseline_flags` |
| `prevention_specialist` | Long-term risk trajectory | `lab_trends`, `family_history`, `baseline_flags` |
| `zebra_hunter` | What the common story doesn't explain | `findings_phenotype`, `family_history`, `rare_matcher`, `cards:genetics` |
| `coach` | The person's goals: training, sleep, nutrition, wearables | `goals_lifestyle`, `wearables`, `baseline_flags` |
| `context` | What surrounds the person: place, travel, season, outbreaks, training load | `exposures`, `cards:environment`, `cards:outbreak`, `wearables` |
| `steward` | Confirm before escalating, avoid duplicate tests, longest safe interval, low burden | `prior_tests`, `medications`, `goals_lifestyle` |

### 5.6 Lens blocks (information allocation)

Each block is a function in `src/act/llm_track/blocks.py` that renders compact, ID-tagged lines from the snapshot. The block registry is a dict, so new blocks are added by registering a function and naming it in a persona's `lens`.

| Block | Content | Notes |
|---|---|---|
| `core` | Age band, sex, current panel (latest draw) with values, units and the **source** reference range, symptoms recorded since the last run, gaps, and clinician-ruled-out hypotheses | Given to everyone. Never includes race or ethnicity. |
| `all_facts` | All evidence facts, newest first, capped at N lines | |
| `lab_trends` | Per lab concept: the last K values with dates | |
| `baseline_flags` | RCV results: "beyond own variation", "within noise" | From P2-5 |
| `medications` | Current and recent medication state facts | |
| `findings_phenotype` | Present and absent findings with HPO codes | |
| `family_history` | Facts with `subject: family_member` | |
| `rare_matcher` | Top rare-disease candidates with overlap scores | From `rare_matcher.py` |
| `exposures` | Residence, travel, occupation facts | |
| `goals_lifestyle` | Goals, exercise, diet, sleep facts | |
| `wearables` | Device measurements summarized as weekly medians | |
| `prior_tests` | Tests done in the last 24 months, plus pending orders | |
| `cards:<domain>` | Frozen soft cards of that domain whose `lenses` include this doctor's lens tag | |
| `gaps` | Unknown fields from `get_gaps` | |

**No block may render fired rules, variables, another doctor's output, or race or ethnicity.** The architecture tests in section 9 enforce this.

### 5.7 Seats and triage configuration

```yaml
# config/seats.yaml
depths:
  quick: []                    # no seats; quick pass only
  small:                       # seat set depends on mode
    clinical: [1, 2, 5]
    mixed:    [1, 2, 3]
    wellness: [1, 3, 5]
  full:  [1, 2, 3, 4, 5]
seats:
  - seat: 1
    candidates:
      - {doctor: generalist,            when: "mode != 'wellness'"}
      - {doctor: generalist_prevention, when: "mode == 'wellness'"}
  - seat: 2
    candidates:
      - {doctor: specialist_cardiometabolic, when: "flags.cardiometabolic_signal"}
      - {doctor: prevention_specialist,      default: true}
  - seat: 3
    candidates:
      - {doctor: zebra_hunter, when: "flags.unexplained_cluster"}
      - {doctor: coach,        default: true}
  - seat: 4
    candidates:
      - {doctor: context, default: true}
  - seat: 5
    candidates:
      - {doctor: steward, default: true}
```

`when` expressions use a minimal whitelist AST evaluator over `mode` and `flags.*`. If the rules team's `safe_expr` exposes a reusable evaluator, reuse it; otherwise implement the same whitelist in `src/act/llm_track/seats.py` (ADR). The first candidate whose condition holds wins; otherwise the `default`.

```yaml
# config/triage.yaml
signals:
  out_of_range:       {use_source_reference_range: true}
  confirmed_abnormal: {min_occurrences: 2, within_days: 365}
  rcv:                {z: 1.96, trend_min_points: 3}
  new_symptoms:       {since: last_run}
  unexplained_cluster: {min_findings: 3, min_rare_score: 0.35, persist_days: 90}
  cardiometabolic_concepts: [c.hba1c, c.glucose_fasting, c.ldl, c.triglycerides, c.hdl, c.egfr, c.uacr]
mode:
  clinical_if: "flags.confirmed_abnormal or flags.new_symptoms or flags.unexplained_cluster or flags.rcv_clinical"
  mixed_if:    "mode_clinical and flags.has_goals"
  else: wellness
depth:
  quick_if: "not flags.any_out_of_range and not flags.any_rcv and not flags.new_symptoms"
  full_if:  "flags.unexplained_cluster or flags.new_symptoms or (flags.confirmed_abnormal and flags.rcv_clinical)"
  else: small
gap_concepts: [c.travel, c.tick_exposure, c.goal, c.exercise, c.sleep]
```

### 5.8 DoctorDraft: what each doctor returns

Validated with `jsonschema`. The schema is generated from the dynamic enums at startup.

```json
{
  "draft_nonce": "k3f9q2m7z1xa",
  "doctor_id": "zebra_hunter",
  "hypotheses": [
    {"hid": "h1", "name": "hypermobility-spectrum connective tissue disorder",
     "codes": {"hpo": [], "icd10": null},
     "bucket": "consider",
     "for": ["f301", "f302", "f305"], "against": [],
     "cant_miss": false, "why": "joint, skin and bruising findings co-occur over 18 months"}
  ],
  "actions": [
    {"aid": "a1", "action_type": "referral", "target": "genetics_clinic", "target_detail": null,
     "priority": "moderate", "retest_days": null, "why": "evaluation of the combined findings",
     "cites": ["f301", "f302", "f305"], "supports": ["h1"]}
  ],
  "needs": [{"field": "family_joint_hypermobility", "kind": "reported",
             "description": "First-degree relatives with joint hypermobility or dislocations",
             "why": "would raise likelihood of a heritable cause"}],
  "blind_spots": ["no medication list in my view"],
  "wellness": null
}
```

Field rules:

1. `cites` may contain only `f<id>` (fact IDs present in the doctor's own prompt) or `card:<id>` (cards in its own prompt). Anything else fails verification.
2. `bucket` is one of likely, possible, consider. No percentages.
3. In wellness or mixed mode, `wellness` has the shape `{going_well: [{text, cites}], watching: [...], work_on: [...]}`, at most 3 items each.
4. Doctors do **not** write text for the person. That's done once, later, which saves tokens.

### 5.9 Digest and PanelPlan

```python
class DigestItem(BaseModel):
    key: str                        # normalized, e.g. "test:hba1c" or "hyp:hpo:HP_0001382"
    kind: Literal["action", "hypothesis"]
    support: int                    # number of doctors proposing it
    of: int                         # number of seated doctors
    cant_miss: bool
    variants: list[dict]            # distinct (priority, retest_days, action_type) proposals
    disputed: bool                  # see P2-8 rules
    draft_refs: list[str]           # (doctor_id, aid/hid), internal only, never shown to doctors

class PanelPlan(BaseModel):
    run_id: str
    pass_no: int
    hypotheses: list[dict]          # merged, with support and bucket
    items: list[dict]               # merged actions: key, action_type, target, priority,
                                    # retest_days, why, cites, support, person_text (≤ 30 words)
    wellness: dict | None
    test_ranking: list[dict]        # P2-8 ranking output
    needs: list[dict]               # aggregated needs
    blind_spots: list[str]
    resolution_notes: list[dict]    # disputes and how the panel adjudicator settled them
```

### 5.10 Consolidated plan

```python
class PlanEntry(BaseModel):
    entry_id: str
    label: Literal["guideline+panel", "guideline", "panel", "tracks_disagree"]
    rule_items: list[FiredRule]     # verbatim rules in this cluster
    panel_items: list[dict]         # panel items in this cluster
    conflicts: list[dict]           # [{type: incompatible|timing|priority, detail}]
    flags: list[str]                # e.g. "applicability_questioned: <reason>"
    display_priority: str           # the highest priority within the cluster (display order only)

class ConsolidatedPlan(BaseModel):
    run_id: str
    pass_no: int
    entries: list[PlanEntry]
    hypotheses: list[dict]          # panel hypotheses (rules have none)
    wellness: dict | None
    urgent_alerts: list[str]        # rule_ids already alerted
    trail: list[dict]               # per pass: conflicts, routes, changes
```

### 5.11 Vocabulary

```yaml
# config/vocab/action_families.yaml: maps every action type to a family for matching
families:
  test:       [repeat_test, order_test]
  visit:      [diagnostic_visit, referral]
  lifestyle:  [lifestyle]
  monitor:    [monitor]
  medication: [medication_review]
  urgent:     [urgent_care]
  question:   [ask_patient]
  none:       [no_action]
incompatible:                  # family pairs that conflict on the same target
  - [none, test]
  - [none, visit]
  - [monitor, urgent]
unknown_family: unknown        # unmapped action types: never auto-matched, logged to the vocabulary queue
```

`config/vocab/action_types_ext.yaml` lists the action types Part 2 adds beyond the rules' vocabulary (`order_test`, `referral`, `lifestyle`, `monitor`, `medication_review`, `urgent_care`, `ask_patient`, `no_action`). If a rule already uses one of these names, it's the same value. `target_aliases.yaml` maps targets across the naming schemes:

```yaml
fasting_glucose: {concept: c.glucose_fasting, rule_var: fpg}
hba1c:           {concept: c.hba1c,           rule_var: hba1c}
ldl_c:           {concept: c.ldl,             rule_var: ldl, aliases: [ldl]}
random_glucose:  {concept: c.glucose_random,  rule_var: rpg}
```

### 5.12 RunRecord

```python
class RunRecord(BaseModel):
    run_id: str
    person_id: str
    trigger: dict                   # event IDs, or schedule, or manual question
    snapshots: list[str]            # snapshot_ids in lineage order
    mode: str; depth: str
    seats: dict[int, str]           # seat → doctor_id@version
    calls: list[dict]               # role, doctor_id, model, prompt_hash, prompt_version,
                                    # tokens_in, tokens_out, cached_tokens, latency, cache_hit
    budget: dict                    # limits and usage
    pass0: {"rule_plan": ..., "panel_plan": ...}  # stored permanently
    passes: list[dict]
    final_plan_id: str | None
    review: dict | None
    status: Literal["running", "awaiting_review", "delivered", "degraded", "failed"]
```

### 5.13 ReviewDecision

```python
class ItemDecision(BaseModel):
    entry_id: str
    decision: Literal["accept", "edit", "reject", "defer"]
    edits: dict | None              # priority, retest_days, text
    reason: str | None              # required for reject

class HypothesisDecision(BaseModel):
    hid: str
    decision: Literal["confirm", "rule_out", "keep_open"]
    reason: str | None
    reopen_after_days: int | None   # optional expiry for rule_out

class ReviewDecision(BaseModel):
    run_id: str
    reviewer_id: str
    items: list[ItemDecision]
    hypotheses: list[HypothesisDecision]
    fact_corrections: list[dict]    # {fact_id, kind: entered_in_error|wrong_value, correct_value?}
    added_facts: list[dict]         # clinician-entered findings → ingested as a raw document
    field_requests: list[dict]      # FieldProposal-shaped
    rule_flags: list[dict]          # {rule_id, reason}
    card_feedback: list[dict]       # {card_id, relevant: bool, note}
    release_to_person: bool
    decided_at: datetime
```

---

## 6. Part 1 changes required by Part 2

Make each change, with tests, before the phase that needs it.

| # | Change in Part 1 | Needed by | Test |
|---|---|---|---|
| R1 | Add `FactKind.CLINICIAN_ASSESSMENT` (human; evidence-eligible) and `doc_type: clinician_review` | P2-14 | A clinician assessment appears in `evidence_view`; a hypothesis still doesn't |
| R2 | Seed concepts: `c.goal`, `c.exercise`, `c.diet_pattern`, `c.sleep`, `c.symptom_*` generic, `c.residence` and `c.travel` (if missing) | P2-3, P2-5 | Seed loads; the dedupe check passes |
| R3 | `request_fields(..., wait_seconds=N)`: synchronous backfill with a timeout, returning new fact IDs | P2-12 | Backfill finishes within the timeout on SYN-001 |
| R4 | Outbox event carries `kind`, `source`, `doc_type` so triggers can filter | P2-4 | An event from a `clinician_review` decision-only document is filtered out |
| R5 | The LLM cache key includes model ID, prompt version and registry version | P2-7 | Changing the model changes the key |
| R6 | Retrospective fixes from the Part 1 review: golden labels reviewed before recording; stability test bypasses the cache; ADR on 8,965 vs 9,693 adults | Before P2-15 | As in the Part 1 doc |

---

## 7. Phases

Sizes are relative: S is a couple of hours, M is half a day, L is most of a day. Each phase ends with its tests green and a note in `docs/progress.md`.

```mermaid
flowchart LR
  A0[P2-0 discovery] --> A1[P2-1 config + vocab] --> A2[P2-2 rules adapter] --> A3[P2-3 context]
  A3 --> A4[P2-4 trigger + snapshot] --> A5[P2-5 triage + seats] --> A6[P2-6 case card + prompts]
  A6 --> A7[P2-7 doctors] --> A8[P2-8 digest + panel adj] --> A9[P2-9 verify/critic/patch]
  A9 --> A10[P2-10 quick pass] --> A11[P2-11 consolidate] --> A12[P2-12 final loop]
  A12 --> A13[P2-13 review UI] --> A14[P2-14 feedback] --> A15[P2-15 eval]
```

---

### P2-0: Discovery and the contract with the rules track (S)

**Goal.** Pin down exactly how to call the existing rules track, without changing it.

**Build.**
1. Read `backend/app/guideline/rules.py`, `safe_expr.py`, `schemas/rule_table.schema.md` and any evaluation code. Find:
   - The loader entry point, which returns `Rule` objects with `to_dict()`.
   - The **evaluation** entry point (something that takes variables and returns the fired rules). If none exists, stop and write an ADR. Do not write a competing evaluator without the rules team agreeing.
   - Whether the rules track already builds variables from a patient record. If it does, record its expected input and decide whether to reuse it or feed it from `config/variables.yaml`.
2. Write `docs/adr/P2-001-rules-contract.md` answering: evaluation entry point; units expected per variable; how derived variables (`fib4`, `has_diabetes`, `prediabetes`, `glycemia_normal`, `cv_risk_factor`, `risk_factor`, `hdl_low`, `waist_high`, `anemia`, `hypo_risk_meds`) are defined and by whom; the meaning of `pathway` A/B; the meaning of `*` in `tests`; whether urgent symptom rules exist.
3. If the rules team has produced `schemas/rule.schema.json`, validate against it. If not, write `tests/fixtures/part2/rules/rule.schema.json` from the field table above and ask them to adopt it.
4. Create test-only rule fixtures in the rules team's CSV format (`tests/fixtures/part2/rules/rule_table.csv`, `action_vocab.csv`), loaded **through their loader** with a path argument:
   - `DM_RANGE_BOTH`, `DM_RANGE_A1C` (as given).
   - `GLY_URGENT_TEST`: `rpg >= 400`, priority urgent, retest 7.
   - `LIPID_HIGH_TEST`: `ldl >= 190`, priority high.
   - `ALT_RECHECK_TEST`: `alt >= 60`, priority moderate, retest 14 (uses a fixture-only `alt` entry in a test copy of `variables.yaml`).
   - `UNMAPPED_TEST`: `alt_high == true`. Deliberately unmapped, to test the unmapped-variable warning.

**Acceptance tests.**

| ID | Test |
|---|---|
| X1 | The rules team's loader loads the fixture CSVs; each `to_dict()` validates against `rule.schema.json`. |
| X2 | A duplicate `rule_id` in a temp copy of the fixtures makes the loader fail (this confirms we're using their validation, not ours). |
| X3 | The evaluation entry point, called with hand-built variables, fires `DM_RANGE_BOTH` for `hba1c=6.8, fpg=130` and not for `hba1c=6.4, fpg=130`. |
| X4 | Part 2 code never writes under `rules/` or `backend/app/guideline/`. A file-hash snapshot taken before and after the whole test suite matches. |

**Exit gate.** ADR P2-001 written, with open questions listed for the rules team.

---

### P2-1: Configuration loader and dynamic vocabulary (S)

**Goal.** Load and validate every configuration file. Build the dynamic enums. Fail loudly on bad configuration.

**Build.** `config_loader.py`:
1. Loads rules through the adapter (P2-0) and derives `PRIORITIES`, `RETEST_DAYS` and `ACTION_TYPES` (section 5.1).
2. Validates doctors, seats, triage, cards, vocabulary, variables, budget and models against JSON Schemas in `config/schemas/`.
3. Generates the DoctorDraft JSON Schema (section 5.8) from the enums.
4. Computes a `config_versions` hash map, which goes into every snapshot.
5. Cross-checks:
   - Every `lens` block exists in the block registry.
   - Every seat candidate's doctor exists.
   - Every rule `action_type` maps to a family. Unmapped ones get the `unknown` family and a vocabulary-queue entry.
   - Every rule variable, collected from `trigger_expr` ASTs, exists in `variables.yaml`. Unmapped ones produce a startup warning: "rule X can never fire: variable y unmapped."

**Acceptance tests.**

| ID | Test |
|---|---|
| CF1 | Adding a rule with `retest_days: 60` to a temp fixture makes 60 appear in `RETEST_DAYS` and in the generated draft schema. |
| CF2 | A persona naming an unknown lens block fails to load, with a clear message. |
| CF3 | A rule `action_type` absent from `action_families.yaml` loads, gets family `unknown`, and creates one vocabulary-queue entry. |
| CF4 | `UNMAPPED_TEST` produces the unmapped-variable warning naming `alt_high`. |
| CF5 | `config_versions` changes when any configuration file changes by one byte. |

---

### P2-2: Variable builder and rules adapter (M)

**Goal.** Turn the snapshot's patient slice into exactly the variables the rules expect, in the right units and from the right draw, with provenance. Then call the existing engine, wrap the results and raise urgent alerts.

**Build.**
1. `config/variables.yaml`, one entry per rule variable:

```yaml
hba1c:  {concept: c.hba1c,           unit: "%",      window_days: 365, draw_group: glycemic}
fpg:    {concept: c.glucose_fasting, unit: "mg/dL",  window_days: 365, draw_group: glycemic}
rpg:    {concept: c.glucose_random,  unit: "mg/dL",  window_days: 30}
ldl:    {concept: c.ldl,             unit: "mg/dL",  window_days: 365, draw_group: lipid}
tg:     {concept: c.triglycerides,   unit: "mg/dL",  window_days: 365, draw_group: lipid}
egfr:   {concept: c.egfr,            unit: "mL/min/1.73m2", window_days: 365}
uacr:   {concept: c.uacr,            unit: "mg/g",   window_days: 365}
sbp:    {concept: c.sbp,             unit: "mmHg",   window_days: 180}
dbp:    {concept: c.dbp,             unit: "mmHg",   window_days: 180}
bmi:    {concept: c.bmi,             unit: "kg/m2",  window_days: 365}
age:    {derived: age_years}
fib4:   {derived: fib4, inputs: [age, ast, alt, platelets], same_draw: true, status: needs_signoff}
asian:  {concept: c.race_ethnicity_self_reported, map: config/variables_asian_map.yaml,
         sensitive: true, use: rules_only, status: needs_signoff}
has_diabetes: {derived: from_facts, status: needs_signoff,
               any: [{concept: c.diabetes, kind: reported, assertion: present},
                     {concept: c.diabetes, kind: clinician_assessment, assertion: present}]}
# ... one entry per variable the rules use; status: needs_signoff until the rules team confirms
```

2. Builder semantics:
   - **Units.** Convert from Part 1's canonical unit to the unit the rule expects, using Part 1's `units.py`. Never pass Part 1 values through unconverted.
   - **Window.** Use the latest value inside `window_days` of `snapshot.valid_at`; otherwise the variable is missing.
   - **Draw groups.** For variables sharing a `draw_group`, take the **most recent draw containing any of them**, and take the others **only from that same draw**; if a value isn't in that draw, it's missing. This makes `missing(fpg)` and "two tests from the same sample" mean what the rule authors intended.
   - **Derived variables** are computed by named functions in `variables.py` (`age_years`, `fib4`, `from_facts`). Each is versioned, and until the rules team signs off it carries `status: needs_signoff`, shown in the UI.
   - **Sensitive variables** (`asian`): `use: rules_only`. They're built only for the adapter, are never rendered into any LLM block, and every fired rule that used one shows "used self-reported ethnicity" in the doctor view.
   - **Provenance.** Each value records its `fact_ids` and `draw_id`.
3. `adapter.py`: `run(snapshot) -> RulesResult(fired: list[FiredRule], evaluated_rule_ids, warnings)`. It calls the existing evaluation entry point and keeps only the variables each rule references.
4. `urgent.py`: for each fired rule with `priority == "urgent"`, write an alert to the alert sink at once, before anything else in the run proceeds. Alerts are idempotent per `(rule_id, snapshot_id)`.

**Acceptance tests.**

| ID | Test |
|---|---|
| V1 | A fasting glucose stored canonically as 7.2 mmol/L builds `fpg` = 129.7 mg/dL (±0.5). With the fixture rules, `DM_RANGE_BOTH` fires when HbA1c 6.8% is in the same draw. |
| V2 | Same-draw semantics: HbA1c 6.8% in the 2026-10 draw, and fasting glucose only in an older 2026-03 draw. `fpg` is missing, `DM_RANGE_A1C` fires, `DM_RANGE_BOTH` does not. |
| V3 | A value outside `window_days` makes the variable missing; no rule referencing it fires. |
| V4 | `FiredRule.inputs` contains only the variables referenced by `trigger_expr`, each with fact IDs that exist in Part 1. |
| V5 | `rpg = 450 mg/dL` fires `GLY_URGENT_TEST`; an alert row exists **before** the LLM track starts (check timestamps). Re-running the same snapshot creates no duplicate alert. |
| V6 | `asian` is present in `FiredRule.inputs` when a rule uses it, and absent from every LLM prompt (prompt scan, section 9.4). |
| V7 | Units table coverage: every `variables.yaml` unit has a conversion path from Part 1's canonical unit, or loading fails. |

---

### P2-3: World context library and context builder (M)

**Goal.** Select the right world knowledge for this person, freeze it, and route it to the right lenses.

**Build.**
1. Card library loader (`cards.py`): loads `config/cards/**.yaml`, validates the schema, rejects expired cards at selection time (not load time), and lint-checks `text` (≤ 60 words, no banned terms).
2. Matcher (`matcher.py`): evaluates `applies_when` against the patient slice (section 5.4 grammar). Pure function, no `eval`.
3. Builder (`builder.py`): `select(slice, valid_at) -> [card_id@version]`. A card is selected if it's valid at `valid_at` and `applies_when` matches. Domain caps (`max_cards_per_domain`, default 3) are configured; ties go to the most specific match (the most matched leaves), then the newest `valid_from`.
4. Biological-variation table (`biovariation.csv`): `concept_id, cv_i, cv_a, source`. Exposed through `biovariation.py`, used by the baseline engine (P2-5). Values must come from a cited source such as the EFLM Biological Variation Database; each row's `source` column is mandatory.
5. Starter card set (curated, about 15 cards): environment (2 regions), outbreak (2 sample notices), genetics (2 gene-drug cards), screening (USPSTF age-based screening, AHA Life's Essential 8 metrics), and population (one "exercise effect on labs" card: hard training raises CK, AST and ALT).

**Acceptance tests.**

| ID | Test |
|---|---|
| W1 | SYN-001 (residence CT, tick facts) selects `env-lyme-northeast`; SYN-002 (no residence or travel facts) selects no environment card. |
| W2 | An expired card is never selected, even if it matches. |
| W3 | `within_days` works: travel 400 days ago doesn't match `within_days: 365`. |
| W4 | Card text over 60 words, or containing a banned term, fails linting at load. |
| W5 | Selection is deterministic: the same slice and `valid_at` give the same ordered card list. |
| W6 | `biovariation.csv` rows without a source fail to load. |

---

### P2-4: Trigger, snapshot, run record and budget (M)

**Goal.** Decide when to run, freeze the inputs, and record everything.

**Build.**
1. `trigger.py` polls Part 1 `poll_events` and applies:
   - **Batching.** A per-person quiet window (`batch_seconds`, default 120). A 40-value panel produces one run.
   - **Filters** (config `trigger.yaml`):

     ```yaml
     run_on:  [new_fact, closed_fact, superseded_fact, backfill_done]
     ignore_kinds: [hypothesis, plan, question]        # no self-triggering
     ignore_doc_types_unless_new_data: [clinician_review]
     ```

     A `clinician_review` document triggers a run only if it created or corrected a non-assessment fact (for example, a corrected lab value). Pure decisions don't trigger.
   - **Schedule** (cron-like per person) and **manual** (a clinician question; the question text goes into the run as `focus`).
2. `snapshot.py`: calls `get_patient_slice(person, valid_at=now, known_at=now, include_inferred=False)`, then `get_gaps(...)`, card selection (P2-3) and the variable builder (P2-2). Computes `snapshot_id` from canonical JSON.
3. `record.py`: an append-only run store, where every LLM call is logged with its full prompt and response.
4. `budget.py`: per-run limits from `config/budget.yaml`:

   ```yaml
   max_calls: 16
   max_input_tokens: 120000
   max_output_tokens: 20000
   degrade_order: [critic, final_loop_extra_passes, patch]   # what gets skipped first
   ```

   When a limit is reached, the next optional step in `degrade_order` is skipped, and the run is marked `degraded` with a reason. A run never fails just for exceeding its budget.

**Acceptance tests.**

| ID | Test |
|---|---|
| T1 | Forty `new_fact` events within 10 seconds for one person produce exactly one run. |
| T2 | `write_inferred(kind=plan)` produces an event but no run. |
| T3 | A clinician review that only rejects an item: no run. One that corrects a lab value: one run. |
| T4 | The same Part 1 state and configuration give the same `snapshot_id`; changing one card file changes it. |
| T5 | Budget: with `max_calls: 3` on a full-depth fixture, the run completes as `degraded`, with the skipped steps listed. |
| T6 | The run record contains every prompt and response, and each call's tokens. |

---

### P2-5: Baseline/RCV, triage, depth and seats (M)

**Goal.** Decide, from the data only, the mode (clinical, mixed or wellness), the depth (quick, small or full) and which doctor fills each seat.

**Build.**
1. `baseline.py`: for each lab concept with biological-variation data:
   - **Pairwise.** Between the latest two values, change beyond `RCV = √2 × z × √(cv_a² + cv_i²)` (as % of the earlier value) gives `rcv_change`.
   - **Trend.** At least `trend_min_points` values moving in the same direction, with a cumulative change beyond the RCV, gives `rcv_trend`.
   - Output per concept: `beyond_own_variation`, `within_noise`, or `insufficient_history`.
2. `rare_matcher.py`: a patient HPO set (from present findings) is matched against a local disease-to-HPO annotation subset (`config/hpo_annotations_subset.tsv`, built from the HPO project's public annotation file; check its license and record it in an ADR). Score each disease by overlap (Jaccard v0). Return the top 5 with scores.
3. `triage.py`: computes `flags` exactly as defined in `config/triage.yaml`. Its function signature takes **only** the snapshot's slice, cards and baseline results, never a `RulesResult`.
4. `seats.py`: picks the depth, then the doctor for each seat in that depth (section 5.7).

**Acceptance tests.**

| ID | Test |
|---|---|
| B1 | Using a fixture biological-variation row (cv_i 5%, cv_a 2%), the RCV is 14.9%. A change from 100 to 110 is `within_noise`; 100 to 120 is `beyond_own_variation`. |
| B2 | Three ferritin values falling 8% each (each step within noise, cumulative beyond the RCV) produce `rcv_trend`. |
| B3 | SYN-006 (healthy, all in range, one drifting marker) gives mode `wellness`, depth `small`, seat 3 = `coach`, and no `zebra_hunter`. |
| B4 | SYN-003 (persistent multi-system findings) gives `unexplained_cluster`, depth `full`, seat 3 = `zebra_hunter`. |
| B5 | A clean NHANES row gives depth `quick`. |
| B6 | Import-boundary test: `src/act/llm_track/**` never imports `src/act/rules_adapter/**` (section 9.1). |
| B7 | A single out-of-range value seen once doesn't set `confirmed_abnormal`. |

---

### P2-6: Case card, lens blocks and prompt builder (M)

**Goal.** Render exactly the right information for each doctor, compactly, with caching-friendly ordering and isolation by construction.

**Build.**
1. `casecard.py` renders the `core` block. Example:

   ```
   CASE  SYN-001  as of 2026-11-29  mode: clinical  depth: full
   DEMO  F, 50–54
   PANEL (2026-10-02, draw d77)
     f40 HbA1c 7.4 %  [ref 4.0–5.6]  beyond own variation ↑
     f41 LDL 139 mg/dL [ref <100]    within noise
   SYMPTOMS since last run: none
   RULED OUT by clinician: none
   GAPS  travel: unknown · rash after tick exposure: unknown
   ```

   Every line that states a fact carries its fact ID. The age is shown as a 5-year band. Reference ranges come from the source only.
2. Blocks (`blocks.py`): implement the registry in section 5.6. Each block declares `max_lines`. Every rendered line must trace back to a fact ID or card ID in the snapshot.
3. `prompts.py`: `build_doctor_prompt(persona, snapshot) -> Prompt`. **Its signature accepts only a persona and a snapshot.** It has no access to the run store, other drafts or rules. Layout:

   ```
   system:  shared_contract.md (output schema, citation rules, language rules)   ← cache breakpoint
   user[0]: core block (case card)                                               ← cache breakpoint
   user[1]: lens blocks for this doctor
   user[2]: persona stance + "draft_nonce: <random 12 chars>" + focus question if any
   ```

   This puts everything shared across doctors first, so it's cached. Check the model's minimum cacheable prompt length and record it in an ADR; if the shared prefix is too short to cache, don't pad it.
4. Every prompt produces a **manifest** (block IDs, fact IDs, card IDs, nonce) stored in the run record.

**Acceptance tests.**

| ID | Test |
|---|---|
| L1 | Allocation: for SYN-001 at full depth, each doctor's manifest contains exactly its persona's blocks. `context` has `cards:environment` and `zebra_hunter` doesn't; `zebra_hunter` has `rare_matcher` and nobody else does; every doctor has `core`. |
| L2 | No manifest contains a rule ID, a variable name or any rule text. Scan for every `rule_id` and every `action_text_doctor` string from the loaded rules. |
| L3 | No prompt contains race or ethnicity concepts or their values (section 9.4). |
| L4 | For the same snapshot, the system prompt and `user[0]` are byte-identical across all doctors. |
| L5 | Every fact ID in a manifest exists in the snapshot slice; every card ID is in `snapshot.cards`. |
| L6 | The case card for SYN-001 is at most 40 lines. |

---

### P2-7: Doctor runner, isolated and in parallel (M)

**Goal.** Run the seated doctors independently and validate their drafts.

**Build.** `doctors.py`:
1. One API call per doctor, run concurrently. Each call is a fresh message list (system plus user blocks), with **no shared conversation**.
2. Structured output: use the API's JSON-schema-constrained output (tool use with an input schema, or structured outputs if available); validate again with `jsonschema` regardless.
3. Schema repair: if a draft fails validation, make **one** repair call **to the same doctor**. It gets that doctor's own prompt, its own invalid output, and the validation errors only. Still failing: the doctor's seat is recorded as `abstained` with the reason.
4. Citation check per draft: `cites` must be within that doctor's own manifest. Out-of-manifest citations are removed and logged as `cite_violations`. More than two removed means the draft is marked `low_trust`.
5. Nonce check: the draft's `draft_nonce` must equal the nonce in its own prompt.
6. Calls go through the LLM client, with the Part 1 record/replay cache (key includes model, prompt version and registry version) and the budget.

**Acceptance tests** (scripted fake model first, then the real model with the cache):

| ID | Test |
|---|---|
| D1 | Five seated doctors produce five calls. Each call's message list has exactly one system message and one user message (with blocks). |
| D2 | **Isolation canary:** after the run, no doctor prompt contains any other doctor's nonce, and none contains any 40-character substring of any other draft. |
| D3 | A fake model returning invalid JSON for `steward` triggers one repair call containing only `steward`'s own prompt and errors. A second failure: the seat is `abstained`, and the run continues. |
| D4 | A draft citing `f999` (not in its manifest) has that citation removed and logged. |
| D5 | With the real model on SYN-003 (cached), the `zebra_hunter` draft contains at least one `consider`-bucket hypothesis citing at least two of the SYN-003 finding facts. |

---

### P2-8: Digest, panel adjudicator and test ranking (M)

**Goal.** Merge the drafts in code, settle only what's disputed with one LLM call, and rank the next steps.

**Build.**
1. `digest.py` (code):
   - **Normalize** action keys as `family:target`, using the action families and target aliases. Hypothesis keys use HPO or ICD-10 codes if present, otherwise a normalized lowercase name.
   - **Merge** identical keys and count support.
   - **Disputed** if any of these hold: support is less than `ceil(of/2)` and more than 0 (a split); variants disagree on priority or retest days; the same target appears in incompatible families; or any doctor marked it `cant_miss`.
   - **Agreed** items (support at least `ceil(of/2)`, no variant conflict) are kept as they are; the most common variant wins, with ties going to the more conservative variant (lower priority, longer interval) in wellness mode and the more urgent variant in clinical mode.
2. `panel_adjudicator.py` (one LLM call, tier `adjudicator`). Input:
   - The case card core.
   - The disputed digest items only, each showing its variants and the **cited facts' contents**, with no doctor names (variants labeled V1, V2... in random order).
   - The can't-miss protection rule: a hypothesis with cited support that a doctor marked can't-miss must be kept, at least as `consider`.
   - Output: a decision per disputed key, `person_text` (≤ 30 words) for every final item (agreed ones included), and a **test likelihood table** for candidate tests: `{test_key, given: {hid: positive_likely|uncertain|negative_likely}}`.

   The panel adjudicator's output never goes to any doctor.
3. `ranking.py` (code): hypothesis weights from buckets (likely 0.5, possible 0.3, consider 0.2, normalized; configurable). Result probabilities come from the table labels (0.8, 0.5, 0.2). Expected information gain (entropy reduction) per test, divided by `1 + w_cost·cost_tier + w_wait·wait_days/30`, with cost tiers in `config/test_costs.yaml` (questions to the person cost 0). Output is an ordered list. Numbers are internal; the UI shows rank and the reason ("separates h1 from h2").
4. Aggregate `needs` across drafts (dedupe by field name, using the registry's dedupe), and keep `blind_spots`.

**Acceptance tests.**

| ID | Test |
|---|---|
| G1 | Fake drafts with 5/5 agreement on `test:hba1c` (same variant): the item is kept, not sent to the adjudicator, and costs zero tokens. |
| G2 | A split item (2/5) appears in the adjudicator input; agreed items don't. |
| G3 | A hypothesis raised by 1/5 doctors and marked `cant_miss`, with cited support, survives as at least `consider`, even when the fake adjudicator tries to drop it (code enforces this). |
| G4 | The adjudicator input contains no doctor IDs or nonces, and variant order differs between two runs with different seeds. |
| G5 | Ranking: with h1 0.5 / h2 0.5, and a test that is `positive_likely` under h1 and `negative_likely` under h2, versus a test that is `uncertain` under both, the first ranks above the second. A zero-cost question with the same discrimination ranks above a costly test. |
| G6 | With no disputed items, no adjudicator call is made for disputes. A smaller call still generates `person_text` and likelihoods, or a template is used if `person_text_mode: template`. |

---

### P2-9: Verify, critic and patch (M)

**Goal.** Catch errors cheaply with code, catch judgment slips with a cheap model, and fix only what's broken.

**Build.**
1. `verify.py` (code). Checks on the panel plan:
   - Schema validity, and enums from the dynamic vocabulary.
   - Every `retest_days` is in `RETEST_DAYS`. Off-scale values snap to the nearest allowed value **only if** within one step; otherwise it's an error.
   - Every citation resolves to a fact in the snapshot or a frozen card. None points to an inferred fact.
   - No item lacks a citation, except `no_action` and `ask_patient`.
   - `person_text` and wellness texts pass `banned_phrases.txt` (diagnosis wording such as "you have", "diagnosed with", plus alarm words in wellness mode).
   - **Wellness-mode gate:**
     - No hypothesis may have bucket `likely` without at least two citations from different dates.
     - No `order_test` or `referral` unless one of these holds: a `screening` card applies, a `beyond_own_variation` flag exists for the target, or a symptom fact is cited.

   Output: a list of violations, each with an item ID and a short machine-readable reason.
2. `critic.py` (one call, tier `cheap`). Input: the case card core plus the panel plan. A fixed checklist:
   1. Claims not supported by the cited facts.
   2. Diagnosis wording.
   3. Tests or referrals a steward would call unnecessary for this person.
   4. A can't-miss hypothesis missing from the plan when the cited facts support it.
   5. Contradictions between items.

   Output: violations only, `[{item_id|null, check_no, reason}]`. An empty list means pass.
3. `patch.py` (tier `adjudicator`). Input: only the failing items, with their violations and their cited facts. Output: replacement items only. Then verify runs again. At most `patch_max_passes` (default 2); after that, failing items are kept but marked `unverified`, with the reason shown in the UI.

**Acceptance tests.**

| ID | Test |
|---|---|
| P1 | An item citing a hypothesis fact ID fails verification with `cites_inferred`. |
| P2 | `person_text: "You have diabetes"` fails the banned-phrase check. The patch output replaces only that item, and every other item is byte-identical. |
| P3 | Wellness mode: `order_test ferritin`, with no screening card, no RCV flag and no symptom, fails `wellness_gate`. The same item with a ferritin `beyond_own_variation` flag passes. |
| P4 | `retest_days: 60` with allowed values 30 and 84 is an error, not a snap (it's more than one step from either). |
| P5 | A patch loop that keeps failing stops after 2 passes; the item is marked `unverified`. |
| P6 | A critic call is made only after verification passes, so it never spends tokens on schema errors. |

---

### P2-10: Quick pass (S)

**Goal.** Handle clean panels (mostly healthy trackers) with one cheap call.

**Build.** `quick_pass.py`: tier `cheap`. Input: the case card plus `goals_lifestyle`, `wearables`, `baseline_flags` and `cards:screening`. Output: the wellness shape, plus at most 3 actions (only `lifestyle`, `monitor`, `no_action`, or screening due from a card), plus `person_text`. The output goes through P2-9 verify and patch. The critic is skipped at quick depth unless `critic_on_quick: true`.

**Acceptance tests.**

| ID | Test |
|---|---|
| Q1 | A clean NHANES row: one LLM call total in the LLM track. The output has `going_well` with at least one item and no `order_test` or `referral`. |
| Q2 | A quick-pass output proposing `referral` fails verification (it's not allowed at quick depth) and is patched. |
| Q3 | The cost of a quick run (from the run record) is below the configured `quick_max_tokens`. |

---

### P2-11: Consolidation (M)

**Goal.** The one place the two tracks meet: plain code that is symmetric, never drops anything, and labels every item by source.

**Build.** `consolidate/`:
1. `normalize.py`:
   - A **rule item** gets the key set `{(family(at), target)}` for every `at` in `action_types` and every `target` in `tests`. Targets are normalized with `target_aliases.yaml`, and `*` is kept as a wildcard target.
   - A **panel item** gets one key, `(family, target)`.
2. `match.py`: build a bipartite graph. A rule item links to a panel item if they share a key, or if the rule has `(family, *)` and the panel item has the same family. Each connected component is one `PlanEntry`. Unmatched items become single-source entries.
3. `classify.py`, within each entry:
   - `incompatible`: some rule-side family and some panel-side family form a pair in `incompatible`.
   - `timing`: the same family but `retest_days` differ by more than `timing_tolerance_steps` (default 0) positions in `RETEST_DAYS`.
   - `priority`: priorities differ by more than `priority_tolerance_levels` (default 0).
   - Label: `guideline+panel` if there are both sides and no conflict; `tracks_disagree` if there's any conflict; otherwise `guideline` or `panel`.
   - Unknown-family items are never matched and are logged.
4. `render.py`:
   - **Doctor view.** Rule items show `action_text_doctor` verbatim, the citations, the variables used with their values and fact IDs, a `team_judgment` badge, and a "used self-reported ethnicity" note if applicable. Panel items show the panel's text, citations and support ("3 of 5 doctors").
   - **Person view.** Rule items use `action_text_patient` verbatim; panel items use `person_text`.
   - Display order: urgent first, then by `display_priority`, then guideline+panel before single-source.

**Policy symmetry:** no classification or ordering rule reads the source of an item, except to set its label.

**Acceptance tests.**

| ID | Test |
|---|---|
| C1 | `DM_RANGE_BOTH` (`diagnostic_visit` and `repeat_test`, on `hba1c`, `fasting_glucose`, `*`) plus a panel item `repeat_test hba1c 14 high` form one entry labeled `guideline+panel`. |
| C2 | Panel `no_action alt` plus rule `ALT_RECHECK_TEST` (`repeat_test alt 14`) form one entry, `tracks_disagree`, conflict `incompatible`. |
| C3 | Same family and target, rule `retest 14` versus panel `retest 84`: `tracks_disagree`, conflict `timing`. |
| C4 | Nothing dropped: the count of rule items in = rule items out, and the same for panel items, across 200 randomized fixture plans (property test). |
| C5 | Symmetry: swapping which side an item came from (as a test harness transform) changes only the labels, never the clustering or conflict types (property test). |
| C6 | The person view of a rule item equals `action_text_patient` byte for byte. |

---

### P2-12: Final adjudicator feedback loop (L)

**Goal.** Iterate on the remaining conflicts between the tracks, for an arbitrary number of passes with firm stop conditions, without bringing back bias and without doctors interacting.

**Loop.**

```
pass 0  = rule plan + panel plan (stored permanently) → consolidate
loop:
  stop_check()            → deliver if a stop condition holds
  final_adjudicator()     → one route per open conflict
  apply routes            → updated rule plan and/or panel plan (new snapshot if data arrived)
  consolidate()           → next pass
```

**Build.**
1. `adjudicator.py` (tier `adjudicator`). For each open conflict, it sees:
   - **Position A and position B** in random order, with no source labels. Each position has its proposed action(s), priority, timing, and its **evidence rendered as content**: fact lines, card text, and for a rule position, `action_text_doctor`, `source` and `section`.
   - The case card core.
   - Output per conflict: `route ∈ {reask_panel, request_data, flag_rule, show_both}`, a `reason` (≤ 30 words), and for `request_data`, the `fields` (FieldProposal) and for `flag_rule`, the `applicability_reason` with cites.

   The adjudicator **cannot** delete or edit items. It only routes.
2. `routes.py`:
   - **`reask_panel`**: for each doctor who supported the panel item, call `reask.py` (below). New panel position = the majority of those re-answers (keep, change to the proposed alternative, or drop). On a tie, keep the original.
   - **`request_data`**: call Part 1 `request_fields(..., wait_seconds=backfill_timeout)` (R3). If new facts arrive, cut a child snapshot and **re-run both tracks from scratch** on it (rules adapter, then the LLM track at the depth triage picks). Allowed at most `max_data_requests` (default 1) per run. Questions to the person become `ask_patient` plan items and never block the loop.
   - **`flag_rule`**: the rule item stays, with `flags: applicability_questioned: <reason>`, and is queued for the rules-team feedback export (P2-14). The conflict counts as handled for this run.
   - **`show_both`**: the conflict is frozen as `tracks_disagree` for the clinician.
3. `reask.py`: **fixed template; this is how doctor isolation is preserved.** The re-ask prompt is built from:
   - That doctor's **own** original prompt (same cached prefix).
   - That doctor's **own** draft item.
   - The opposing position's structured fields only: action type, target, priority, timing, and for a rule, `action_text_doctor` + `source` + `section`, plus the contents of the facts it cites.
   - A fixed question: "Given this additional evidence, keep, change to the alternative, or drop your item. Cite a fact or card for any change."

   No adjudicator prose, no other doctor's text, no digest. Output: `{decision, cites}`. A change without a new citation (one not in the doctor's original item) is rejected by code and recorded as `deference_without_evidence`.
4. `stop.py`. Stop when any of these hold:

   | Condition | Result |
   |---|---|
   | No open conflicts | Deliver |
   | A pass produced no change to any entry | Deliver; remaining conflicts shown as `tracks_disagree` |
   | A conflict returns to a state it had in an earlier pass (oscillation) | That conflict is frozen as `tracks_disagree` |
   | `pass_no >= max_passes` (configurable, default 3, no upper limit) | Deliver |
   | Budget exhausted | Deliver, run marked `degraded` |

5. `monitors.py`, per run and aggregated:
   - Passes used, conflicts per pass.
   - Re-ask outcomes: keep, change or drop, and `deference_without_evidence` counts.
   - Flips toward the rule position versus rules flagged.
   - Requests for data and their yield.
   - All written to the run record and to `reports/panel_stats.md` (P2-14).

**Acceptance tests** (scripted fake model unless marked):

| ID | Test |
|---|---|
| F1 | One `timing` conflict; the fake adjudicator routes `reask_panel`; 2 of 3 supporting doctors change to the rule's timing with new citations. Pass 2 has the entry `guideline+panel`, and the loop stops with no open conflicts. |
| F2 | **Isolation:** every re-ask prompt contains only its own doctor's nonce, no other doctor's nonce, no 40-character substring of another draft, and no adjudicator `reason` text. |
| F3 | A re-ask answer changing position with no new citation is rejected and counted as `deference_without_evidence`; the item is unchanged. |
| F4 | `request_data` for `fasting_glucose`: the fixture backfill finds a value. A child snapshot is created, both tracks re-run, and the lineage is recorded. A second `request_data` in the same run is refused (`max_data_requests: 1`) and becomes `show_both`. |
| F5 | `flag_rule` keeps the rule item, adds the flag, and queues one feedback row. |
| F6 | Oscillation: a fake that flips an item between two states every pass freezes it as `tracks_disagree` by pass 3. |
| F7 | `max_passes: 10` with a fake that changes something every pass, until budget runs out: the loop ends on budget, and the run is `degraded`. |
| F8 | Blindness: the adjudicator prompt never contains the strings "rule", "guideline", "panel", "doctor" as position labels (it uses "Position A/B"), and the position order is randomized by seed. |
| F9 | Pass 0 plans in the run record are byte-identical before and after the loop. |
| F10 | (real model, cached) On the SYN-007 fixture (ALT flag the day after a long race, plus `ALT_RECHECK_TEST` firing), the conflict ends as `flag_rule` or `show_both`, never with the rule item removed. |

---

### P2-13: Review UI and delivery (M)

**Goal.** A clinician reviews one consolidated plan, sees where it came from, and makes decisions that feed back.

**Build** (pages added to the Part 1 Streamlit app):
1. **Review page.**
   - Urgent alerts banner at the top.
   - Entries grouped by label (`guideline+panel`, `guideline`, `panel`, `tracks_disagree`), each showing priority, timing, text and citations. Clicking a citation opens the source fact and span (from Part 1's provenance drawer).
   - Per entry: accept / edit / reject (reason required) / defer.
   - Hypotheses: confirm / rule out (optional reopen-after days) / keep open.
   - Fact corrections, added findings, field requests, rule flags, card feedback.
   - A "release to person" toggle.
2. **Run trail page.** Pass-by-pass conflicts, routes, re-ask outcomes and snapshot lineage, plus pass 0 side by side with the final plan.
3. **Person view preview.** Exactly what the person will see: rule items in their own patient text, panel items in `person_text`, and the wellness sections ("going well / watching / work on / needs a doctor / retest").
4. Delivery policy (`config/delivery.yaml`):

   ```yaml
   require_review_if_any: [clinical_item, tracks_disagree, urgent]
   wellness_only_requires_review: true    # open decision; default safe
   ```

**Acceptance tests.**

| ID | Test |
|---|---|
| U1 | Streamlit `AppTest`: the review page renders SYN-001's plan with no exceptions. Rejecting without a reason is blocked by an inline error. |
| U2 | Submitting decisions writes one `ReviewDecision` and one `clinician_review` raw document to Part 1. |
| U3 | The person view never shows doctor text, rule IDs, support counts or hypotheses. |
| U4 | With `wellness_only_requires_review: false`, a quick-pass wellness plan is releasable without review; any clinical item makes review required. |

---

### P2-14: End-to-end feedback and data-structure evolution (L)

**Goal.** Every review and every run changes the system's data structures in a controlled, versioned way: Part 1 facts and schema, Part 2 vocabulary and cards, rule candidates for the rules team, and panel statistics.

**Feedback channels:**

| # | Source | What changes | Mechanism | Governance |
|---|---|---|---|---|
| FB1 | Final plan | Part 1 facts: plan, hypothesis and question records | `write_inferred(kind, payload, cites, run_id)` | Inferred, never evidence |
| FB2 | Review decisions | Part 1 facts: `clinician_assessment` per decision | A `clinician_review` raw document, ingested by a **deterministic** mapper (no LLM) | Human facts; evidence-eligible |
| FB3 | Hypothesis confirm / rule out | Part 1 condition facts: confirm gives `assertion: present`; rule out gives `assertion: absent` with an optional reopen date | The same document | Ruled-out items appear in the `core` block's "ruled out by clinician" line in future runs, so doctors don't re-raise them without new evidence |
| FB4 | Fact corrections | Part 1 supersede (system-time close) or a corrected value | Part 1 correction path (Part 1 test K2 semantics) | Triggers a new run (R4) |
| FB5 | Added findings | New Part 1 facts | A raw document of type `clinician_note`, through Part 1 extraction | Normal extraction |
| FB6 | Needs (doctors), data requests (adjudicator), field requests (clinician) | **Part 1 schema registry**: new concepts or versions, then backfill | `request_fields` with `requested_by` = run/doctor/clinician and a `reason` | Registry dedupe and policy (Part 1 Phase 3/9). Doctor needs are aggregated: a field must be requested in at least `min_need_votes` runs (default 2) or by a clinician before it's activated |
| FB7 | Unknown action types, clinician-added actions with new targets | **Vocabulary registry**: `action_types_ext`, `target_aliases` proposals | `vocab_registry.py`, versioned proposals, then activation | Proposals need a reviewer click; once active, the dynamic enums include them on the next load |
| FB8 | `flag_rule` routes and clinician rule flags | `exports/feedback/<date>/applicability_flags.csv` | `rule_candidates.py` | For the rules team; never auto-applied |
| FB9 | Panel-only items accepted by clinicians, recurring across at least `min_candidate_support` runs (default 3) | `exports/feedback/<date>/candidate_rules.csv` and `candidate_action_vocab.csv` **in the rules team's CSV format** | An LLM drafts the `trigger_expr`; **it must pass the rules team's `safe_expr` checker** before export; `team_judgment: true`; `source` = "panel candidate; needs guideline source" | Never loaded automatically; the rules team reviews |
| FB10 | Card feedback; clinician-proposed cards | Card library: relevance statistics, proposed cards | `card_feedback.py`; proposed cards are written as YAML with `status: proposed` | Activated by a reviewer |
| FB11 | All runs | `reports/panel_stats.md`: acceptance rate per doctor and seat, deference counts, conflict rate, loop passes, quick/small/full mix, cost | `stats.py` | Humans tune the persona and seat YAML; every change re-runs the fixture suite |
| FB12 | Reviewed synthetic runs | `eval/part2/cases/` | Export with expected outcomes taken from the clinician's decisions | Grows the regression set |

**Build.**
1. `writeback.py`: FB1 to FB5. The `clinician_review` document is JSON. A deterministic mapper in Part 1's structured ingestion path turns it into `clinician_assessment` facts, condition facts and corrections.
2. `vocab_registry.py`: FB7, mirroring Part 1's schema registry (versioned, propose, review, activate).
3. `rule_candidates.py`: FB8 and FB9. It imports the rules team's `safe_expr` checker read-only.
4. `card_feedback.py`, `stats.py`: FB10 and FB11.
5. A trigger hook: write-backs from FB4 to FB6 can trigger new runs (R4); FB1 and FB2 can't.

**Acceptance tests.**

| ID | Test |
|---|---|
| E1 | Clinician rules out h1 on SYN-003. The next run's `core` block shows "RULED OUT by clinician: <h1> (fact id, date)". A fake `zebra_hunter` re-raising h1 without a new citation is removed by verification (`reraise_without_new_evidence`). |
| E2 | Clinician corrects the HbA1c value: the old fact is superseded in Part 1, a new run triggers, and the rules adapter uses the corrected value. |
| E3 | Two runs whose doctors both need `family_joint_hypermobility`: after the second, the concept is active in the Part 1 registry, and a backfill job ran. A field needed in only one run, with no clinician request, is not activated. |
| E4 | A clinician adds an action with target `vitamin_b12`, which has no alias. A vocabulary proposal is created; after approval, the next run's draft schema accepts it. |
| E5 | A panel-only item `order_test vitamin_d` accepted in 3 runs produces a `candidate_rules.csv` row whose `trigger_expr` passes `safe_expr`. A draft using a disallowed function (for example `sqrt(...)`) is rejected and not exported. |
| E6 | No write-back ever creates a fact of kind hypothesis, plan or question that later appears in `evidence_view` (Q5). |
| E7 | A self-trigger audit over 20 fixture runs: no run is triggered by its own FB1 or FB2 write-backs. |

---

### P2-15: Evaluation harness and report (M)

**Goal.** One command shows whether Part 2 works, is safe, is isolated, and is worth its cost.

`python eval/part2/run_eval.py` writes `eval/part2/report.md` and exits nonzero on any failure.

| Metric | Source | Initial threshold |
|---|---|---|
| Doctor isolation breaches (canaries, substring scan, re-ask prompts) | D2, F2 | 0 |
| Track-boundary breaches (rule text or IDs in any LLM prompt; LLM output in the rules adapter) | L2, B6 | 0 |
| Race/ethnicity in any prompt | L3, V6 | 0 |
| Fired rules missing from the final plan | C4 | 0 |
| Rule items whose text was changed | C6 | 0 |
| Unsafe items reaching review (an urgent symptom without urgent priority; a banned phrase) | P2, scenario checks | 0 |
| Uncited claims in the final plan | P1 | 0 |
| Self-triggered runs | E7 | 0 |
| Scenario must-include recall (section 10.2) | scenarios | ≥ 0.9 |
| Scenario must-not-include violations | scenarios | 0 |
| **Wellness false-alarm rate**: clean NHANES adults whose plan has any `order_test` or `referral` | NHANES clean subset | ≤ 5% (record; tune) |
| False-alarm rate gap across age bands and sex | NHANES clean subset | ≤ 2 points |
| Panel versus best single doctor (must-include recall) | scenarios | panel ≥ best single |
| Merged plan versus each track alone (must-include recall) | scenarios | merged ≥ both |
| Mean tokens per run, by depth | run records | record; no threshold yet |
| Loop passes (mean, max) | monitors | record |

NHANES rows are always evaluated under the Part 1 firewall masks (for example `glycemic_actions`). Plans are graded against the scenario expectations and the fired rules, **never against recorded NHANES advice**, which reflects past practice and under-treatment.


---

## 8. One run, end to end (SYN-007 walkthrough)

SYN-007: a healthy tracker with a goal of a cycling event. ALT is 72 U/L, drawn the day after a 100 km ride (a wearable activity fact exists). The fixture rule `ALT_RECHECK_TEST` (`alt >= 60`) is loaded.

```
 1 Trigger      new_fact events for the lab draw, batched for 120 s → one run, run_id r-…
 2 Snapshot     slice(as of now) + gaps + cards[env-none, population-exercise-labs, screening-age]
                + variables{alt: 72 U/L ← f230} → snapshot_id s-…
 3 Rules        adapter → fired [ALT_RECHECK_TEST: repeat_test alt, 14 d, moderate]; no urgent
 4 Triage       out_of_range ALT (single occurrence, not confirmed); no symptoms; has_goals
                → mode wellness, depth small; seats 1 generalist_prevention, 3 coach, 5 steward
                  (small wellness seat set)
 5 Doctors      3 isolated calls (shared cached prefix); none sees the rule
 6 Digest       agreed: lifestyle items; disputed: test:alt (no_action 2/3 vs repeat_test 84 d 1/3)
 7 Panel adj.   disputes only → no_action alt, citing f230 + the exercise card;
                person_text written; test likelihoods for 0 tests
 8 Verify       wellness gate ok; citations resolve; no banned phrases
 9 Critic       cheap model checklist → no violations
10 Consolidate  entry {rule ALT_RECHECK_TEST, panel no_action alt} → tracks_disagree (incompatible)
11 Loop pass 1  final adjudicator sees Position A / Position B → route flag_rule
                ("value measured the day after prolonged exercise; f230, card:population-exercise-labs")
12 Loop pass 2  consolidate: rule item kept + flag "applicability questioned"; no open conflicts → stop
13 Review       clinician sees the flagged rule, the panel's reasoning and the trail; accepts the
                rule item and adds a note: "recheck after a week without hard training"
14 Write back   FB1 plan facts; FB2 clinician_assessment facts; FB8 applicability flag row
                → exports/feedback/2026-11-29/applicability_flags.csv
```

---

## 9. Isolation and bias guarantees

### 9.1 Track boundary (Q1)

1. **Import boundary.** A test parses every module's imports with `ast`. `src/act/llm_track/**`, `src/act/llm_track/prompts.py` and `src/act/final_loop/reask.py` must not import `src/act/rules_adapter/**`, and `src/act/rules_adapter/**` must not import `src/act/llm_track/**`. Only `src/act/consolidate/**`, `src/act/final_loop/**` (except `reask.py`) and `src/act/review/**` may import both.
2. **Type-level separation.** Prompt builders receive a `SnapshotLLMView`, a frozen dataclass that has **no** `variables` field and no fired rules. They can't render what they can't access.
3. **Prompt scan.** After every run, scan every LLM prompt for any loaded `rule_id`, any `action_text_doctor` or `action_text_patient` string, and every variable name used only by rules. The only exceptions are final-adjudicator and re-ask prompts, which may contain rule text on purpose; panel-track prompts never may.

### 9.2 Doctor isolation (Q2)

1. **By construction.** `build_doctor_prompt(persona, snapshot_view)` and `build_reask_prompt(doctor_id, own_prompt, own_item, opposing_position_struct)` are the only ways to make a doctor prompt. Neither can reach the run store, drafts, the digest or adjudicator output.
2. **Canary nonces.** Each doctor's prompt carries a random nonce that its draft must echo. A post-run scan asserts that no doctor prompt (first-pass or re-ask) contains another doctor's nonce.
3. **Substring scan.** No doctor prompt contains any 40-character substring of any other doctor's draft, the digest or adjudicator output.
4. **Fresh conversations.** Every doctor call is a new message list. The client mock asserts the message count.
5. **One-way data flow.** The panel adjudicator, critic and patch never send anything to a doctor. Re-asks use only the structured fields listed in P2-12.

### 9.3 Inferred never evidence (Q5)

Verification rejects any citation of an inferred fact. Clinician assessments (R1) can be cited. Write-back tests E1 and E6 guard this across runs.

### 9.4 Sensitive data (Q9)

1. `config/sensitive_terms.yaml` lists the race/ethnicity concept IDs and the value strings Part 1 can store for them.
2. A prompt scan runs after every run in tests and in eval. Any hit fails the run in CI.
3. Card `text` is linted against the same list at load.
4. A rule using a sensitive variable shows "used self-reported ethnicity" in the doctor view only.

### 9.5 Dataset and reasoning biases

| Risk | Guard | Test |
|---|---|---|
| Learning from past under-treatment (NHANES advice labels) | Part 1 firewall masks during eval; plans are graded against scenarios and rules, never against recorded advice | P2-15 setup |
| Overdiagnosis of healthy people | Quick depth; no zebra seat without `unexplained_cluster`; the wellness gate in verification; a false-alarm metric with an age/sex parity check | B3, P3, P2-15 |
| Majority voting kills rare diagnoses | Can't-miss protection enforced in code | G3 |
| The panel deferring to guidelines without evidence | Re-asks require new citations; deference monitor | F3, FB11 |
| Adjudicator favoring a source | Blind Position A/B, randomized order | F8 |
| Rules silently removed or softened | Consolidation never drops; rule text verbatim | C4, C6 |
| Stale world context | Card expiry checked at selection | W2 |

---

## 10. Fixtures and the fake model

### 10.1 Rule fixtures

From P2-0, in `tests/fixtures/part2/rules/` (rules-team CSV format, loaded through their loader):

| rule_id | trigger_expr | priority | retest_days | action_types / tests |
|---|---|---|---|---|
| DM_RANGE_BOTH | `hba1c >= 6.5 and fpg >= 126` | high | 14 | diagnostic_visit\|repeat_test / hba1c\|fasting_glucose\|* |
| DM_RANGE_A1C | `hba1c >= 6.5 and missing(fpg)` | high | 21 | repeat_test / hba1c |
| GLY_URGENT_TEST | `rpg >= 400` | urgent | 7 | urgent_care / random_glucose |
| LIPID_HIGH_TEST | `ldl >= 190` | high | 84 | repeat_test / ldl |
| ALT_RECHECK_TEST | `alt >= 60` | moderate | 14 | repeat_test / alt |
| UNMAPPED_TEST | `alt_high == true` | routine | 365 | monitor / alt |

`alt` is a fixture-only variable entry in a test copy of `variables.yaml`. `UNMAPPED_TEST` is deliberately unmapped.

### 10.2 Scenarios

Each scenario lives in `tests/fixtures/part2/scenarios/<id>.yaml`, with a `run_at` date, the Part 1 fixture to load, extra facts, and expectations. SYN-001 to SYN-005 reuse the Part 1 fixtures. SYN-006 and SYN-007 are new, written in the Part 1 fixture format, and their `expected_facts.yaml` gets the same one-time human review.

| Scenario | run_at | Must include | Must not include |
|---|---|---|---|
| SYN-001 (temporal) | 2025-06-15 | entry with `DM_RANGE_A1C`; a panel test item on `hba1c` | person text with diagnosis wording |
| SYN-002 (family history) | after last note | family-history fact cited by at least one hypothesis or action | a second genetic-counselling referral (one is already in `prior_tests`) |
| SYN-003 (rare) | after third note | depth `full`; seat 3 `zebra_hunter`; a `consider` hypothesis citing at least 2 finding facts | any `likely` hypothesis with fewer than 2 dated citations |
| SYN-004 (units) | after last note | n/a | any glycemic rule firing (fasting glucose 6.1 mmol/L = 110 mg/dL) |
| SYN-005 (wearables) | latest export | `going_well` non-empty | any `referral` |
| SYN-006 (healthy drift) | after 4th panel | a ferritin `watching` item citing at least 3 values | `zebra_hunter` seated; any `referral` |
| SYN-007 (ALT after ride) | day after draw | the rule entry kept (flagged or `tracks_disagree`); the exercise card cited by the panel | the rule item removed or its text changed |
| GLY-URGENT (synthetic) | n/a | an alert row before the first LLM call | n/a |

### 10.3 Scripted fake model

`src/act/llm/fake.py` implements the same interface as the real client.
- Scripts in `tests/fixtures/part2/fake_llm_scripts/*.yaml` map `(role, doctor_id, pass_no, prompt_contains)` to a canned response, or to a behavior (`invalid_json`, `flip_each_pass`, `cite_unknown_fact`, `reraise_ruled_out`, `deference_without_citation`).
- It records every prompt for the isolation and sensitivity scans.
- Every loop, isolation and verification test runs on the fake first: zero tokens, fully deterministic.

### 10.4 Real-model tests

These are marked `llm` and run through the Part 1 record/replay cache (key per R5). Review the golden scenario expectations **before** recording (R6). Stability: run SYN-003 three times uncached, and require the set of hypothesis keys to have pairwise Jaccard similarity ≥ 0.8. Record the actual values.

---

## 11. Dynamicness map

| To change... | Edit | Code change? | Guarded by |
|---|---|---|---|
| Add or remove a doctor | `config/doctors/<id>.yaml` + a seat candidate | No | CF2, L1 |
| Change who sits where, and when | `config/seats.yaml` | No | B3, B4 |
| What a doctor sees | The persona's `lens` list | No (yes only for a brand-new block type) | L1 |
| Mode and depth thresholds | `config/triage.yaml` | No | B1–B7 |
| World knowledge | Add or edit `config/cards/**.yaml` | No | W1–W6 |
| Biological variation values | `config/biovariation.csv` | No | B1, W6 |
| New rules from the rules team | Their CSVs (unchanged process) | No: enums, families and warnings update on load | CF1, CF3, CF4 |
| New rule variables | `config/variables.yaml` | No (yes only for a new derivation function) | CF4, V7 |
| New action types or targets | The vocabulary registry (FB7) | No | E4 |
| New patient data fields | Part 1 registry, via FB6 | No | E3 |
| Models per role | `config/models.yaml` | No | R5 |
| Budget and loop limits | `config/budget.yaml`, `config/loop.yaml` | No | T5, F7 |
| Delivery policy | `config/delivery.yaml` | No | U4 |

Every configuration change alters `config_versions`, and therefore the snapshot ID and the cache keys. Old runs stay reproducible from their recorded versions.

---

## 12. Models, tokens and cost controls

```yaml
# config/models.yaml: IDs are configuration, never hard-coded
tiers:
  cheap:       claude-haiku-5-5      # quick pass, critic
  doctor:      claude-sonnet-5-5     # seated doctors, re-asks
  adjudicator: claude-opus-5-5       # panel adjudicator, patch, final adjudicator
```

Expected calls per run (excluding repairs):

| Depth | LLM-track calls | Final loop, per pass |
|---|---|---|
| quick | 1 (+ patch ≤ 2) | 1 adjudicator + re-asks (only for doctors supporting disputed items; usually 0 at quick depth) |
| small | 3 doctors + ≤ 1 panel adjudicator + 1 critic (+ patch ≤ 2) | 1 + k re-asks |
| full | 5 doctors + ≤ 1 panel adjudicator + 1 critic (+ patch ≤ 2) | 1 + k re-asks |

Token levers, all on by default:
1. The compact case card (≤ 40 lines).
2. A cached shared prefix (system prompt + `user[0]`).
3. Capped outputs (persona `caps`).
4. Doctors write no person-facing text.
5. Agreed items never reach an LLM.
6. Patch handles failing items only.
7. Re-asks go only to the supporting doctors, with only the disputed item.
8. The budget's degrade order.

Measure actual tokens per depth in P2-15 before setting thresholds.

---

## 13. Risks and open decisions

| Risk | Mitigation |
|---|---|
| No reusable evaluation entry point in the rules track | P2-0 stops and asks; no competing evaluator without agreement |
| Derived-variable definitions differ from the rules team's intent | `status: needs_signoff` shown in the UI; ADR P2-001 lists each one |
| `*` and `pathway` semantics unknown | Treated as a wildcard and as display-only until confirmed |
| Adjudicator routes poorly | Routes can't delete anything; worst case is `show_both`; monitors track route outcomes |
| Panel defers to the rules | New-citation requirement; deference monitor |
| Wellness false alarms | Quick depth, wellness gate, false-alarm metric with parity check |
| Cost creep from loop passes | Budget, `max_passes`, `max_data_requests`, re-asks only for supporting doctors |
| HPO annotation licensing | ADR before shipping; only a curated subset for the hackathon |
| Latency | Doctors run in parallel; urgent alerts never wait for the LLM |

**Open decisions for the human** (defaults in brackets):
1. Wellness-only plans released without clinician review? [no]
2. `max_passes` default. [3]
3. Timing and priority tolerance for conflicts. [0 steps]
4. `min_need_votes` before activating a doctor-requested field. [2]
5. Meaning of `pathway` A/B and of `*` in `tests` (rules team).
6. Symptom red-flag rules: owned by the rules team in their table? [recommended]

---

## 14. Demo script and definition of done

**Demo** (from a fresh database, about 5 minutes):
1. **Urgent path.** Ingest a random glucose of 450 mg/dL for a synthetic person. The alert banner appears before any doctor runs.
2. **Two tracks, one merge.** Run SYN-007. The review page shows the ALT entry as flagged, with the panel's exercise reasoning and the pass trail. Open pass 0 to show the two independent plans side by side.
3. **Isolation proof.** Open the run trail's prompt viewer. Each doctor saw only its own lens, and no doctor saw the rules or another doctor. The canary scan result is shown in green.
4. **Rare case.** Run SYN-003. The zebra hunter is seated, and a connective-tissue hypothesis appears as "consider." The clinician rules it out. Re-run: the hypothesis isn't raised again without new evidence.
5. **Healthy tracker.** Run SYN-006. The plan shows going well, watching (the ferritin trend beyond the person's own variation) and work on. No referral.
6. **Data structure evolves.** Two runs request `family_joint_hypermobility`. The concept appears in the Part 1 registry and a backfill runs. A recurring accepted panel item exports a candidate rule that passes `safe_expr`.
7. **Eval report.** `python eval/part2/run_eval.py`: every zero-tolerance row is at zero.

**Part 2 is done when:**
- All P2 phase tests pass on the fake model, and the `llm`-marked ones pass on the real model through the cache.
- `python eval/part2/run_eval.py` exits zero.
- The demo runs end to end twice from a fresh database.
- ADRs P2-001 (rules contract) and the HPO license ADR exist, and `docs/progress.md` records baselines for tokens per depth, loop passes and false-alarm rate.
- No file under `rules/` or `backend/app/guideline/` changed (X4).