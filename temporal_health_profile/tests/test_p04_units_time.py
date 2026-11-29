"""Phase 4: unit normalization and time expressions."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from accum import units
from accum.models import TimePrecision
from accum.timeparse import resolve

pytestmark = pytest.mark.unit


def test_u1_glucose():
    n = units.normalize("c.glucose", 100, "mg/dL", "mmol/L")
    assert n.value == pytest.approx(5.55, rel=0.01) and n.unit == "mmol/L"
    assert n.original_value == "100" and n.original_unit == "mg/dL"


def test_u2_hba1c():
    assert units.convert("c.hba1c", 6.5, "%", "mmol/mol") == pytest.approx(48, abs=1)
    n = units.normalize("c.hba1c", 6.5, "%", "mmol/mol")
    assert n.value == pytest.approx(48, abs=1)


def test_u3_creatinine():
    assert units.normalize("c.creatinine", 1.0, "mg/dL", "umol/L").value == pytest.approx(88.4)


def test_u4_unknown_unit_flagged_not_dropped():
    n = units.normalize("c.ldl_c", 3.1, "furlongs", "mmol/L")
    assert n.value == 3.1 and n.unit is None and "unit_unnormalized" in n.flags


def test_u5_ldl_both_units_agree():
    a = units.normalize("c.ldl_c", 162, "mg/dL", "mmol/L").value
    b = units.normalize("c.ldl_c", 4.19, "mmol/L", "mmol/L").value
    assert a == pytest.approx(b, rel=0.01)


def test_t1_since_march():
    w = resolve("since March", datetime(2025, 6, 10, tzinfo=timezone.utc))
    assert w.start == datetime(2025, 3, 1, tzinfo=timezone.utc) and w.end is None
    assert w.precision == TimePrecision.MONTH


def test_t2_past_12_months():
    w = resolve("past 12 months", datetime(2018, 5, 1, tzinfo=timezone.utc))
    assert (w.start, w.end) == (datetime(2017, 5, 1, tzinfo=timezone.utc), datetime(2018, 5, 1, tzinfo=timezone.utc))
    assert w.precision == TimePrecision.APPROXIMATE


def test_t3_few_years_ago_is_approximate():
    w = resolve("a few years ago", datetime(2025, 6, 10, tzinfo=timezone.utc))
    assert w.precision == TimePrecision.APPROXIMATE
    assert w.precision != TimePrecision.DAY
    assert w.start < w.end <= datetime(2025, 6, 10, tzinfo=timezone.utc)


def test_extra_time_forms():
    ref = datetime(2025, 6, 10, tzinfo=timezone.utc)
    assert resolve("in 2019", ref).precision == TimePrecision.YEAR
    assert resolve("until 2019", ref).end == datetime(2020, 1, 1, tzinfo=timezone.utc)
    assert resolve("from age 20", ref, dob=datetime(1970, 5, 20, tzinfo=timezone.utc)).start.year == 1990
    w = resolve("over the weekend", datetime(2024, 6, 2, tzinfo=timezone.utc))
    assert w.precision == TimePrecision.APPROXIMATE and (datetime(2024, 6, 2, tzinfo=timezone.utc) - w.start).days == 7
    assert resolve("2023-08-14", ref).precision == TimePrecision.DAY
    assert resolve("in July", datetime(2024, 8, 5, tzinfo=timezone.utc)).start == datetime(2024, 7, 1, tzinfo=timezone.utc)
