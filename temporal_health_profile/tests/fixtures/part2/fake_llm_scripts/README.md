# Scripted fake-model scripts (designdoc2 section 10.3)

One script per scenario, used by the scenario tests and `eval/part2/run_eval.py` on the fake model. They are
**test doubles**: hand-written stand-ins for plausible model output, so the pipeline mechanics (routing,
isolation, digest, verification, consolidation, the loop, write-back) can be checked offline at zero cost.
Scenario results obtained with these scripts measure the mechanics, not clinical quality. Quality is measured
only by the `llm`-marked tests and the eval's real-model mode, through the record/replay cache.

`${nonce}`, `${f:c.x}`, `${fs:c.x}` and `${card:id}` are filled from each prompt's own manifest (see
`src/act/llm/fake.py`), so a scripted doctor can only cite what its own prompt showed it.
