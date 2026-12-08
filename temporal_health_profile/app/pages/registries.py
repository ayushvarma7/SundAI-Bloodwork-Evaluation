"""Part 2 registries page (designdoc2 P2-13, P2-14 FB7-FB11): vocabulary proposals (approve / reject), proposed
cards and card relevance, rule-candidate and applicability exports for the rules team, and panel statistics."""
from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402
import yaml  # noqa: E402

from act.review.ui_common import get_workspace, reload_config  # noqa: E402


def export_files(export_dir: Path) -> list[Path]:
    return sorted(export_dir.glob("*/*.csv"), reverse=True) if export_dir.exists() else []


def proposed_cards(directory: Path) -> list[dict]:
    if not directory.exists():
        return []
    return [yaml.safe_load(p.read_text()) | {"_path": str(p)} for p in sorted(directory.glob("*.yaml"))]


def render_vocab(ws) -> None:
    st.subheader("Vocabulary proposals")
    reg = ws.vocab
    opened = reg.open()
    if not opened:
        st.markdown("_no open proposals_")
    for p in opened:
        pid = p["proposal_id"]
        with st.container(border=True):
            st.markdown(f"**#{pid} {p['kind']}** `{p['value']}`" + (f" · family {p['family']}" if p["family"] else "")
                        + f" · from {p['source'] or '?'} · {p['proposal_reason'] or ''}")
            c1, c2, c3 = st.columns([1, 1, 3])
            why = c3.text_input("Reject reason", key=f"vocab_reason_{pid}")
            if c1.button("Approve", key=f"vocab_approve_{pid}"):
                reg.approve(pid, "ui:reviewer")
                reload_config()
                st.rerun()
            if c2.button("Reject", key=f"vocab_reject_{pid}"):
                if not why.strip():
                    st.error("A reason is required to reject.")
                else:
                    reg.reject(pid, "ui:reviewer", why.strip())
                    st.rerun()
    rows = reg.all()
    if rows:
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)


def render_cards(ws) -> None:
    st.subheader("Proposed cards")
    cards = proposed_cards(ws.proposed_cards_dir)
    if not cards:
        st.markdown("_none_")
    for c in cards:
        st.markdown(f"**{c.get('card_id')}** · {c.get('domain')} · status `{c.get('status')}` · proposed by "
                    f"{c.get('proposed_by')} on {c.get('proposed_at')}")
        st.markdown(f"> {c.get('text')}")
        st.caption(f"Source: {c.get('source')} · file {c['_path']} (activate by moving it into config/cards/)")
    st.subheader("Card relevance")
    stats = ws.card_feedback.stats()
    if stats:
        st.dataframe(pd.DataFrame([{"card_id": k, **v} for k, v in stats.items()]), use_container_width=True,
                     hide_index=True)
    else:
        st.markdown("_no card feedback yet_")


def render_exports(ws) -> None:
    st.subheader("Rule candidates (FB9)")
    min_support = int(ws.cfg.loop.get("min_candidate_support", 3))
    cands = ws.candidates.candidates(1)
    if cands:
        st.dataframe(pd.DataFrame([{**c, "eligible": c["runs"] >= min_support} for c in cands]),
                     use_container_width=True, hide_index=True)
    else:
        st.markdown("_no accepted panel-only items yet_")
    if st.button(f"Draft and export candidates (at least {min_support} runs)", key="draft_candidates"):
        from accum.models import now_utc
        from act.feedback.rule_candidates import draft_candidates
        from act.llm.fake import FakeLLM

        llm = FakeLLM()
        try:
            from act.llm.client import RealLLM
            real = RealLLM(ws.cfg.models)
            if real.available():        # the active profile (A2A_LLM_PROFILE) can answer: Claude, or a free model
                llm = real
        except Exception as ex:  # noqa: BLE001
            st.warning(f"Real model unavailable ({ex}); using the fake model.")
        exported, rejected = draft_candidates(ws.candidates, ws.cfg, llm, min_support, now_utc().date().isoformat(),
                                              ws.export_dir)
        st.session_state["cand_result"] = {"exported": exported, "rejected": rejected}
    if st.session_state.get("cand_result"):
        st.json(st.session_state["cand_result"], expanded=False)
    st.subheader("Exports for the rules team (FB8, FB9)")
    files = export_files(ws.export_dir)
    if not files:
        st.markdown("_no exports yet_")
    for p in files:
        with st.expander(f"{p.parent.name} / {p.name}"):
            with open(p, newline="") as f:
                rows = list(csv.DictReader(f))
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
            st.download_button("Download", p.read_bytes(), file_name=p.name, key=f"dl_{p.parent.name}_{p.name}")


def render_stats(ws) -> None:
    from act.feedback.stats import panel_stats

    st.subheader("Panel statistics (FB11)")
    st.markdown(panel_stats(ws.store, ws.workdir / "reports" / "panel_stats.md"))


def main() -> None:
    st.set_page_config(page_title="Registries · Temporal Health Profile", layout="wide")
    ws = get_workspace()
    st.title("Part 2 registries and feedback")
    t1, t2, t3, t4 = st.tabs(["Vocabulary", "Cards", "Rule feedback exports", "Panel stats"])
    with t1:
        render_vocab(ws)
    with t2:
        render_cards(ws)
    with t3:
        render_exports(ws)
    with t4:
        render_stats(ws)


if __name__ == "__main__":
    main()
