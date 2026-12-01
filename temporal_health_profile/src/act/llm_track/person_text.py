"""Template person-facing text (person_text_mode: template, and the fallback when the budget skips the LLM).
Templates never contain diagnosis or alarm wording."""
from __future__ import annotations


def humanize(target: str) -> str:
    return (target or "").replace("_", " ").strip() or "this"


def template(item: dict) -> str:
    at, t, rd = item.get("action_type"), humanize(item.get("target")), item.get("retest_days")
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
    }.get(at, f"Please talk through {t} with your clinician.")
