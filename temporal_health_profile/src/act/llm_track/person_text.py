"""Template person-facing text (person_text_mode: template, and the fallback when the budget skips the LLM).
Templates never contain diagnosis or alarm wording."""
from __future__ import annotations


def humanize(target: str) -> str:
    return (target or "").replace("_", " ").strip() or "this"


def _templates(item: dict) -> dict[str, str]:
    t, rd = humanize(item.get("target")), item.get("retest_days")
    when = f" in about {rd} days" if rd else ""
    return {
        "repeat_test": f"Please repeat the {t} test{when} so your clinician can compare results.",
        "order_test": f"Your clinician suggests a {t} test{when}.",
        "diagnostic_visit": f"Please book a visit{when} to talk through your {t} results.",
        "referral": f"Your clinician suggests seeing a {t} specialist{when}.",
        "lifestyle": f"A small change around {t} may help you reach your goals.",
        "monitor": f"Keep an eye on {t}; it will be checked again{when or ' at your next routine visit'}.",
        "medication_review": f"Please go over your {t} medication with your clinician.",
        "urgent_care": "Please seek care today.",
        "ask_patient": f"Your care team has a question for you about {t}.",
        "no_action": f"Nothing needs to be done about {t} right now.",
    }


def template(item: dict) -> str:
    return _templates(item).get(item.get("action_type"),
                                f"Please talk through {humanize(item.get('target'))} with your clinician.")


def stale_template(item: dict) -> str | None:
    """The action type whose template the item's person_text is, when that is not the item's own action type: text
    left over from before the action changed (VibeCoded PR-013). None when the text is the item's own template or
    not a template at all (model-written text is not judged here)."""
    text = (item.get("person_text") or "").strip()
    if not text:
        return None
    for at, tpl in _templates(item).items():
        if at != item.get("action_type") and text == tpl:
            return at
    return None
