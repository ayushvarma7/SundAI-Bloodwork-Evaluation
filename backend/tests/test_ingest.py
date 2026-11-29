import asyncio

import pytest

from app.cases.ingest import egfr_ckd_epi_2021, ingest_any


def ingest(payload):
    return asyncio.run(ingest_any(payload, save=False))


def test_freeform_nhanes_record():
    cases, warnings = ingest({"cases": [{"SEQN": 93711, "RIDAGEYR": 61, "RIAGENDR": 2, "hba1c_pct": 8.4,
                                         "told_diabetes": 1, "rx_drugs": "METFORMIN; LISINOPRIL",
                                         "urine_alb_creat_mg_g": 45, "cohort_note": "x"}]})
    c = cases[0]
    assert c.case_id.startswith("nhanes-93711") and c.source == "nhanes:93711"
    assert c.patient.sex == "F" and c.patient.age == 61 and c.patient.has_diabetes is True
    assert c.patient.medications == ["METFORMIN", "LISINOPRIL"]
    assert {l.name for l in c.labs} == {"hba1c", "uacr"}
    assert c.extra == {"cohort_note": "x"}


def test_list_and_patients_wrappers():
    assert len(ingest([{"a1c": 6.0}, {"fpg": 110}])[0]) == 2
    assert len(ingest({"patients": [{"hba1c": 6.0}]})[0]) == 1


def test_lab_containers():
    cases, _ = ingest({"id": "X1", "labs": {"HbA1c": 7.2, "Ferritin": {"value": 80, "unit": "ng/mL"}},
                       "results": [{"test": "LDL", "result": "130 mg/dL"}]})
    labs = {l.name: l for l in cases[0].labs}
    assert labs["hba1c"].value == 7.2 and labs["ldl_c"].value == 130
    assert labs["ferritin"].unit == "ng/mL"            # unknown name kept inside a labs container
    assert cases[0].case_id == "x1"


def test_unit_conversions():
    cases, warnings = ingest({"fasting_glucose": 7.0, "hba1c": 53})
    labs = {l.name: l.value for l in cases[0].labs}
    assert labs["fasting_glucose"] == pytest.approx(126.1, abs=0.1)
    assert labs["hba1c"] == pytest.approx(7.0, abs=0.1)
    assert any("mmol" in w for w in warnings)


def test_egfr_computed():
    assert egfr_ckd_epi_2021(1.1, 61, "F") == pytest.approx(57, abs=2)
    cases, _ = ingest({"age": 61, "sex": "female", "creatinine": 1.1})
    assert any(l.name == "egfr" and l.raw_name == "computed:ckd-epi-2021" for l in cases[0].labs)


def test_bp_averaged_and_nested_patient():
    cases, _ = ingest({"patient": {"age": 50, "BPXOSY1": 130, "BPXOSY2": 134}, "hba1c": 5.5})
    assert cases[0].patient.sbp == 132


def test_no_labs_is_skipped():
    cases, warnings = ingest({"name": "nobody", "age": 40})
    assert cases == [] and any("no lab values" in w for w in warnings)


def test_expected_actions_passthrough():
    cases, _ = ingest({"hba1c": 7, "expected_actions": [{"action_type": "REPEAT_TEST", "target": "hba1c",
                                                         "timeframe_days": 14}]})
    assert cases[0].expected_actions[0].target == "hba1c"
