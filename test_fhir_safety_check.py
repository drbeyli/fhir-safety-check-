from datetime import date
from pathlib import Path

from fhir_safety_check import (
    active_medications,
    age_on,
    check_safety,
    latest_results,
    load_bundle,
    resources_by_type,
)

SAMPLE = Path(__file__).with_name("sample_bundle.json")


def test_sample_bundle_flags_four_high_findings():
    resources = resources_by_type(load_bundle(SAMPLE))
    findings = check_safety(active_medications(resources), latest_results(resources))
    assert [f.rule for f in findings] == [
        "metformin-egfr", "hyperkalaemia", "statin-cyp3a4", "severe-hypertension",
    ]
    assert all(f.severity == "HIGH" for f in findings)


def test_metformin_caution_between_30_and_45():
    findings = check_safety({"metformin"}, {"egfr": 40})
    assert len(findings) == 1
    assert findings[0].severity == "CAUTION"


def test_normal_results_raise_no_findings():
    meds = {"metformin", "lisinopril", "simvastatin"}
    results = {"egfr": 75, "potassium": 4.4, "systolic": 128, "diastolic": 78}
    assert check_safety(meds, results) == []


def test_age_is_calculated_on_birthday_boundary():
    assert age_on("1954-03-12", date(2026, 3, 11)) == 71
    assert age_on("1954-03-12", date(2026, 3, 12)) == 72


# --- Rule 5: tirzepatide dose interval -------------------------------------
from datetime import datetime, timedelta, timezone

from fhir_safety_check import check_tirzepatide_interval, tirzepatide_timing

TR = timezone(timedelta(hours=3))
TIRZEPATIDE_SAMPLE = Path(__file__).with_name("sample_bundle_tirzepatide.json")


def test_tirzepatide_60_hours_is_flagged():
    last = datetime(2026, 11, 20, 20, 0, tzinfo=TR)  # Friday 20:00
    nxt = datetime(2026, 11, 23, 8, 0, tzinfo=TR)    # Monday 08:00
    findings = check_tirzepatide_interval({"tirzepatide"}, last, nxt)
    assert len(findings) == 1
    assert findings[0].severity == "HIGH"
    assert "60 h" in findings[0].message


def test_tirzepatide_weekly_interval_is_fine():
    last = datetime(2026, 11, 16, 8, 0, tzinfo=TR)
    nxt = datetime(2026, 11, 23, 8, 0, tzinfo=TR)
    assert check_tirzepatide_interval({"tirzepatide"}, last, nxt) == []


def test_tirzepatide_missing_last_dose_asks_for_it():
    nxt = datetime(2026, 11, 23, 8, 0, tzinfo=TR)
    findings = check_tirzepatide_interval({"tirzepatide"}, None, nxt)
    assert findings[0].severity == "CAUTION"


def test_tirzepatide_sample_bundle_timing():
    resources = resources_by_type(load_bundle(TIRZEPATIDE_SAMPLE))
    last, nxt = tirzepatide_timing(resources)
    assert (nxt - last) == timedelta(hours=60)
    assert "tirzepatide" in active_medications(resources)
