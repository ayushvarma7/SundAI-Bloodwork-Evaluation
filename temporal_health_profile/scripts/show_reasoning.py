"""Read the model log: every live answer a profile's Part 2 cache holds, with the model's reasoning when the provider
returned it (VibeCoded PR-009).

    .venv/bin/python scripts/show_reasoning.py --profile groq --case SYN-006 --step doctor
    .venv/bin/python scripts/show_reasoning.py --profile groq --last 5
    .venv/bin/python scripts/show_reasoning.py --profile groq --summary          # calls / tokens per step and model

Reasoning is kept only for answers recorded after PR-009, and only providers that return it have any (Groq
gpt-oss: yes; Groq qwen3.8-27b: none). The cache holds each distinct call once; replays are not repeated here.
Per-run logs (every call of one run, replays included) are in that run's runs.sqlite, table `calls`, column
`reasoning`, and in the app under Run trail → Prompt viewer.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import textwrap
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from accum import config as p1config  # noqa: E402
from accum.llm_router import resolve_profile  # noqa: E402

# step names for entries recorded before PR-009 stored the role: inferred from the answer schema
_SCHEMA_STEP = [({"doctor_id", "draft_nonce"}, "doctor"), ({"cites", "decision", "why"}, "reask"),
                ({"decisions", "person_text"}, "panel_adjudicator"), ({"routes"}, "final_adjudicator"),
                ({"violations"}, "critic"), ({"replacements"}, "patch"), ({"actions", "wellness"}, "quick_pass")]
STEP_ALIASES = {"adjudicator": {"panel_adjudicator", "person_text", "final_adjudicator"}}


def step_of(entry: dict) -> str:
    role = (entry.get("response") or {}).get("role")
    if role:
        return role
    props = set(((entry.get("request") or {}).get("schema") or {}).get("properties") or {})
    for need, name in _SCHEMA_STEP:
        if need <= props:
            return name
    return "other"


def case_of(entry: dict) -> str:
    blocks = (entry.get("request") or {}).get("blocks") or []
    m = re.search(r"\bCASE\s+(\S+)", " ".join(b if isinstance(b, str) else json.dumps(b) for b in blocks))
    return m.group(1) if m else "-"


def doctor_of(entry: dict) -> str | None:
    resp = entry.get("response") or {}
    return resp.get("doctor_id") or ((resp.get("data") or {}).get("doctor_id") if isinstance(resp.get("data"), dict)
                                     else None)


def load_entries(cache_dir: Path) -> list[dict]:
    out = []
    for f in sorted(cache_dir.glob("*.json")):
        try:
            e = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        e["_file"] = f.name
        out.append(e)
    return sorted(out, key=lambda e: e.get("recorded_at", ""))


def matches(e: dict, args) -> bool:
    step = step_of(e)
    if args.step and step != args.step and step not in STEP_ALIASES.get(args.step, set()):
        return False
    if args.case and case_of(e) != args.case:
        return False
    served = (e.get("response") or {}).get("served_model") or (e.get("request") or {}).get("model", "")
    if args.model and args.model not in served:
        return False
    if args.with_reasoning and not (e.get("response") or {}).get("reasoning"):
        return False
    return True


def render(e: dict, width: int, full: bool) -> str:
    req, resp = e.get("request") or {}, e.get("response") or {}
    u = resp.get("usage") or {}
    tin = int(u.get("input_tokens", 0)) + int(u.get("cache_read_input_tokens", 0))
    head = (f"── {e.get('recorded_at', '?')[:19]}  {case_of(e)}  {step_of(e)}"
            + (f" ({doctor_of(e)})" if doctor_of(e) else "")
            + f"  model {resp.get('served_model') or req.get('model')}  effort {req.get('effort')}"
            + f"  tokens {tin} in / {u.get('output_tokens', 0)} out  [{e['_file'][:12]}]")
    reasoning = resp.get("reasoning")
    if reasoning:
        r = reasoning if full or len(reasoning) <= 4000 else reasoning[:4000] + f"\n… ({len(reasoning)} chars; --full)"
        rtxt = "\n".join(textwrap.fill(p, width, initial_indent="  ", subsequent_indent="  ") if p.strip() else ""
                         for p in r.split("\n"))
    else:
        rtxt = "  (no reasoning recorded: an answer from before PR-009, or a model/provider that returns none)"
    ans = json.dumps(resp.get("data"), ensure_ascii=False, indent=1 if full else None)
    if not full and len(ans) > 1200:
        ans = ans[:1200] + " …"
    return f"{head}\nREASONING\n{rtxt}\nANSWER\n  {ans}\n"


def summary(entries: list[dict]) -> str:
    agg = defaultdict(lambda: [0, 0, 0, 0])
    for e in entries:
        resp = e.get("response") or {}
        u = resp.get("usage") or {}
        a = agg[(step_of(e), resp.get("served_model") or (e.get("request") or {}).get("model", "?"))]
        a[0] += 1
        a[1] += int(u.get("input_tokens", 0)) + int(u.get("cache_read_input_tokens", 0))
        a[2] += int(u.get("output_tokens", 0))
        a[3] += bool(resp.get("reasoning"))
    lines = [f"{'step':20s} {'model':32s} {'calls':>5s} {'tokens in':>10s} {'out':>8s} {'out/call':>8s} "
             f"{'w/ reasoning':>12s}"]
    for (step, model), a in sorted(agg.items(), key=lambda kv: -(kv[1][1] + kv[1][2])):
        lines.append(f"{step:20s} {model:32s} {a[0]:5d} {a[1]:10d} {a[2]:8d} {a[2] // max(a[0], 1):8d} {a[3]:12d}")
    t = [sum(a[i] for a in agg.values()) for i in range(4)]
    lines.append(f"{'total':20s} {'':32s} {t[0]:5d} {t[1]:10d} {t[2]:8d} {t[2] // max(t[0], 1):8d} {t[3]:12d}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", help="model profile (default: A2A_LLM_PROFILE, else config/models.yaml `profile`)")
    ap.add_argument("--cache-dir", help="read this cache directory instead of the profile's")
    ap.add_argument("--case", help="scenario or NHANES case id, e.g. SYN-006 or NH1720-112840")
    ap.add_argument("--step", help="doctor, reask, panel_adjudicator, person_text, final_adjudicator, critic, patch, "
                                   "quick_pass, or adjudicator (all three adjudicator steps)")
    ap.add_argument("--model", help="substring of the model that answered, e.g. gpt-oss-120b")
    ap.add_argument("--with-reasoning", action="store_true", help="only answers that carry reasoning")
    ap.add_argument("--last", type=int, help="only the N most recent matching answers")
    ap.add_argument("--full", action="store_true", help="whole reasoning and pretty-printed answer")
    ap.add_argument("--summary", action="store_true", help="calls and tokens per step and model, no entries")
    ap.add_argument("--width", type=int, default=110)
    args = ap.parse_args(argv)

    if args.cache_dir:
        cache_dir = Path(args.cache_dir)
    else:
        models = yaml.safe_load((ROOT / "config" / "models.yaml").read_text())
        prof = resolve_profile(models, args.profile)
        if prof.backend != "litellm":
            print(f"profile {prof.name!r} answers through the Anthropic SDK; its reasoning is not recorded yet "
                  f"(this log covers litellm profiles)")
            return 2
        cache_dir = p1config.resolve_path(prof.cache_dir)
    if not cache_dir.is_dir():
        print(f"{cache_dir}: no cache yet (run something on this profile first)")
        return 1
    entries = [e for e in load_entries(cache_dir) if matches(e, args)]
    if args.summary:
        print(f"{cache_dir}: {len(entries)} answers\n" + summary(entries))
        return 0
    if args.last:
        entries = entries[-args.last:]
    for e in entries:
        print(render(e, args.width, args.full))
    with_r = sum(bool((e.get("response") or {}).get("reasoning")) for e in entries)
    print(f"{len(entries)} answer(s) from {cache_dir}, {with_r} with reasoning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
