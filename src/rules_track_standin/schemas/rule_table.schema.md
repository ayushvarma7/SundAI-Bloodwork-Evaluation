# Stand-in rule table schema (ADR P2-001)

`rule_table.csv`, one row per rule. Lists are `|`-separated.

| Column | Type | Notes |
|---|---|---|
| rule_id | string, unique | duplicate ids fail loading |
| pathway | string | A/B; meaning not confirmed (display only in Part 2) |
| trigger_expr | expression | checked by `safe_expr.check` (names, numbers, and/or/not, comparisons, `missing(x)`) |
| action_text_doctor / action_text_patient | string | shown verbatim |
| priority | string | e.g. urgent, high, moderate, routine |
| retest_days | integer or empty | |
| source, section, evidence_grade, url | string | citation |
| team_judgment | true/false | |
| action_types | list | each must be in `action_vocab.csv` |
| tests | list | `*` is a wildcard |
