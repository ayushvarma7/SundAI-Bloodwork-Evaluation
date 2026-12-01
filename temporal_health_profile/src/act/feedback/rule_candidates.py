"""Rule-team feedback exports (designdoc2 FB8, FB9). Nothing here is ever loaded back automatically.

FB8: applicability flags (final adjudicator flag_rule routes, clinician rule flags) -> applicability_flags.csv.
FB9: panel-only items accepted by clinicians in >= min_candidate_support runs -> candidate_rules.csv and
candidate_action_vocab.csv in the rules team's CSV format. An LLM drafts the trigger_expr; the draft must pass the
rules team's own checker (imported read-only through config/rules_track.yaml) and use only mapped variables, or it
is rejected and not exported.
"""
from __future__ import annotations

import csv
import json
import sqlite3
from collections import Counter
from pathlib import Path

from accum import config as p1config
from accum.models import now_utc
from act.llm.client import LLMRequest

DEFAULT_DIR = "exports/feedback"
PROMPT_VERSION = "rule_candidate@1"
PROMPT = """You draft a candidate rule trigger for a guideline team to review. A care step was proposed by an
independent physician panel and accepted by clinicians in several separate cases. Write ONE boolean trigger
expression over the listed variables only, using names, numbers, and/or/not, comparisons and missing(<name>).
No other functions, no arithmetic, no attribute access. Return JSON {"trigger_expr": "...", "why": "..."}."""
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["trigger_expr", "why"],
          "properties": {"trigger_expr": {"type": "string"}, "why": {"type": "string"}}}
# The rules team's real formats (../rules): rule_table.csv has 11 columns; action_vocab.csv is
# rule_id,action_types,tests with |-separated lists, joined to the table by rule_id.
RULE_COLUMNS = ["rule_id", "pathway", "trigger_expr", "action_text_doctor", "action_text_patient", "priority",
                "retest_days", "source", "section", "evidence_grade", "team_judgment"]
VOCAB_COLUMNS = ["rule_id", "action_types", "tests"]
CANDIDATE_SOURCE = "panel candidate; needs guideline source"
CANDIDATE_SECTION = "needs source"          # their loader requires a non-empty section
DEFAULT_RETEST_DAYS = 365                   # their loader requires an integer interval
FLAG_COLUMNS = ["rule_id", "run_id", "person_id", "reason", "cites", "source"]


def _dir(store_dir: str | Path | None, date: str) -> Path:
    d = p1config.resolve_path(store_dir or DEFAULT_DIR) / date
    d.mkdir(parents=True, exist_ok=True)
    return d


def export_applicability_flags(store_dir: str | Path | None, rows: list[dict], date: str) -> Path:
    p = _dir(store_dir, date) / "applicability_flags.csv"
    new = not p.exists()
    with open(p, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FLAG_COLUMNS)
        if new:
            w.writeheader()
        for r in rows:
            cites = r.get("cites", [])
            w.writerow({"rule_id": r["rule_id"], "run_id": r.get("run_id", ""), "person_id": r.get("person_id", ""),
                        "reason": r.get("reason", ""), "cites": "|".join(cites) if isinstance(cites, list) else cites,
                        "source": r.get("source", "final_adjudicator")})
    return p


