from app.evaluation.metrics import case_metrics, f1, fleiss_from_counts, fleiss_kappa_binary, jaccard
from app.models import Action, Plan


def plan(*keys_days):
    acts = [Action(rank=i + 1, action_type=k.split(":")[0], target=k.split(":")[1], description="d",
                   priority="high", timeframe_days=d, rationale="r", citations=[])
            for i, (k, d) in enumerate(keys_days)]
    return Plan(summary="s", findings=[], actions=acts, patient_message="p", uncertainty_notes="")


def test_jaccard_and_f1():
    assert jaccard(set(), set()) == 1.0
    assert jaccard({"a", "b"}, {"b", "c"}) == 0.333
    assert f1({"a"}, {"a", "b"}) == 0.667
    assert f1({"x"}, {"a"}) == 0.0


def test_fleiss_identical_is_one():
    assert fleiss_kappa_binary([{"a", "b", "c"}] * 5) == 1.0


def test_fleiss_hand_computed():
    # [included, excluded] per item, 5 raters: P̄ = 0.7, Pe = 0.5 -> kappa = 0.4
    assert fleiss_from_counts([[5, 0], [0, 5], [3, 2], [2, 3]], 5) == 0.4


def test_fleiss_needs_two_items():
    assert fleiss_kappa_binary([{"a"}, {"a"}]) is None


def test_case_metrics_disagreements():
    ref = plan(("REPEAT_TEST:hba1c", 14), ("MONITOR:uacr", 365))
    docs = {"d1": plan(("REPEAT_TEST:hba1c", 14), ("MONITOR:uacr", 365)),
            "d2": plan(("REPEAT_TEST:hba1c", 30)),
            "d4": plan(("REPEAT_TEST:hba1c", 60))}
    m, dis = case_metrics(ref, docs, {"REPEAT_TEST:hba1c"})
    assert m["f1_vs_reference"] == {"d1": 1.0, "d2": 0.667, "d4": 0.667}
    assert m["timeframe_spread_days"] == 46
    assert m["top_priority_agreement"] == 1.0
    assert dis == [{"action_key": "MONITOR:uacr", "included_by": ["d1"], "excluded_by": ["d2", "d4"],
                    "timeframes": {"d1": 365, "d2": None, "d4": None}}]
