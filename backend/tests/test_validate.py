from app.models import Action, Chunk, Citation, Plan
from app.rag.validate import check_citation, validate_plan

CH = Chunk(chunk_id="D:p1:c0", doc_id="D", doc_title="T", page_start=1, page_end=1,
           text="HbA1c ≥6.5% should be confirmed by repeat testing — unless symptoms are present.")
BY_ID = {CH.chunk_id: CH}


def cit(quote, cid="D:p1:c0"):
    return Citation(chunk_id=cid, quote=quote)


def test_exact_and_normalised_quotes():
    assert check_citation(cit("should be confirmed by repeat testing"), BY_ID)
    assert check_citation(cit("HbA1c >=6.5%   should be\nconfirmed"), BY_ID)
    assert check_citation(cit("repeat testing - unless symptoms"), BY_ID)


def test_invalid_quotes():
    assert not check_citation(cit("metformin is first-line therapy for everyone"), BY_ID)
    assert not check_citation(cit("should be confirmed", cid="OTHER:p1:c0"), BY_ID)
    assert not check_citation(cit("   "), BY_ID)


def test_validate_plan_fills_metadata_and_flags_language():
    a = Action(rank=1, action_type="REPEAT_TEST", target="hba1c", description="Repeat the test.",
               priority="high", timeframe_days=14, rationale="r",
               citations=[cit("confirmed by repeat testing"), cit("made up", cid="X")])
    plan = Plan(summary="s", findings=[], actions=[a], uncertainty_notes="",
                patient_message="You have diabetes, please repeat the test.")
    v = validate_plan(plan, BY_ID)
    assert v.citation_coverage == 1.0 and v.citation_validity == 0.5
    assert v.invalid_citations == ["X"]
    assert v.diagnostic_language_hits == ["You have"]
    assert a.citations[0].doc_title == "T" and a.citations[0].page == 1
