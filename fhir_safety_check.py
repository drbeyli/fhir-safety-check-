#!/usr/bin/env python3
"""FHIR Safety Check

Reads a FHIR R4 Bundle (JSON), builds a short clinical summary and flags a
small set of medication and vital-sign safety issues.

Educational demo only. Not for clinical use.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

RXNORM = "http://www.nlm.nih.gov/research/umls/rxnorm"
LOINC = "http://loinc.org"

# LOINC codes used by this demo
LOINC_EGFR = {"62238-1", "33914-3", "98979-8"}
LOINC_POTASSIUM = {"2823-3", "6298-4"}
LOINC_HBA1C = {"4548-4"}
LOINC_SYSTOLIC = "8480-6"
LOINC_DIASTOLIC = "8462-4"

# RxNorm ingredient codes recognised by the rules
RXNORM_INGREDIENTS = {
    "6809": "metformin",
    "29046": "lisinopril",
    "36567": "simvastatin",
    "21212": "clarithromycin",
    "9997": "spironolactone",
    "2601723": "tirzepatide",
}
# Brand names recognised in free text
BRAND_NAMES = {"mounjaro": "tirzepatide", "zepbound": "tirzepatide"}
MIN_TIRZEPATIDE_INTERVAL_H = 72

ACE_OR_ARB = {
    "lisinopril", "enalapril", "ramipril", "perindopril",
    "losartan", "valsartan", "candesartan", "irbesartan", "telmisartan", "olmesartan",
}
POTASSIUM_RAISING = ACE_OR_ARB | {"spironolactone", "eplerenone"}
CYP3A4_STATINS = {"simvastatin", "lovastatin"}
STRONG_CYP3A4_INHIBITORS = {
    "clarithromycin", "erythromycin", "itraconazole", "ketoconazole",
    "posaconazole", "voriconazole", "ritonavir",
}
KNOWN_INGREDIENTS = (
    set(RXNORM_INGREDIENTS.values()) | POTASSIUM_RAISING | CYP3A4_STATINS
    | STRONG_CYP3A4_INHIBITORS | {"metformin"}
)


@dataclass
class Finding:
    severity: str  # "HIGH" or "CAUTION"
    rule: str
    message: str


def load_bundle(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        bundle = json.load(f)
    if bundle.get("resourceType") != "Bundle":
        raise ValueError("Input is not a FHIR Bundle")
    return bundle


def resources_by_type(bundle: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for entry in bundle.get("entry", []):
        resource = entry.get("resource", {})
        grouped.setdefault(resource.get("resourceType", "Unknown"), []).append(resource)
    return grouped


def age_on(birth_date: str, today: date) -> int:
    born = date.fromisoformat(birth_date)
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def patient_summary(patient: dict[str, Any], today: date) -> dict[str, Any]:
    name = patient.get("name", [{}])[0]
    full_name = " ".join(name.get("given", []) + [name.get("family", "")]).strip()
    birth = patient.get("birthDate")
    return {
        "name": full_name or "Unknown",
        "gender": patient.get("gender", "unknown"),
        "age": age_on(birth, today) if birth else None,
    }


def active_conditions(resources: dict[str, list[dict[str, Any]]]) -> list[str]:
    names = []
    for cond in resources.get("Condition", []):
        status = cond.get("clinicalStatus", {}).get("coding", [{}])[0].get("code")
        if status in (None, "active", "recurrence", "relapse"):
            code = cond.get("code", {})
            names.append(code.get("text") or code.get("coding", [{}])[0].get("display", "Unknown"))
    return names


def ingredient_from_concept(concept: dict[str, Any]) -> str | None:
    for coding in concept.get("coding", []):
        if coding.get("system") == RXNORM and coding.get("code") in RXNORM_INGREDIENTS:
            return RXNORM_INGREDIENTS[coding["code"]]
    text = " ".join(
        [concept.get("text", "")] + [c.get("display", "") for c in concept.get("coding", [])]
    ).lower()
    for ingredient in KNOWN_INGREDIENTS:
        if ingredient in text:
            return ingredient
    for brand, ingredient in BRAND_NAMES.items():
        if brand in text:
            return ingredient
    return None


def active_medications(resources: dict[str, list[dict[str, Any]]]) -> set[str]:
    meds: set[str] = set()
    for res in resources.get("MedicationStatement", []) + resources.get("MedicationRequest", []):
        if res.get("status") not in ("active", "intended", "on-hold"):
            continue
        ingredient = ingredient_from_concept(res.get("medicationCodeableConcept", {}))
        if ingredient:
            meds.add(ingredient)
    return meds


def _loinc_codes(concept: dict[str, Any]) -> set[str]:
    return {c.get("code") for c in concept.get("coding", []) if c.get("system") == LOINC}


def latest_results(resources: dict[str, list[dict[str, Any]]]) -> dict[str, float]:
    """Return the most recent value per measurement (ISO timestamps sort correctly)."""
    latest: dict[str, tuple[str, float]] = {}

    def keep(key: str, when: str, value: float) -> None:
        if key not in latest or when > latest[key][0]:
            latest[key] = (when, value)

    for obs in resources.get("Observation", []):
        if obs.get("status") not in ("final", "amended", "corrected"):
            continue
        when = obs.get("effectiveDateTime", "")
        codes = _loinc_codes(obs.get("code", {}))
        value = obs.get("valueQuantity", {}).get("value")
        if value is not None:
            if codes & LOINC_EGFR:
                keep("egfr", when, value)
            elif codes & LOINC_POTASSIUM:
                keep("potassium", when, value)
            elif codes & LOINC_HBA1C:
                keep("hba1c", when, value)
        for comp in obs.get("component", []):
            comp_codes = _loinc_codes(comp.get("code", {}))
            comp_value = comp.get("valueQuantity", {}).get("value")
            if comp_value is None:
                continue
            if LOINC_SYSTOLIC in comp_codes:
                keep("systolic", when, comp_value)
            elif LOINC_DIASTOLIC in comp_codes:
                keep("diastolic", when, comp_value)
    return {key: value for key, (_, value) in latest.items()}


def check_safety(meds: set[str], results: dict[str, float]) -> list[Finding]:
    findings: list[Finding] = []

    egfr = results.get("egfr")
    if "metformin" in meds and egfr is not None:
        if egfr < 30:
            findings.append(Finding("HIGH", "metformin-egfr",
                f"Metformin with eGFR {egfr:g}: contraindicated below 30 mL/min/1.73 m². Stop and review."))
        elif egfr < 45:
            findings.append(Finding("CAUTION", "metformin-egfr",
                f"Metformin with eGFR {egfr:g}: do not start in this range; if already taking, reassess benefit and risk."))

    potassium = results.get("potassium")
    raising = sorted(meds & POTASSIUM_RAISING)
    if potassium is not None:
        if potassium >= 6.0:
            findings.append(Finding("HIGH", "hyperkalaemia",
                f"Potassium {potassium:g} mmol/L: severe hyperkalaemia, needs urgent assessment."))
        elif potassium >= 5.5 and raising:
            findings.append(Finding("HIGH", "hyperkalaemia",
                f"Potassium {potassium:g} mmol/L on {', '.join(raising)}: review for drug-related hyperkalaemia."))

    statins = sorted(meds & CYP3A4_STATINS)
    inhibitors = sorted(meds & STRONG_CYP3A4_INHIBITORS)
    if statins and inhibitors:
        findings.append(Finding("HIGH", "statin-cyp3a4",
            f"{', '.join(statins)} + {', '.join(inhibitors)}: contraindicated combination "
            "(strong CYP3A4 inhibition, risk of myopathy and rhabdomyolysis)."))

    sbp, dbp = results.get("systolic"), results.get("diastolic")
    if (sbp is not None and sbp >= 180) or (dbp is not None and dbp >= 120):
        bp = f"{sbp if sbp is not None else '?'}/{dbp if dbp is not None else '?'}"
        findings.append(Finding("HIGH", "severe-hypertension",
            f"Blood pressure {bp} mmHg: severe hypertension, assess for target organ damage."))

    return findings


def parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def tirzepatide_timing(resources: dict[str, list[dict[str, Any]]]) -> tuple[datetime | None, datetime | None]:
    """Last completed tirzepatide dose and the next scheduled dose after it."""
    doses = []
    for admin in resources.get("MedicationAdministration", []):
        if admin.get("status") != "completed":
            continue
        if ingredient_from_concept(admin.get("medicationCodeableConcept", {})) != "tirzepatide":
            continue
        when = admin.get("effectiveDateTime") or admin.get("effectivePeriod", {}).get("start")
        if when:
            doses.append(parse_datetime(when))
    last_dose = max(doses) if doses else None

    scheduled = []
    for req in resources.get("MedicationRequest", []):
        if req.get("status") != "active":
            continue
        if ingredient_from_concept(req.get("medicationCodeableConcept", {})) != "tirzepatide":
            continue
        for instruction in req.get("dosageInstruction", []):
            scheduled += [parse_datetime(e) for e in instruction.get("timing", {}).get("event", [])]
    upcoming = sorted(t for t in scheduled if last_dose is None or t > last_dose)
    return last_dose, (upcoming[0] if upcoming else None)


def check_tirzepatide_interval(meds: set[str], last_dose: datetime | None,
                               next_dose: datetime | None) -> list[Finding]:
    if "tirzepatide" not in meds or next_dose is None:
        return []
    if last_dose is None:
        return [Finding("CAUTION", "tirzepatide-interval",
            "Time of the last tirzepatide dose is not recorded: ask for it before confirming the next dose.")]
    hours = (next_dose - last_dose).total_seconds() / 3600
    if hours < MIN_TIRZEPATIDE_INTERVAL_H:
        return [Finding("HIGH", "tirzepatide-interval",
            f"Only {hours:g} h between the last tirzepatide dose and the next scheduled dose: "
            f"at least {MIN_TIRZEPATIDE_INTERVAL_H} h are required.")]
    return []


def format_report(summary: dict[str, Any], conditions: list[str], meds: set[str],
                  results: dict[str, float], findings: list[Finding],
                  tirzepatide: tuple[datetime | None, datetime | None] = (None, None)) -> str:
    def show(key: str, unit: str) -> str:
        return f"{results[key]:g} {unit}" if key in results else "n/a"

    bp = (f"{results['systolic']:g}/{results['diastolic']:g} mmHg"
          if "systolic" in results and "diastolic" in results else "n/a")
    lines = [
        "FHIR Safety Check",
        f"Patient: {summary['name']} | {summary['gender']} | {summary['age']} y",
        f"Conditions: {', '.join(conditions) or 'none recorded'}",
        f"Active medications: {', '.join(sorted(meds)) or 'none recorded'}",
        f"Latest results: eGFR {show('egfr', 'mL/min/1.73 m²')} | K {show('potassium', 'mmol/L')} | "
        f"HbA1c {show('hba1c', '%')} | BP {bp}",
    ]
    if "tirzepatide" in meds:
        def when(t: datetime | None) -> str:
            return t.strftime("%a %d %b %Y %H:%M") if t else "not recorded"
        lines.append(f"Tirzepatide: last dose {when(tirzepatide[0])} | next scheduled {when(tirzepatide[1])}")
    lines += [
        "",
        f"Findings ({len(findings)})",
    ]
    lines += [f"[{f.severity}] {f.rule}: {f.message}" for f in findings] or ["No issues flagged."]
    lines += ["", "Educational demo only. Not for clinical use."]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Flag safety issues in a FHIR R4 Bundle.")
    parser.add_argument("bundle", nargs="?", default="sample_bundle.json", help="Path to a FHIR R4 Bundle (JSON)")
    parser.add_argument("--json", action="store_true", help="Print findings as JSON")
    args = parser.parse_args()

    resources = resources_by_type(load_bundle(Path(args.bundle)))
    patients = resources.get("Patient", [])
    summary = patient_summary(patients[0], date.today()) if patients else {"name": "Unknown", "gender": "unknown", "age": None}
    meds = active_medications(resources)
    results = latest_results(resources)
    last_dose, next_dose = tirzepatide_timing(resources)
    findings = check_safety(meds, results) + check_tirzepatide_interval(meds, last_dose, next_dose)

    if args.json:
        timing = {"last_dose": last_dose.isoformat() if last_dose else None,
                  "next_dose": next_dose.isoformat() if next_dose else None}
        print(json.dumps({"patient": summary, "medications": sorted(meds), "results": results,
                          "tirzepatide": timing, "findings": [asdict(f) for f in findings]},
                         indent=2, ensure_ascii=False))
    else:
        print(format_report(summary, active_conditions(resources), meds, results, findings,
                            (last_dose, next_dose)))


if __name__ == "__main__":
    main()
