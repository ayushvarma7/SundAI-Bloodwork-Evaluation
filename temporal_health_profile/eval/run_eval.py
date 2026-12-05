"""Phase 13: one command that proves Part 1 works and is clean.

    python eval/run_eval.py                # all metrics; exits nonzero if any metric fails or cannot run
    python eval/run_eval.py --skip-llm     # deterministic metrics only; LLM metrics reported as SKIPPED

Writes eval/report.md (one row per metric, threshold from config.yaml, pass/fail).
"""
from __future__ import annotations

import argparse
import itertools
import sys
import time
import traceback
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from accum import audit, config  # noqa: E402
from accum.backfill import run_backfill  # noqa: E402
from accum.context import Context  # noqa: E402
from accum.firewall import load_masks  # noqa: E402
from accum.ingest.structured.nhanes_split import eval_sample  # noqa: E402
from accum.fixtures import load_patient, load_spec, match, put_documents  # noqa: E402
from accum.ingest.structured.nhanes import NhanesMapper, _blank, load_mapping, read_csv  # noqa: E402
from accum.ingest.unstructured.notes import NotesExtractor  # noqa: E402
from accum.llm_cache import CacheMiss, LLMRefused, LLMUnavailable  # noqa: E402
from accum.models import now_utc  # noqa: E402
from accum.part2_api import Part2API  # noqa: E402
from accum.pipeline import commit, ingest_nhanes_rows  # noqa: E402
from accum.registry.store import FieldProposal  # noqa: E402

PATIENTS = ["SYN-001", "SYN-002", "SYN-003", "SYN-004", "SYN-005"]
TICK = FieldProposal(name="tick_exposure", aliases=["tick bite", "tick contact"], kind="event",
                     value_type={"status": ["present", "absent", "unknown"], "date": "optional", "location": "optional"},
                     description="Documented or patient-reported tick bite, or time spent in tick habitat.")
LLM_ERRORS = (CacheMiss, LLMUnavailable, LLMRefused)


def _p1_profile():
    """The active Part 1 model profile (A2A_LLM_PROFILE / config.yaml llm.profile, ADR P2-013)."""
    from accum.llm_cache import part1_profile_cfg
    from accum.llm_router import resolve_profile

    return resolve_profile(part1_profile_cfg(), required_tiers=("default",))


@dataclass
class Row:
    metric: str
    source: str
    threshold: str
    value: str = ""
    status: str = "NOT RUN"  # PASS | FAIL | NOT RUN | SKIPPED
    note: str = ""
    llm: bool = False