class CandidateTracker:
    def __init__(self, path: str | Path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS accepted (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
            person_id TEXT, key TEXT NOT NULL, action_type TEXT, target TEXT, cites_concepts TEXT, person_text TEXT,
            priority TEXT, retest_days INTEGER, at TEXT NOT NULL, UNIQUE (run_id, key));
        CREATE TRIGGER IF NOT EXISTS acc_no_update BEFORE UPDATE ON accepted
        BEGIN SELECT RAISE(ABORT, 'accepted items are append-only'); END;
        """)

    def record_accepted(self, run_id: str, person_id: str, key: str, action_type: str, target: str,
                        cites_concepts: list[str] | None = None, person_text: str | None = None,
                        priority: str | None = None, retest_days: int | None = None) -> None:
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO accepted (run_id, person_id, key, action_type, target, cites_concepts, "
                "person_text, priority, retest_days, at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (run_id, person_id, key, action_type, target, json.dumps(sorted(set(cites_concepts or []))),
                 person_text, priority, retest_days, now_utc().isoformat()))

    def candidates(self, min_support: int) -> list[dict]:
        rows = self.db.execute("SELECT run_id, key, action_type, target, cites_concepts, person_text, priority, "
                               "retest_days FROM accepted ORDER BY id").fetchall()
        by: dict[str, list] = {}
        for r in rows:
            by.setdefault(r[1], []).append(r)
        out = []
        for key, rs in sorted(by.items()):
            runs = {r[0] for r in rs}
            if len(runs) < min_support:
                continue
            concepts = sorted({c for r in rs for c in json.loads(r[4] or "[]")})
            pri = Counter(r[6] for r in rs if r[6]).most_common(1)
            rd = Counter(r[7] for r in rs if r[7] is not None).most_common(1)
            out.append({"key": key, "action_type": rs[-1][2], "target": rs[-1][3], "runs": len(runs),
                        "cites_concepts": concepts, "person_text": next((r[5] for r in reversed(rs) if r[5]), ""),
                        "priority": pri[0][0] if pri else "routine", "retest_days": rd[0][0] if rd else None})
        return out


def check_expr(cfg, expr: str) -> tuple[bool, str]:
    try:
        names = set(cfg.binding.check(expr))
    except cfg.binding.check_error as ex:
        return False, f"rejected by the rules team's checker: {ex}"
    unknown = sorted(names - set(cfg.variables))
    if unknown:
        return False, f"uses unmapped variables {unknown}"
    return True, "ok"


def _default_expr(cfg, target: str) -> str:
    spec = cfg.target_aliases.get(cfg.normalize_target(target)) or {}
    var = spec.get("rule_var")
    return f"missing({var})" if var else "missing(x)"


def known_action_types(cfg) -> set[str]:
    """Every action type the rules team's action_vocab.csv already uses (|-separated per rule)."""
    p = Path(cfg.binding.rules_dir) / "action_vocab.csv"
    if not p.exists():
        return set()
    with open(p, newline="") as f:
        return {a.strip() for r in csv.DictReader(f) for a in (r.get("action_types") or "").split("|") if a.strip()}


def draft_candidates(tracker: CandidateTracker, cfg, gw_or_llm, min_support: int, date: str,
                     store_dir: str | Path | None = None) -> tuple[list[dict], list[dict]]:
    exported, rejected = [], []
    for c in tracker.candidates(min_support):
        desc = (f"Care step: {c['action_type']} on target {c['target']} (priority {c['priority']}, retest "
                f"{c['retest_days']} days). Accepted by clinicians in {c['runs']} separate runs.\n"
                f"Concepts its evidence cited: {', '.join(c['cites_concepts']) or 'none'}.\n"
                f"Variables you may use: {', '.join(sorted(cfg.variables))}.")
        req = LLMRequest(role="rule_candidate", tier="adjudicator", system=PROMPT, blocks=[desc], schema=SCHEMA,
                         prompt_version=PROMPT_VERSION,
                         meta={"key": c["key"], "target": c["target"], "default_expr": _default_expr(cfg, c["target"])})
        res = gw_or_llm.call(req)
        if res is None or not res.data or not isinstance(res.data.get("trigger_expr"), str):
            rejected.append({**c, "reason": "no valid draft (budget or invalid output)"})
            continue
        expr = res.data["trigger_expr"].strip()
        ok, why = check_expr(cfg, expr)
        if not ok:
            rejected.append({**c, "trigger_expr": expr, "reason": why})
            continue
        tgt = cfg.normalize_target(c["target"])
        rd = c["retest_days"]
        exported.append({
            "rule_id": f"CAND_{tgt.upper()}_{len(exported) + 1}", "pathway": "any", "trigger_expr": expr,
            "action_text_doctor": f"Panel candidate: {c['action_type']} {tgt} (accepted by clinicians in {c['runs']} runs)."
                                  + ("" if rd is not None else f" No interval proposed; {DEFAULT_RETEST_DAYS} days is a placeholder."),
            "action_text_patient": c["person_text"] or f"Your care team may suggest a {tgt.replace('_', ' ')} check.",
            "priority": c["priority"], "retest_days": DEFAULT_RETEST_DAYS if rd is None else int(rd),
            "source": CANDIDATE_SOURCE, "section": CANDIDATE_SECTION, "evidence_grade": "",
            "team_judgment": "true", "action_types": c["action_type"], "tests": tgt,
        })
    d = _dir(store_dir, date)
    with open(d / "candidate_rules.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=RULE_COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(exported)
    with open(d / "candidate_action_vocab.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=VOCAB_COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(exported)
    for r in exported:
        r["new_action_types"] = sorted(set(r["action_types"].split("|")) - known_action_types(cfg))
    return exported, rejected
