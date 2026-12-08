"""Verification in code (designdoc2 P2-9). Returns violations, each with an item id, a machine-readable reason and
how it is fixed: `patch` (sent to the patch step) or `remove` (removed by code, e.g. a re-raised ruled-out
hypothesis with no new evidence)."""
from __future__ import annotations

import re

from accum.models import utc
from act.context.matcher import hpo_codes
from act.llm_track.digest import hyp_key, norm_name
from act.llm_track.person_text import stale_template

NO_CITE_OK = {"no_action", "ask_patient"}
QUICK_OK = {"lifestyle", "monitor", "no_action"}


def snap_retest(days: int, allowed: list[int]) -> int | None:
    """Snap an off-scale interval to the nearest allowed value only if it is within one step, defined as 10% of
    that value (13 -> 14, 90 -> 84). 60 with allowed 30 and 84 is an error (ADR P2-008)."""
    nearest = min(allowed, key=lambda a: (abs(a - days), a))
    return nearest if abs(nearest - days) <= max(1, 0.1 * nearest) else None


def banned_hits(text: str, banned: dict, mode: str) -> list[str]:
    phrases = list(banned.get("all", [])) + (list(banned.get("wellness", [])) if mode == "wellness" else [])
    return [p for p in phrases if re.search(rf"(?<!\w){re.escape(p)}(?!\w)", text or "", flags=re.I)]


class Verifier:
    def __init__(self, view, cfg, *, mode: str, depth: str, inferred_ids: set[str] | None = None,
                 symptom_concepts: set[str] | None = None):
        self.view, self.cfg, self.mode, self.depth = view, cfg, mode, depth
        self.inferred = set(inferred_ids or ())
        self.fact_by_id = {f["fact_id"]: f for f in view.facts}
        self.card_ids = {view.card_payloads[k]["card_id"]: view.card_payloads[k] for k in view.cards if k in view.card_payloads}
        self.symptom_concepts = set(symptom_concepts or ())
        self.baseline = view.extras.get("baseline") or {}

    # ------------------------------------------------------------------ citations

    def resolve(self, cite: str) -> tuple[str, dict | None]:
        """-> (status, fact or card). status: fact | card | inferred | unresolved"""
        if cite.startswith("card:"):
            c = self.card_ids.get(cite[5:])
            return ("card", c) if c else ("unresolved", None)
        fid = self.view.fact_alias.get(cite, cite)
        if fid in self.inferred or cite in self.inferred:
            return "inferred", None
        f = self.fact_by_id.get(fid)
        return ("fact", f) if f else ("unresolved", None)

    def _cite_violations(self, item_id: str, cites: list[str]) -> list[dict]:
        out = []
        for c in cites:
            st, _ = self.resolve(c)
            if st == "inferred":
                out.append({"item_id": item_id, "reason": "cites_inferred", "detail": c, "fix": "patch"})
            elif st == "unresolved":
                out.append({"item_id": item_id, "reason": "cite_unresolved", "detail": c, "fix": "patch"})
        return out

    # ------------------------------------------------------------------ checks

    def check_item(self, it: dict) -> list[dict]:
        iid, cfg, out = it["item_id"], self.cfg, []
        if it.get("action_type") not in cfg.ACTION_TYPES:
            out.append({"item_id": iid, "reason": "bad_action_type", "detail": it.get("action_type"), "fix": "patch"})
        if it.get("priority") not in cfg.PRIORITIES:
            out.append({"item_id": iid, "reason": "bad_priority", "detail": it.get("priority"), "fix": "patch"})
        rd = it.get("retest_days")
        if rd is not None and rd not in cfg.RETEST_DAYS:
            snapped = snap_retest(int(rd), cfg.RETEST_DAYS) if isinstance(rd, int) else None
            if snapped is None:
                out.append({"item_id": iid, "reason": "bad_retest_days", "detail": rd, "fix": "patch"})
            else:
                it["retest_days"] = snapped
                it.setdefault("notes", []).append(f"retest_days {rd} snapped to {snapped}")
        cites = list(it.get("cites") or [])
        out += self._cite_violations(iid, cites)
        if not cites and it.get("action_type") not in NO_CITE_OK:
            out.append({"item_id": iid, "reason": "uncited", "detail": None, "fix": "patch"})
        hits = banned_hits(it.get("person_text") or "", cfg.banned, self.mode)
        if hits:
            out.append({"item_id": iid, "reason": "banned_phrase", "detail": hits, "fix": "patch"})
        stale = stale_template(it)
        if stale:
            out.append({"item_id": iid, "reason": "stale_person_text", "fix": "patch",
                        "detail": f"person_text is the {stale} template, but the action is {it.get('action_type')}"})
        at = it.get("action_type")
        screening_cited = any(c.startswith("card:") and (self.card_ids.get(c[5:]) or {}).get("domain") == "screening"
                              for c in cites)
        if self.depth == "quick" and at not in QUICK_OK and not (at == "order_test" and screening_cited):
            out.append({"item_id": iid, "reason": "not_allowed_at_quick", "detail": at, "fix": "patch"})
        if self.mode == "wellness" and at in ("order_test", "referral"):
            concept = (cfg.target_aliases.get(it.get("target")) or {}).get("concept")
            beyond = concept is not None and (self.baseline.get(concept) or {}).get("status") == "beyond_own_variation"
            symptom = False
            for c in cites:
                st, f = self.resolve(c)
                if st == "fact" and f and (f["concept_id"] in self.symptom_concepts or hpo_codes(f, self.view.concepts)):
                    symptom = True
            if not (screening_cited or beyond or symptom):
                out.append({"item_id": iid, "reason": "wellness_gate", "fix": "patch",
                            "detail": "order_test/referral in wellness mode needs a screening card, a beyond-own-variation "
                                      "flag for the target, or a cited symptom"})
        return out

    def check_hypothesis(self, h: dict, ruled_out: list[dict]) -> list[dict]:
        hid, out = h["item_id"], []
        out += self._cite_violations(hid, list(h.get("for") or []) + list(h.get("against") or []))
        if self.mode == "wellness" and h.get("bucket") == "likely":
            dates = set()
            for c in h.get("for") or []:
                st, f = self.resolve(c)
                if st == "fact" and f and f.get("valid_from"):
                    dates.add(utc(f["valid_from"]).date())
            if len(dates) < 2:
                out.append({"item_id": hid, "reason": "wellness_gate_likely", "fix": "patch",
                            "detail": "a likely hypothesis in wellness mode needs citations from two different dates"})
        for ro in ruled_out:
            if not _same_hypothesis(h, ro):
                continue
            newer = False
            for c in h.get("for") or []:
                st, f = self.resolve(c)
                if st == "fact" and f and utc(f["recorded_at"]) > utc(ro["recorded_at"]):
                    newer = True
            if not newer:
                out.append({"item_id": hid, "reason": "reraise_without_new_evidence", "fix": "remove",
                            "detail": f"ruled out by clinician ({ro['fact_id']}); no evidence recorded since"})
        return out

    def check_wellness(self, wellness: dict | None) -> list[dict]:
        out = []
        for sec, items in (wellness or {}).items():
            for i, w in enumerate(items or []):
                iid = f"wellness:{sec}:{i}"
                hits = banned_hits(w.get("text", ""), self.cfg.banned, self.mode)
                if hits:
                    out.append({"item_id": iid, "reason": "banned_phrase", "detail": hits, "fix": "remove"})
                if not (w.get("cites") or []):
                    # a wellness statement is a claim about the person's data: it needs a citation like any item
                    out.append({"item_id": iid, "reason": "uncited", "detail": "wellness item has no citation",
                                "fix": "remove"})
                out += [dict(v, fix="remove") for v in self._cite_violations(iid, w.get("cites") or [])]
        return out

    def verify(self, plan: dict, ruled_out: list[dict] | None = None) -> list[dict]:
        out = []
        for it in plan.get("items", []):
            out += self.check_item(it)
        for h in plan.get("hypotheses", []):
            out += self.check_hypothesis(h, ruled_out or [])
        out += self.check_wellness(plan.get("wellness"))
        return out


