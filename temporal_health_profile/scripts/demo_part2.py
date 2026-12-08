"""Headless run of the Part 2 demo script (designdoc2 section 14), from a fresh database, with a check per step.

    .venv/bin/python scripts/demo_part2.py                 # scripted fake model (test doubles), graph store
    .venv/bin/python scripts/demo_part2.py --memory        # in-memory fact store instead of FalkorDB
    .venv/bin/python scripts/demo_part2.py --model real    # RealLLM through the record/replay cache

Each step prints PASS / FAIL / BLOCKED with evidence. Exit code 0 only if no step FAILs (BLOCKED steps are listed).
With --model fake every model output is a scripted test double (tests/fixtures/part2/fake_llm_scripts): the demo
then shows the pipeline mechanics (urgent path, two tracks, isolation, review write-back, feedback), not clinical
quality.
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import socket
import subprocess
import sys
import time
import uuid
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from accum import config  # noqa: E402
from accum.context import Context  # noqa: E402
from accum.llm_cache import CacheMiss, LLMUnavailable  # noqa: E402
from accum.part2_api import Part2API  # noqa: E402
from act.contracts import HypothesisDecision, ItemDecision, ReviewDecision  # noqa: E402
from act.feedback import writeback  # noqa: E402
from act.feedback.review_feedback import record_review  # noqa: E402
from act.feedback.rule_candidates import CandidateTracker, check_expr, draft_candidates  # noqa: E402
from act.llm.client import RealLLM  # noqa: E402
from act.llm.fake import FakeLLM  # noqa: E402
from act.pipeline import Pipeline  # noqa: E402
from act.scenario_run import evaluate, fake_for  # noqa: E402
from act.scenarios import load_scenario  # noqa: E402
from tests.part2.conftest import RULES_FIX  # noqa: E402
from tests.part2.helpers import fixture_cfg  # noqa: E402

FAM = "family_joint_hypermobility"
results: list[tuple[str, str, str, float]] = []


class Blocked(Exception):
    pass


def make_real_llm(ctx, cfg) -> RealLLM:
    """The demo's real-model client (active profile, ADR P2-013). The cache key carries the live registry version
    (`Registry.version` is a property; R5)."""
    return RealLLM(cfg.models, registry_version=lambda: ctx.registry.version)


def step(name: str, ok: bool | None, detail: str = "", secs: float = 0.0) -> None:
    status = "PASS" if ok else ("BLOCKED" if ok is None else "FAIL")
    results.append((name, status, detail, secs))
    print(f"[{status}] {name} ({secs:.1f}s){(' - ' + detail) if detail else ''}\n", flush=True)


def say(*lines: str) -> None:
    for ln in lines:
        print("    " + ln)


def plan_of(out) -> dict:
    return out.plan.model_dump(mode="json")


def snap_of(out) -> dict:
    return out.snapshot.model_dump(mode="json")


def verification_reasons(out) -> list[dict]:
    ver = out.track["panel_plan"].get("verification") or {}
    return [v for rnd in ver.get("rounds", []) for v in rnd]


class Demo:
    def __init__(self, args):
        self.args = args
        self.ws = config.resolve_path("var/demo_part2_ws")
        self.ns = f"demo_p2_{uuid.uuid4().hex[:8]}"
        self.store_kind = "memory" if args.memory else "graphiti"
        self.store_note = ""
        if not args.memory:
            host, port = config.get("falkordb.host"), int(config.get("falkordb.port"))
            try:
                socket.create_connection((host, port), timeout=1.0).close()
            except OSError:
                self.store_kind = "memory"
                self.store_note = f"FalkorDB not reachable at {host}:{port}; fell back to the in-memory store"
        shutil.rmtree(self.ws, ignore_errors=True)
        self.ctx = Context.create(workspace=self.ws, namespace=self.ns, factstore=self.store_kind)
        self.api = Part2API(self.ctx)
        self.cfg = fixture_cfg()
        self.real = args.model == "real"
        self.real_llm = make_real_llm(self.ctx, self.cfg) if self.real else None
        self.pipe = Pipeline(self.ctx, self.cfg, FakeLLM(), workdir=self.ws / "part2")   # model set per run
        self.export_dir = self.ws / "part2" / "exports" / "feedback"
        self.outs: dict[str, object] = {}           # label -> RunOutcome (for the isolation step)
        self.syn003: dict = {}
        self.tracker = CandidateTracker(self.ws / "part2" / "candidates.sqlite")

    def llm_for(self, sid: str):
        if self.real:
            missing = self.real_llm.missing_credentials()
            if missing and not self.args.allow_cache_only:
                raise Blocked(f"--model real: profile {self.real_llm.profile.name!r} is missing {', '.join(missing)}")
            return self.real_llm
        return fake_for(sid)

    def run(self, sid: str, *, person: str | None = None, valid_at=None, label: str | None = None,
            load: bool = True):
        """Load the scenario (unless load=False: re-run on what is already there) and run the pipeline once."""
        s = load_scenario(self.ctx, sid, patient_id=person) if load else None
        self.pipe.llm = self.llm_for(sid)
        at = valid_at or s["run_at"]
        out = self.pipe.run(s["person_id"] if s else person, valid_at=at, known_at=at,
                            trigger={"scenario": sid, "demo": label or sid})
        self.outs[label or sid] = out
        return s, out

    def close(self):
        try:
            self.ctx.factstore.drop_namespace()
        finally:
            self.ctx.close()

    # ------------------------------------------------------------------ step 1

    def s1_urgent(self):
        s, out = self.run("GLY-URGENT")
        st = self.pipe.store
        alerts = st.alerts(out.record.person_id)
        calls = st.calls(out.run_id)
        marks = st.markers(out.run_id)
        first_call = min((c["at_ns"] for c in calls), default=None)
        a_ns = min((a["at_ns"] for a in alerts), default=None)
        fired = [(f.rule["rule_id"], f.rule["priority"]) for f in out.rules.fired]
        say(f"rules fired: {fired}", f"alerts: {[(a['rule_id'], a['at']) for a in alerts]}",
            f"alert at_ns={a_ns}  marker llm_track_start={marks.get('llm_track_start')}  first LLM call at_ns={first_call}"
            f"  ({len(calls)} calls)")
        ok = bool(alerts) and any(a["rule_id"] == "GLY_URGENT_TEST" for a in alerts) and \
            a_ns < marks.get("llm_track_start", 0) and (first_call is None or a_ns < first_call)
        gap = f"{(first_call - a_ns) / 1e6:.1f} ms before the first LLM call" if first_call and a_ns else "no LLM call"
        return ok, f"GLY_URGENT_TEST alert row written {gap}"

    # ------------------------------------------------------------------ step 2

    def s2_two_tracks(self):
        s, out = self.run("SYN-007")
        plan = plan_of(out)
        fired = {f.rule["rule_id"]: f for f in out.rules.fired}
        alt = fired.get("ALT_RECHECK_TEST")
        entries = [e for e in plan["entries"] if any(ri["rule"]["rule_id"] == "ALT_RECHECK_TEST" for ri in e["rule_items"])]
        verbatim = bool(entries) and alt is not None and all(
            ri["rule"] == alt.rule for e in entries for ri in e["rule_items"] if ri["rule"]["rule_id"] == "ALT_RECHECK_TEST")
        flagged = [e for e in entries if e["label"] == "tracks_disagree"
                   or any(f.startswith("applicability_questioned") for f in e["flags"])]
        say("pass trail:")
        for p in out.loop["passes"]:
            q = {k: v for k, v in p.items() if k not in ("plan",)}
            say("  " + json.dumps(q, default=str)[:300])
        say(f"loop stop: {out.loop['stop']}")
        rule_rows = [f"{r['rule']['rule_id']}: {'|'.join(r['rule']['action_types'])} "
                     f"{'|'.join(r['rule'].get('tests') or [])} {r['rule']['priority']} {r['rule'].get('retest_days')}d"
                     for r in out.pass0["rule_plan"]]
        panel_rows = [f"{i['key']}: {i['action_type']} {i['target']} {i.get('priority')} "
                      f"{i.get('retest_days')}d cites={i.get('cites')}"
                      + (f" UNVERIFIED={i['unverified']}" if i.get("unverified") else "")
                      for i in out.pass0["panel_plan"].get("items", [])]
        w = 46
        say("", f"{'PASS 0  rule plan':<{w}} | PASS 0  panel plan", "-" * w + "-+-" + "-" * 60)
        for i in range(max(len(rule_rows), len(panel_rows), 1)):
            a = rule_rows[i] if i < len(rule_rows) else ""
            b = panel_rows[i] if i < len(panel_rows) else ""
            say(f"{a[:w]:<{w}} | {b}")
        for e in entries:
            say(f"final entry {e['entry_id']}: label={e['label']} flags={e['flags']}",
                f"  rule text (verbatim): {e['rule_items'][0]['rule']['action_text_doctor']!r}")
        ev = evaluate(out, s["expectations"], self.pipe.store)
        bad = [(r["exp"]["type"], r["detail"]) for r in ev["rows"] if not r["ok"]]
        say(f"scenario expectations: {ev['must_include_hits']}/{ev['must_include_total']} included, "
            f"{ev['must_not_violations']} must-not violations {bad or ''}")
        ok = verbatim and bool(flagged) and not bad
        return ok, (f"ALT entry kept verbatim={verbatim}; flagged/tracks_disagree={[e['label'] for e in flagged]} "
                    f"{[f for e in flagged for f in e['flags']]}")

    # ------------------------------------------------------------------ step 4 (run before 3 so its runs are scanned)

    def s4_rare(self):
        s, out1 = self.run("SYN-003", label="SYN-003 run 1")
        pid, t0 = s["person_id"], s["run_at"]
        seats = {k: v.split("@")[0] for k, v in out1.record.seats.items()}
        plan1 = plan_of(out1)
        hyps = [h for h in plan1["hypotheses"] if h.get("bucket") == "consider" and "connective tissue" in h["name"]]
        say(f"depth={out1.record.depth} mode={out1.record.mode} seats={seats}",
            f"hypotheses: {[(h['name'], h['bucket'], len(h.get('for', []))) for h in plan1['hypotheses']]}")
        if not hyps:
            return False, "no `consider` connective-tissue hypothesis in run 1"
        h = hyps[0]
        core1 = out1.track["prompts"]["zebra_hunter"].blocks[0] if "zebra_hunter" in out1.track["prompts"] else ""
        self.syn003.update(pid=pid, t0=t0, out1=out1)

        # clinician review: rule the hypothesis out; accept the panel-only entries (feeds step 6, FB9)
        decided = t0 + timedelta(days=1)
        panel_only = [e for e in plan1["entries"] if e["label"] == "panel" and not e["rule_items"] and e["panel_items"]]
        dec = ReviewDecision(run_id=out1.run_id, reviewer_id="dr-demo", decided_at=decided,
                             items=[ItemDecision(entry_id=e["entry_id"], decision="accept") for e in panel_only],
                             hypotheses=[HypothesisDecision(hid=h["hid"], decision="rule_out",
                                                            reason="exam and history do not support it",
                                                            reopen_after_days=365)])
        res = writeback.submit_review(self.api, self.ctx, dec, plan1, snap_of(out1))
        rec = record_review(dec, plan1, snap_of(out1), candidates=self.tracker)
        self.syn003["accepted"] = [rec["candidates"]]
        ro = [f for f in self.ctx.factstore.versions(pid) if f.fact_id in res.facts_written
              and f.concept_id == "c.condition" and f.assertion == "absent"]
        say(f"review submitted: rule_out {h['hid']} '{h['name']}', {len(res.facts_written)} facts written, "
            f"rule-out fact {ro[0].fact_id if ro else None}")

        # re-run: the same scripted zebra hunter raises the same hypothesis citing only the old facts
        t1 = t0 + timedelta(days=2)
        _, out2 = self.run("SYN-003", person=pid, label="SYN-003 run 2 (after review)", valid_at=t1, load=False)
        self.syn003["out2"] = out2
        zd = (out2.track["drafts"].get("zebra_hunter") or {}).get("hypotheses", [])
        reraise = [v for v in verification_reasons(out2) if v["reason"] == "reraise_without_new_evidence"]
        still = [x for x in plan_of(out2)["hypotheses"] if "connective tissue" in x["name"]]
        core2 = out2.track["prompts"]["zebra_hunter"].blocks[0] if "zebra_hunter" in out2.track["prompts"] else ""
        ro_line1 = next((ln for ln in core1.splitlines() if ln.startswith("RULED OUT")), "")
        ro_line2 = next((ln for ln in core2.splitlines() if ln.startswith("RULED OUT")), "")
        say(f"run 1 core block: {ro_line1}", f"run 2 core block: {ro_line2}",
            f"run 2 zebra draft hypotheses: {[x['name'] for x in zd]}",
            f"run 2 verification: {[(v['reason'], v['detail']) for v in reraise]}",
            f"run 2 final plan hypotheses: {[x['name'] for x in plan_of(out2)['hypotheses']]}")
        ok = (out1.record.depth == "full" and seats.get(3) == "zebra_hunter" and len(h.get("for", [])) >= 2
              and bool(ro) and bool(reraise) and not still and ro_line2.startswith("RULED OUT by clinician: ")
              and h["name"] in ro_line2)
        return ok, (f"zebra_hunter in seat 3; '{h['name']}' consider with {len(h['for'])} cites; ruled out; "
                    f"re-raise removed by verification ({len(reraise)}); core block shows RULED OUT")

    # ------------------------------------------------------------------ step 3

    def s3_isolation(self):
        if not self.outs:
            raise Blocked("no runs to inspect (earlier steps blocked)")
        lens_ok = True
        for label in ("SYN-007", "SYN-003 run 1"):
            out = self.outs.get(label)
            if out is None:
                continue
            say(f"{label} (run {out.run_id}, depth {out.record.depth}): per-doctor manifests")
            nonces = {}
            for did, pr in out.track["prompts"].items():
                m = pr.manifest
                persona = self.cfg.doctors[did]
                want = ["core", *[b for b in persona.lens if b != "core"]]
                lens_ok &= m["blocks"] == want
                nonces[did] = m["nonce"]
                say(f"  {did:<22} blocks={m['blocks']}  facts={len(m['facts'])} {m['facts'][:8]}"
                    f"{'...' if len(m['facts']) > 8 else ''}  cards={m['cards']}")
            # no doctor prompt contains another doctor's nonce or any rule id (also checked by the scans)
            calls = [c for c in self.pipe.store.calls(out.run_id) if c["role"] == "doctor"]
            rule_ids = [r["rule_id"] for r in self.cfg.rules]
            for c in calls:
                text = (c.get("system") or "") + "\n".join(json.loads(c["blocks"]) if isinstance(c["blocks"], str)
                                                           else c["blocks"])
                me = c["meta"]["doctor_id"] if isinstance(c["meta"], dict) else json.loads(c["meta"])["doctor_id"]
                lens_ok &= not any(n in text for d, n in nonces.items() if d != me)
                lens_ok &= not any(rid in text for rid in rule_ids)
        say("scans per run (isolation / boundary / sensitive):")
        total = 0
        for label, out in self.outs.items():
            n = {k: len(v) for k, v in out.scans.items()}
            total += sum(n.values())
            say(f"  {label:<32} {n}")
        return lens_ok and total == 0, (f"{len(self.outs)} runs scanned, {total} breaches; each doctor saw only "
                                        f"core + its own lens, no foreign nonce, no rule id")

    # ------------------------------------------------------------------ step 5

    def s5_healthy(self):
        s, out = self.run("SYN-006")
        plan = plan_of(out)
        w = plan.get("wellness") or {}
        for sec in ("going_well", "watching", "work_on"):
            say(f"{sec}:")
            for it in w.get(sec) or []:
                say(f"  - {it['text']}  cites={it.get('cites')}")
        refs = [p for e in plan["entries"] for p in e["panel_items"] if p["action_type"] == "referral"]
        seated = [d.split("@")[0] for d in out.record.seats.values()]
        ev = evaluate(out, s["expectations"], self.pipe.store)
        bad = [(r["exp"]["type"], r["detail"]) for r in ev["rows"] if not r["ok"]]
        say(f"mode={out.record.mode} depth={out.record.depth} seated={seated}",
            f"scenario expectations: {ev['must_include_hits']}/{ev['must_include_total']} included, "
            f"{ev['must_not_violations']} must-not violations {bad or ''}")
        ok = all(w.get(sec) for sec in ("going_well", "watching", "work_on")) and not refs and not bad
        return ok, (f"going_well {len(w.get('going_well') or [])}, watching {len(w.get('watching') or [])} "
                    f"(ferritin), work_on {len(w.get('work_on') or [])}; referrals {len(refs)}")

    # ------------------------------------------------------------------ step 6

    def s6_evolves(self):
        if "out2" not in self.syn003:
            raise Blocked("needs the two SYN-003 runs from step 4")
        out1, out2 = self.syn003["out1"], self.syn003["out2"]
        n1 = [n["field"] for n in out1.track["panel_plan"]["needs"]]
        n2 = [n["field"] for n in out2.track["panel_plan"]["needs"]]
        act = next((a for a in out2.needs_activated if a["field"] == FAM), None)
        say(f"run 1 needs: {n1}  activated: {[a['field'] for a in out1.needs_activated]}",
            f"run 2 needs: {n2}  activated: {[a['field'] for a in out2.needs_activated]}",
            f"votes for {FAM}: {self.pipe.needs.votes(FAM)}")
        ok_need = False
        if act:
            concept = self.ctx.registry.get(act["concept_id"])
            jobs = self.ctx.jobs.execute("SELECT status FROM backfill_jobs WHERE concept_id=?",
                                         (act["concept_id"],)).fetchall()
            bf = [e for e in self.api.poll_events(0) if e.type == "backfill_done"
                  and e.payload.get("concept_id") == act["concept_id"]]
            say(f"registry: {act['concept_id']} status={act['registry_status']} live={bool(concept and concept.is_live)}",
                f"backfill: status={act['backfill_status']} jobs={[j[0] for j in jobs]} backfill_done events={len(bf)}")
            ok_need = bool(concept and concept.is_live) and bool(jobs) and act["backfill_status"] in ("done", "incomplete")

        # FB9: the same panel-only item accepted in min_candidate_support runs -> candidate rule
        plan2 = plan_of(out2)
        dec2 = ReviewDecision(run_id=out2.run_id, reviewer_id="dr-demo", decided_at=self.syn003["t0"] + timedelta(days=3),
                              items=[ItemDecision(entry_id=e["entry_id"], decision="accept") for e in plan2["entries"]
                                     if e["label"] == "panel" and not e["rule_items"] and e["panel_items"]])
        self.syn003["accepted"].append(record_review(dec2, plan2, snap_of(out2), candidates=self.tracker)["candidates"])
        s3, out3 = self.run("SYN-003", person="SYN-003-B", label="SYN-003 second person")
        plan3 = plan_of(out3)
        dec3 = ReviewDecision(run_id=out3.run_id, reviewer_id="dr-demo2", decided_at=s3["run_at"] + timedelta(days=1),
                              items=[ItemDecision(entry_id=e["entry_id"], decision="accept") for e in plan3["entries"]
                                     if e["label"] == "panel" and not e["rule_items"] and e["panel_items"]])
        self.syn003["accepted"].append(record_review(dec3, plan3, snap_of(out3), candidates=self.tracker)["candidates"])
        min_sup = int(self.cfg.loop.get("min_candidate_support", 3))
        cands = self.tracker.candidates(min_sup)
        say(f"accepted panel-only keys per run: {self.syn003['accepted']}",
            f"candidates with >= {min_sup} accepting runs: {[(c['key'], c['runs']) for c in cands]}")
        if self.real:
            drafter = self.pipe.llm
        else:
            # scripted test double for the rule-drafting model; the rules team's checker still decides
            drafter = FakeLLM({"rules": [{"match": {"role": "rule_candidate"},
                                          "respond": {"trigger_expr": "age >= 16 and missing(hba1c)",
                                                      "why": "scripted test double"}}]})
        date = self.syn003["t0"].date().isoformat()
        exported, rejected = draft_candidates(self.tracker, self.cfg, drafter, min_sup, date, store_dir=self.export_dir)
        ok_cand = False
        if exported:
            path = self.export_dir / date / "candidate_rules.csv"
            with open(path, newline="") as f:
                rows = list(csv.DictReader(f))
            names = self.cfg.binding.check(rows[0]["trigger_expr"])            # raises if the checker rejects it
            # round trip through the rules team's loader on a scratch copy (the live rule set is never touched)
            d = self.ws / "rules_copy"
            shutil.rmtree(d, ignore_errors=True)
            shutil.copytree(RULES_FIX, d)
            with open(self.export_dir / date / "candidate_action_vocab.csv", newline="") as f:
                vocab = list(csv.DictReader(f))
            for name, row in (("rule_table.csv", rows[0]), ("action_vocab.csv", vocab[0])):
                with open(d / name, "a", newline="") as f:
                    csv.DictWriter(f, fieldnames=list(row)).writerow(row)
            loaded = {r.rule_id for r in self.cfg.binding.load(d)}
            live = {r.rule_id for r in self.cfg.binding.load(RULES_FIX)}
            ok_cand = rows[0]["rule_id"] in loaded and rows[0]["rule_id"] not in live and check_expr(
                self.cfg, rows[0]["trigger_expr"])[0]
            say(f"exported {rows[0]['rule_id']}: trigger_expr={rows[0]['trigger_expr']!r} (variables {sorted(names)}) "
                f"action={vocab[0]['action_types']} {vocab[0]['tests']}",
                f"  -> {path.relative_to(self.ws)}; binding.check ok; loads in a scratch copy of the rule table; "
                f"not in the live rule set")
        say(f"rejected: {[(r['key'], r['reason']) for r in rejected]}")
        detail = (f"{FAM}: {'activated + backfill ran' if ok_need else 'NOT activated'}; candidate rules exported "
                  f"{len(exported)} (checker ok={ok_cand})")
        return ok_need and ok_cand, detail

    # ------------------------------------------------------------------ step 7

    def s7_eval(self):
        p = ROOT / "eval" / "part2" / "run_eval.py"
        if not p.exists():
            raise Blocked("eval/part2/run_eval.py not present yet")
        if self.real:
            self.llm_for("eval")            # BLOCKED without a key, like the other steps
        cmd = [sys.executable, str(p), "--model", self.args.model]
        if self.args.eval_nhanes_n is not None:
            cmd += ["--nhanes-n", str(self.args.eval_nhanes_n)]
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=self.args.eval_timeout)
        lines = (r.stdout or "").splitlines()
        # the verdict, every failing metric row and the runtime line; stderr tail only on a crash
        keep = [ln for ln in lines if ln.startswith("**Overall") or ("| FAIL" in ln) or ln.startswith("scenarios ")]
        tail = keep or lines[-8:]
        if r.returncode not in (0, 1):
            tail += (r.stderr or "").strip().splitlines()[-6:]
        say(f"$ python eval/part2/run_eval.py {' '.join(cmd[2:])}  -> exit {r.returncode}", *tail)
        fails = [ln.split("|")[1].strip() for ln in keep if "| FAIL" in ln]
        if r.returncode != 0:
            return False, f"exit code {r.returncode}; failing metrics: {fails or 'see eval/part2/report.md'}"
        return r.returncode == 0, f"exit code {r.returncode}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", choices=["fake", "real"], default="fake")
    ap.add_argument("--memory", action="store_true", help="use the in-memory fact store instead of FalkorDB")
    ap.add_argument("--allow-cache-only", action="store_true",
                    help="--model real without a key: try anyway, answering from the record/replay cache")
    ap.add_argument("--eval-timeout", type=int, default=1800)
    ap.add_argument("--eval-nhanes-n", type=int, default=None,
                    help="NHANES sample for step 7 (eval default 200; local models need a small one)")
    args = ap.parse_args()

    t_start = time.perf_counter()
    demo = Demo(args)
    prof = f" profile={demo.real_llm.profile.name} {demo.real_llm.profile.model_for('doctor')}" if demo.real else ""
    print(f"Part 2 demo  model={args.model}{' (scripted test doubles, zero tokens)' if args.model == 'fake' else ''}{prof}  "
          f"store={demo.store_kind} namespace={demo.ns}  workspace={demo.ws.relative_to(ROOT)}")
    if demo.store_note:
        print(f"NOTE: {demo.store_note}")
    print()
    steps = [("1. Urgent path: alert row before any LLM call", demo.s1_urgent),
             ("2. Two tracks, one merge: SYN-007 ALT entry kept verbatim and flagged", demo.s2_two_tracks),
             ("4. Rare case: SYN-003 zebra hunter, rule-out, no re-raise without new evidence", demo.s4_rare),
             ("3. Isolation proof: per-doctor manifests, scans all zero", demo.s3_isolation),
             ("5. Healthy tracker: SYN-006 going well / watching / work on, no referral", demo.s5_healthy),
             ("6. Data structure evolves: field activated + backfill; candidate rule passes the checker",
              demo.s6_evolves),
             ("7. Eval report: eval/part2/run_eval.py", demo.s7_eval)]
    try:
        for name, fn in steps:
            print(f"--- {name}")
            t0 = time.perf_counter()
            try:
                ok, detail = fn()
            except Blocked as ex:
                ok, detail = None, str(ex)
            except (LLMUnavailable, CacheMiss) as ex:
                ok, detail = None, f"{type(ex).__name__}: {ex}"
            except subprocess.TimeoutExpired as ex:
                ok, detail = False, f"timed out after {ex.timeout}s"
            except Exception as ex:  # a crash is a failure, with the reason shown
                import traceback
                traceback.print_exc()
                ok, detail = False, f"{type(ex).__name__}: {ex}"
            step(name, ok, detail, time.perf_counter() - t0)
    finally:
        demo.close()

    results.sort(key=lambda r: r[0])
    failed = [r for r in results if r[1] == "FAIL"]
    blocked = [r for r in results if r[1] == "BLOCKED"]
    total = time.perf_counter() - t_start
    print("=" * 78)
    print(f"SUMMARY  model={args.model}  store={demo.store_kind}  runtime {total:.1f}s")
    for name, status, detail, secs in results:
        print(f"  [{status:<7}] {name} ({secs:.1f}s)")
    print(f"{len(results) - len(failed) - len(blocked)} passed, {len(failed)} failed, {len(blocked)} blocked"
          + (f"  (blocked: {', '.join(r[0].split('.')[0] for r in blocked)})" if blocked else ""))
    if args.model == "fake":
        print("Model outputs in this run are scripted test doubles: the demo checks mechanics, not clinical quality.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
