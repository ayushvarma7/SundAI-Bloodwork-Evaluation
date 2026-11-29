"""Urgent alerts: written at once, before anything else in the run proceeds (P2-2). Idempotent per
(rule_id, snapshot_id)."""
from __future__ import annotations

import json

from accum.models import now_utc
from act.contracts import FiredRule


def raise_alerts(store, fired: list[FiredRule], person_id: str) -> list[str]:
    raised = []
    for fr in fired:
        if not fr.urgent:
            continue
        rid = fr.rule["rule_id"]
        body = {"rule_id": rid, "person_id": person_id, "snapshot_id": fr.snapshot_id,
                "action_text_doctor": fr.rule["action_text_doctor"],
                "inputs": {k: v.model_dump(mode="json") for k, v in fr.inputs.items()}}
        if store.add_alert(rid, fr.snapshot_id, person_id, json.dumps(body, default=str), now_utc()):
            raised.append(rid)
    return raised