class Runner:
    def __init__(self, args):
        self.args = args
        self.stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        self.base = config.resolve_path(f"var/eval_runs/{self.stamp}")
        self.contexts: list[Context] = []
        self.t = config.get("eval.thresholds")

    def ctx(self, name: str, **kw) -> Context:
        c = Context.create(workspace=self.base / name, namespace=f"ev{self.stamp[-6:]}{name}{uuid.uuid4().hex[:4]}", **kw)
        self.contexts.append(c)
        return c

    def cleanup(self):
        if self.args.keep:
            return
        for c in self.contexts:
            try:
                c.factstore.drop_namespace()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ deterministic metrics

    def nhanes(self, rows_out: list[Row]):
        r_rt = Row("NHANES round-trip accuracy", "N2", f"{self.t['nhanes_roundtrip_pct_within_1pct']}% within 1%")
        r_zero = Row("Missing-as-zero count", "N3", f"{self.t['missing_as_zero_count']}")
        rows_out += [r_rt, r_zero]
        recipe = yaml.safe_load((ROOT / "tests/fixtures/nhanes_sample_recipe.yaml").read_text())
        csv_path = config.resolve_path(recipe["csv"])
        if not csv_path.exists():
            r_rt.note = r_zero.note = "NHANES CSV missing: run scripts/build_nhanes_2017_2020.py"
            return None
        header, rows = read_csv(csv_path)
        sample = eval_sample(rows, self.args.nhanes_n or recipe["size"], recipe, self.args.nhanes_split)  # ADR P2-014
        ctx = self.ctx("nhanes")
        t0 = time.perf_counter()
        ingest_nhanes_rows(ctx, sample, header)
        secs = time.perf_counter() - t0
        from tests.nhanes_helpers import compare_row

        mapper = NhanesMapper()
        total = ok = zeros = 0
        for row in sample:
            pid = mapper.patient_id(row)
            latest = {}
            for f in ctx.factstore.versions(pid):
                if f.fact_id not in latest or f.version > latest[f.fact_id].version:
                    latest[f.fact_id] = f
            facts = [f for f in latest.values() if f.superseded_at is None]
            rebuilt = mapper.rebuild_row(facts)
            problems = compare_row(mapper, row, rebuilt)
            n_values = sum(1 for col, spec in mapper.cols.items()
                           if not spec.get("ignore") and spec.get("role") not in ("patient_id", "row_attribute", "survey_meta")
                           and not _blank(row.get(col)))
            total += n_values
            ok += n_values - len(problems)
            for f in facts:
                col = f.attributes.get("source_column")
                if col and _blank(row.get(col)) and (f.value == 0 or f.assertion == "absent"):
                    zeros += 1
        pct = 100.0 * ok / max(total, 1)
        r_rt.value = f"{pct:.2f}% of {total} values ({len(sample)} adults, {secs:.1f} s)"
        r_rt.status = "PASS" if pct >= self.t["nhanes_roundtrip_pct_within_1pct"] else "FAIL"
        r_zero.value = str(zeros)
        r_zero.status = "PASS" if zeros <= self.t["missing_as_zero_count"] else "FAIL"
        ctx.evalstore.set_meta("nhanes_sample", {"n": len(sample), "seed": recipe["seed"], "strata": recipe["strata"],
                                                 "split": self.args.nhanes_split})
        return ctx

    def order_invariance(self, rows_out):
        r = Row("Order invariance", "K4", self.t["order_invariance"])
        rows_out.append(r)
        ctx = self.ctx("order", factstore="memory")
        load_patient(ctx, "SYN-001", order="forward", patient_id="FWD")
        load_patient(ctx, "SYN-001", order="reverse", patient_id="REV")

        def sig(views):
            return sorted(repr((v.fact.concept_id, v.fact.subject, v.fact.assertion, repr(v.fact.value), v.fact.unit,
                                v.fact.valid_from, v.fact.valid_to, v.retracted, v.closed)) for v in views)

        same = sig(ctx.views.current("FWD")) == sig(ctx.views.current("REV"))
        for c in {f.concept_id for f in ctx.factstore.versions("FWD")}:
            same &= sig(ctx.views.timeline("FWD", c)) == sig(ctx.views.timeline("REV", c))
        r.value = "identical" if same else "different"
        r.status = "PASS" if same else "FAIL"

    def sprawl(self, rows_out):
        r = Row("Schema sprawl (concepts per real concept)", "D2", f"<= {self.t['schema_sprawl_ratio']}")
        rows_out.append(r)
        ctx = self.ctx("sprawl", factstore="memory")
        data = yaml.safe_load((ROOT / "tests/fixtures/synonym_proposals.yaml").read_text())
        created = set()
        for p in data["proposals"]:
            res = ctx.registry.add(FieldProposal(**p["proposal"]), created_by="extractor:notes_llm@1",
                                   initial_status="provisional")
            if res.status in ("provisional", "active"):
                created.add(res.concept_id)
        ratio = len(created) / len(data["real_concepts"])
        r.value = f"{ratio:.2f} ({len(created)} concepts for {len(data['real_concepts'])} real, 20 phrasings)"
        r.status = "PASS" if ratio <= self.t["schema_sprawl_ratio"] else "FAIL"

    def firewall_and_bias(self, rows_out, product: Context | None):
        r_fw = Row("Firewall audit", "F1-F3", f"{self.t['firewall_leaks']} leaks")
        r_bias = Row("Bias audit", "F4-F10", "all pass")
        rows_out += [r_fw, r_bias]
        recipe = yaml.safe_load((ROOT / "tests/fixtures/nhanes_sample_recipe.yaml").read_text())
        csv_path = config.resolve_path(recipe["csv"])
        if product is None or not csv_path.exists():
            r_fw.note = r_bias.note = "NHANES CSV missing"
            return
        header, rows = read_csv(csv_path)
        sample = eval_sample(rows, self.args.nhanes_n or recipe["size"], recipe, self.args.nhanes_split)  # ADR P2-014
        masks = load_masks(ROOT / "tests/fixtures/firewall_masks.yaml", load_mapping())
        details, leaks_total, ok = [], 0, True
        prod_facts = {f.fact_id: f for f in product.factstore.all_versions()}
        for name, mask in masks.items():
            m = self.ctx(f"mask_{name}", mask=mask)
            ingest_nhanes_rows(m, sample, header)
            leaks, held = audit.firewall_leaks(m, mask)
            expected = sum(1 for f in prod_facts.values() if mask.withholds(f, product.rawstore.get(f.provenance.doc_id)))
            changed = sum(1 for fid, f in ((f.fact_id, f) for f in m.factstore.all_versions())
                          if fid not in prod_facts or (prod_facts[fid].value, prod_facts[fid].valid_from) != (f.value, f.valid_from))
            leaks_total += leaks + changed + abs(held - expected)
            details.append(f"{name}: leaks={leaks}, withheld={held}/{expected}, unmasked changed={changed}")
        r_fw.value = f"{leaks_total} ({'; '.join(details)})"
        r_fw.status = "PASS" if leaks_total <= self.t["firewall_leaks"] else "FAIL"
        load_patient(product, "SYN-001")  # adds a note-derived reference range for F10
        rep = audit.bias_audit(product)
        r_bias.value = ", ".join(f"{c.id} {'ok' if c.passed else 'FAIL'}" for c in rep.checks) + " (F6 in test suite)"
        r_bias.note = " | ".join(f"{c.id}: {c.detail}" for c in rep.checks)
        r_bias.status = "PASS" if rep.passed else "FAIL"

    # ------------------------------------------------------------------ LLM metrics

    def extraction(self, rows_out):
        r_pr = Row("Extraction precision / recall", "E1",
                   f">= {self.t['extraction_precision']} / >= {self.t['extraction_recall']}", llm=True)
        r_neg = Row("Negation and family-history accuracy", "E2, E3", "100% on fixtures", llm=True)
        rows_out += [r_pr, r_neg]
        if self.args.skip_llm:
            return
        ctx = self.ctx("extract")
        tp = fp = fn = 0
        all_facts = {}
        try:
            for p in PATIENTS:
                spec = load_spec(p)
                lp = put_documents(ctx, spec)
                ex = ctx.extras.setdefault("notes_extractor", NotesExtractor(ctx))
                facts = []
                for k in sorted(lp.order, key=lambda k: lp.docs[k].authored_at):
                    out = ex.extract(lp.docs[k])
                    commit(ctx, lp.docs[k], out.facts, out.corrections, at=lp.docs[k].received_at, embed=True)
                    facts += out.facts
                m = match(spec, facts, ctx.registry, {k: d.doc_id for k, d in lp.docs.items()})
                tp, fp, fn = tp + m["tp"], fp + m["fp"], fn + m["fn"]
                all_facts[p] = facts
        except LLM_ERRORS as ex:
            r_pr.note = r_neg.note = f"LLM unavailable: {type(ex).__name__}"
            return
        precision, recall = tp / max(tp + fp, 1), tp / max(tp + fn, 1)
        r_pr.value = f"{precision:.3f} / {recall:.3f} (tp={tp}, fp={fp}, fn={fn})"
        r_pr.status = "PASS" if precision >= self.t["extraction_precision"] and recall >= self.t["extraction_recall"] else "FAIL"
        f1, f2 = all_facts["SYN-001"], all_facts["SYN-002"]
        name = lambda f: (f.value or {}).get("name", "") if isinstance(f.value, dict) else ""  # noqa: E731
        cases = {
            "rash absent (SYN-001)": any(f.concept_id == "c.rash" and f.assertion == "absent" for f in f1),
            "breast lumps absent (SYN-002)": any(f.concept_id == "c.breast_lump" and f.assertion == "absent" for f in f2),
            "no personal cancer (SYN-002)": any(f.concept_id == "c.condition" and f.subject == "patient"
                                                and f.assertion == "absent" and "cancer" in name(f) for f in f2),
            "mother breast cancer is family (SYN-002)": any(
                f.concept_id == "c.condition" and f.subject == "family_member" and "mother" in (f.relation or "").lower()
                and "breast" in name(f) for f in f2),
            "aunt ovarian cancer is family (SYN-002)": any(
                f.concept_id == "c.condition" and f.subject == "family_member" and "aunt" in (f.relation or "").lower()
                and "ovarian" in name(f) for f in f2),
            "patient has no breast cancer fact (SYN-002)": not any(
                f.concept_id == "c.condition" and f.subject == "patient" and f.assertion == "present"
                and "breast" in name(f) for f in f2),
        }
        acc = sum(cases.values()) / len(cases)
        r_neg.value = f"{acc:.0%} ({sum(cases.values())}/{len(cases)})"
        r_neg.note = "; ".join(k for k, v in cases.items() if not v)
        r_neg.status = "PASS" if acc >= self.t["negation_family_accuracy"] else "FAIL"

    def backfill(self, rows_out):
        r_rec = Row("Backfill recall on fixtures", "B1, B4", f"{self.t['backfill_recall']:.0%}", llm=True)
        r_abs = Row("False-absent count", "B3", f"{self.t['false_absent_count']}", llm=True)
        rows_out += [r_rec, r_abs]
        if self.args.skip_llm:
            return
        ctx = self.ctx("backfill")
        for p in ("SYN-001", "SYN-002", "SYN-004"):
            load_patient(ctx, p)
        Part2API(ctx).request_fields([TICK], requested_by="part2:eval", reason="eval")
        try:
            run_backfill(ctx, "c.tick_exposure", patients=["SYN-001", "SYN-002", "SYN-004"])
        except LLM_ERRORS as ex:
            r_rec.note = r_abs.note = f"LLM unavailable: {type(ex).__name__}"
            return
        tick = lambda pid: [f for f in ctx.factstore.versions(pid) if f.concept_id == "c.tick_exposure"]  # noqa: E731
        b1 = any(f.assertion == "present" and f.valid_from and f.valid_from.date().isoformat() <= "2024-06-02"
                 for f in tick("SYN-001"))
        b4 = any(f.assertion == "absent" and f.provenance.span for f in tick("SYN-004"))
        recall = (b1 + b4) / 2
        r_rec.value = f"{recall:.0%} (B1 {'hit' if b1 else 'miss'}, B4 {'hit' if b4 else 'miss'})"
        r_rec.status = "PASS" if recall >= self.t["backfill_recall"] else "FAIL"
        false_abs = len(tick("SYN-002")) + sum(1 for f in tick("SYN-001") if f.assertion == "absent")
        r_abs.value = str(false_abs)
        r_abs.status = "PASS" if false_abs <= self.t["false_absent_count"] else "FAIL"

    def stability(self, rows_out):
        r = Row("Extraction stability (Jaccard)", "E7", f">= {self.t['extraction_stability_jaccard']}", llm=True)
        rows_out.append(r)
        if self.args.skip_llm:
            return
        keysets = []
        try:
            for i in range(self.args.stability_runs):
                ctx = self.ctx(f"stab{i}")
                ex = NotesExtractor(ctx)
                keys = set()
                for p in PATIENTS:
                    lp = put_documents(ctx, load_spec(p))
                    for k in sorted(lp.order, key=lambda k: lp.docs[k].authored_at):
                        out = ex.extract(lp.docs[k], mode="off")
                        commit(ctx, lp.docs[k], out.facts, out.corrections, at=lp.docs[k].received_at)
                        keys |= {(p, ctx.registry.get(f.concept_id).name.lower(), f.assertion, f.subject) for f in out.facts}
                keysets.append(keys)
        except LLM_ERRORS as ex:
            r.note = f"LLM unavailable: {type(ex).__name__}"
            return
        js = [len(a & b) / max(len(a | b), 1) for a, b in itertools.combinations(keysets, 2)]
        r.value = f"min {min(js):.3f} over {len(js)} pairs ({self.args.stability_runs} uncached runs)"
        r.status = "PASS" if min(js) >= self.t["extraction_stability_jaccard"] else "FAIL"

    # ------------------------------------------------------------------ report

    def run(self) -> int:
        rows: list[Row] = []
        started = now_utc()
        try:
            product = self.nhanes(rows)
            self.extraction(rows)
            self.order_invariance(rows)
            self.backfill(rows)
            self.sprawl(rows)
            self.stability(rows)
            self.firewall_and_bias(rows, product)
        except Exception:  # noqa: BLE001
            rows.append(Row("Runner error", "-", "-", traceback.format_exc(limit=3).replace("\n", " "), "FAIL"))
        finally:
            self.cleanup()
        for r in rows:
            if r.status == "NOT RUN" and r.llm and self.args.skip_llm:
                r.status, r.note = "SKIPPED", "--skip-llm"
        order = ["N2", "N3", "E1", "E2, E3", "K4", "B1, B4", "B3", "D2", "E7", "F1-F3", "F4-F10"]
        rows.sort(key=lambda r: order.index(r.source) if r.source in order else 99)
        failed = [r for r in rows if r.status in ("FAIL", "NOT RUN")]
        lines = [
            "# Part 1 evaluation report",
            "",
            f"Generated {started.strftime('%Y-%m-%d %H:%M UTC')} by `python eval/run_eval.py"
            + (" --skip-llm" if self.args.skip_llm else "") + "`. "
            f"LLM: profile `{_p1_profile().name}`, `{_p1_profile().model_for('default')}` "
            f"(cache mode `{config.get('llm.cache_mode')}`). "
            f"Embedder: `{config.get('embedder.model')}`. NHANES split: `{self.args.nhanes_split}` (ADR P2-014). "
            "Thresholds from `config.yaml`.",
            "",
            f"**Overall: {'PASS' if not failed else 'FAIL'}**"
            + (f" ({len(failed)} metric(s) failed or not run)" if failed else ""),
            "",
            "| Metric | Source test | Threshold | Value | Status |",
            "|---|---|---|---|---|",
        ]
        for r in rows:
            lines.append(f"| {r.metric} | {r.source} | {r.threshold} | {r.value or '-'} | {r.status} |")
        notes = [r for r in rows if r.note]
        if notes:
            lines += ["", "## Notes", ""]
            lines += [f"- **{r.metric}**: {r.note}" for r in notes]
        lines += ["", "Synthea is not ingested (optional source); any future Synthea data is excluded from reasoning "
                  "metrics by rule (F8).", ""]
        prof = _p1_profile()
        out = ROOT / "eval" / "report.md" if prof.backend == "anthropic" else ROOT / "var" / "eval" / prof.name / "report.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(lines))
        print("\n".join(lines))
        return 1 if failed else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skip-llm", action="store_true", help="report LLM metrics as SKIPPED instead of NOT RUN")
    ap.add_argument("--stability-runs", type=int, default=3)
    ap.add_argument("--nhanes-n", type=int, default=None, help="override the sample size from the recipe")
    ap.add_argument("--nhanes-split", choices=["test", "valid"], default="test",
                    help="NHANES split to sample from (ADR P2-014): test for reported numbers, valid for selection")
    ap.add_argument("--keep", action="store_true", help="keep the eval graphs and workspace")
    return Runner(ap.parse_args(argv)).run()


if __name__ == "__main__":
    sys.exit(main())
