# FHIR Safety Check

A small Python tool that reads a **FHIR R4 Bundle**, builds a short clinical summary and flags medication, dosing and vital-sign safety issues.

It shows how coded clinical data (LOINC, SNOMED CT, RxNorm) can drive simple, explainable patient-safety checks of the kind used when reviewing clinical AI output.

## What it does

- Parses Patient, Condition, MedicationStatement, MedicationRequest, MedicationAdministration and Observation resources
- Reads the most recent eGFR, potassium, HbA1c and blood pressure using LOINC codes
- Identifies medicines by RxNorm ingredient code, with a text fallback
- Checks the interval between tirzepatide doses using administration records and the scheduled dose time
- Applies five safety rules and prints a readable report or JSON

## Safety rules

| Rule | Trigger | Severity |
|---|---|---|
| `metformin-egfr` | Metformin with eGFR below 30 (HIGH) or 30–44 (CAUTION) | HIGH / CAUTION |
| `hyperkalaemia` | Potassium ≥ 6.0, or ≥ 5.5 with an ACE inhibitor, ARB or mineralocorticoid antagonist | HIGH |
| `statin-cyp3a4` | Simvastatin or lovastatin with a strong CYP3A4 inhibitor such as clarithromycin | HIGH |
| `severe-hypertension` | Systolic ≥ 180 or diastolic ≥ 120 mmHg | HIGH |
| `tirzepatide-interval` | Less than 72 hours between the last tirzepatide dose and the next scheduled dose (HIGH); asks for the last dose time if it is not recorded (CAUTION) | HIGH / CAUTION |

## Run it

Requires Python 3.9 or later. No external packages are needed to run the tool.

```bash
python fhir_safety_check.py sample_bundle.json
python fhir_safety_check.py sample_bundle_tirzepatide.json
python fhir_safety_check.py sample_bundle.json --json
```

## Sample output

```text
FHIR Safety Check
Patient: Test Patient | female | 72 y
Conditions: Type 2 diabetes mellitus, Essential hypertension
Active medications: clarithromycin, lisinopril, metformin, simvastatin
Latest results: eGFR 28 mL/min/1.73 m² | K 5.8 mmol/L | HbA1c 7.9 % | BP 184/96 mmHg

Findings (4)
[HIGH] metformin-egfr: Metformin with eGFR 28: contraindicated below 30 mL/min/1.73 m². Stop and review.
[HIGH] hyperkalaemia: Potassium 5.8 mmol/L on lisinopril: review for drug-related hyperkalaemia.
[HIGH] statin-cyp3a4: simvastatin + clarithromycin: contraindicated combination (strong CYP3A4 inhibition, risk of myopathy and rhabdomyolysis).
[HIGH] severe-hypertension: Blood pressure 184/96 mmHg: severe hypertension, assess for target organ damage.
```

A late tirzepatide dose taken on Friday at 20:00, with the next dose scheduled for Monday at 08:00:

```text
Tirzepatide: last dose Fri 20 Nov 2026 20:00 | next scheduled Mon 23 Nov 2026 08:00

Findings (1)
[HIGH] tirzepatide-interval: Only 60 h between the last tirzepatide dose and the next scheduled dose: at least 72 h are required.
```

## Tests

```bash
pip install pytest
pytest -q
```

## Sample data

`sample_bundle.json` and `sample_bundle_tirzepatide.json` are synthetic FHIR R4 collection Bundles for fictional patients. They contain no real patient data.

## Disclaimer

Educational demo only. The rules are deliberately simplified and are not a substitute for clinical judgement or a validated clinical decision support system.

## Development note

Built with AI-assisted coding. Clinical rules chosen and reviewed by the author.

## Author

Mehmet Beyli, MD, PhD