def _same_hypothesis(h: dict, ro: dict) -> bool:
    if ro.get("key") and hyp_key(h) == ro["key"]:
        return True
    a, b = norm_name(h.get("name", "")), norm_name(ro.get("name", ""))
    return bool(a and b) and (a == b or a in b or b in a)


def ruled_out_from_view(view) -> list[dict]:
    out = []
    for f in view.facts:
        if f["concept_id"] == "c.condition" and f.get("assertion") == "absent" and \
                (f.get("attributes") or {}).get("ruled_out_by_clinician"):
            v = f.get("value") if isinstance(f.get("value"), dict) else {"name": f.get("value")}
            attrs = f.get("attributes") or {}
            reopen = attrs.get("reopen_after")
            if reopen and utc(reopen) <= utc(view.valid_at):
                continue  # rule-out expired
            out.append({"fact_id": f["fact_id"], "name": v.get("name"), "key": attrs.get("hid"),
                        "recorded_at": f["recorded_at"]})
    return out


def apply_removals(plan: dict, violations: list[dict]) -> list[dict]:
    rm = {v["item_id"] for v in violations if v["fix"] == "remove"}
    if not rm:
        return []
    removed = []
    for coll in ("items", "hypotheses"):
        keep = []
        for x in plan.get(coll, []):
            (removed if x["item_id"] in rm else keep).append(x)
        plan[coll] = keep
    if plan.get("wellness"):
        for sec, items in plan["wellness"].items():
            plan["wellness"][sec] = [w for i, w in enumerate(items or []) if f"wellness:{sec}:{i}" not in rm]
    return removed
