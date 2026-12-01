# ADR P2-009: Card validity window for fixture runs dated before 2026

Status: accepted for the hackathon · one follow-up open · 2026-11-29 · designdoc2 5.4, P2-3

**Found.** A card is selectable only when `valid_from <= valid_at <= expires_at`
(`src/act/context/builder.py`). The cards were written with `valid_from: 2026-01-01`, the date in the 5.4
example. The scenario runs are dated in the past: SYN-003 2024-08-06, SYN-002 2025-03-04, SYN-004 2025-06-11,
SYN-001 2025-06-15, SYN-006 2025-09-20, SYN-005 2025-10-02 (only SYN-007 and GLY-URGENT run in 2026). So no card
could be selected for those runs, and tests that expect a card (for example W1, SYN-001 selecting
`env-lyme-northeast`) could not pass.

**Decided.** The 10 non-outbreak cards (environment, genetics, population, screening) now have
`valid_from: 2023-01-01`. `expires_at` is unchanged. The two outbreak cards (`outbreak-sample-influenza`,
`outbreak-sample-measles`) keep `valid_from: 2026-01-01`: they are synthetic sample notices for the demo, and an
outbreak notice is only true for its season.

**Why.** These cards are curated summaries of long-standing guidance or background knowledge (USPSTF 2021
diabetes and colorectal screening, CPIC 2022 SLCO1B1, AHA Life's Essential 8 2022, the 2017 EDS classification,
CDC Lyme and Valley fever pages, a 2008 paper on exercise and liver tests). For those, the guidance was in force
in 2023, so 2023-01-01 is a fair start for "when this card may be shown".

**Consequences.**
* `config_versions` hashes every config file, so this change alters snapshot ids and cache keys for every run.
  The card `version` fields were **not** bumped, although the card's content changed. The spec keys cards as
  `card_id@version`, so two different validity windows now share one card key.
* `screen-uspstf-breast` cites "USPSTF Breast Cancer: Screening (2024), grade B". With `valid_from: 2023-01-01`,
  a run dated between 2023-01-01 and the 2024 recommendation would show guidance before it was issued.

**Open.**
1. Bump `version` on the 10 changed cards (or decide that `valid_from` is not part of a card's versioned
   content).
2. Set each card's `valid_from` to the publication date of its own source instead of one shared date (at least
   for `screen-uspstf-breast`).
