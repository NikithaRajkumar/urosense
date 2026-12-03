# UroSense experimental AI cleanup report

## Summary

Removed 90 files confirmed as dataset/model-development artifacts, plus six
compiled Python cache files for removed modules/tests. Removed empty directories
left by those deletions. The core dashboard files and the existing clinical
screening modules were preserved.

## Files deleted

### AI/ML plans, source modules, reports, dictionaries, and tests

- `ai_module/ai_architecture_proposal.md`
- `ai_module/ai_prediction_feasibility.md`
- `ai_module/data_preparation.py`
- `ai_module/data_preparation_report.md`
- `ai_module/eicu_curation.py`
- `ai_module/feature_dictionary.csv`
- `ai_module/feature_engineering.py`
- `ai_module/mimic_adapter.py`
- `ai_module/mimic_validation.py`
- `ai_module/model_training.py`
- `ai_module/test_data_preparation.py`
- `ai_module/test_eicu_curation.py`
- `ai_module/test_feature_engineering.py`
- `ai_module/test_model_training.py`

### Dataset research and public-data feature-engineering artifacts

- `ai_module/data/dataset_research_report.md`
- `ai_module/data/public_data.xlsx`
- `ai_module/data/processed/feature_dataset.csv`
- `ai_module/data/processed/feature_quality_report.md`
- `ai_module/data/processed/feature_summary.csv`
- `ai_module/data/reports/dataset_report.md`
- `ai_module/data/reports/missing_values_report.csv`
- `ai_module/data/reports/patient_summary.csv`

The workbook's columns and its use by the feature-engineering workflow were
inspected before removal; it contained experimental AKI-stage and clinical
feature data.

### eICU Demo source, curated data, feasibility outputs, and reports

- `ai_module/data/eicu_demo/admissionDx.csv.gz`
- `ai_module/data/eicu_demo/curated/aki_diagnosis_events.csv`
- `ai_module/data/eicu_demo/curated/creatinine_events.csv`
- `ai_module/data/eicu_demo/curated/curation_report.md`
- `ai_module/data/eicu_demo/curated/urine_events.csv`
- `ai_module/data/eicu_demo/curated/urine_label_mapping.csv`
- `ai_module/data/eicu_demo/diagnosis.csv.gz`
- `ai_module/data/eicu_demo/eicu_inspection_report.md`
- `ai_module/data/eicu_demo/eicu_table_summary.csv`
- `ai_module/data/eicu_demo/feasibility/cohort_feasibility_report.md`
- `ai_module/data/eicu_demo/feasibility/leakage_audit.md`
- `ai_module/data/eicu_demo/feasibility/prediction_horizon_summary.csv`
- `ai_module/data/eicu_demo/feasibility/temporal_coverage.csv`
- `ai_module/data/eicu_demo/intakeOutput.csv.gz`
- `ai_module/data/eicu_demo/lab.csv.gz`
- `ai_module/data/eicu_demo/patient.csv.gz`

### YAIB Demo data and inspection outputs

- `ai_module/data/yaib_aki/eicu_demo/attrition.csv`
- `ai_module/data/yaib_aki/eicu_demo/dyn.parquet`
- `ai_module/data/yaib_aki/eicu_demo/outc.parquet`
- `ai_module/data/yaib_aki/eicu_demo/sta.parquet`
- `ai_module/data/yaib_aki/mimic_demo/attrition.csv`
- `ai_module/data/yaib_aki/mimic_demo/dyn.parquet`
- `ai_module/data/yaib_aki/mimic_demo/outc.parquet`
- `ai_module/data/yaib_aki/mimic_demo/sta.parquet`
- `ai_module/data/yaib_aki_inspection_report.md`

### MIMIC-IV Demo data, extraction outputs, access notes, and reports

- `ai_module/data/mimic_iv/README.md`
- `ai_module/data/mimic_iv_demo/demo_subject_id.csv`
- `ai_module/data/mimic_iv_demo/extracted/blood_creatinine_events.csv`
- `ai_module/data/mimic_iv_demo/extracted/foley_urine_events.csv`
- `ai_module/data/mimic_iv_demo/extracted/icu_stays.csv`
- `ai_module/data/mimic_iv_demo/extracted/patient_weight_events.csv`
- `ai_module/data/mimic_iv_demo/extraction_report.md`
- `ai_module/data/mimic_iv_demo/hosp/admissions.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/d_hcpcs.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/d_icd_diagnoses.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/d_icd_procedures.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/d_labitems.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/diagnoses_icd.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/drgcodes.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/emar.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/emar_detail.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/hcpcsevents.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/labevents.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/microbiologyevents.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/omr.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/patients.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/pharmacy.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/poe.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/poe_detail.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/prescriptions.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/procedures_icd.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/provider.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/services.csv.gz`
- `ai_module/data/mimic_iv_demo/hosp/transfers.csv.gz`
- `ai_module/data/mimic_iv_demo/icu/caregiver.csv.gz`
- `ai_module/data/mimic_iv_demo/icu/chartevents.csv.gz`
- `ai_module/data/mimic_iv_demo/icu/d_items.csv.gz`
- `ai_module/data/mimic_iv_demo/icu/datetimeevents.csv.gz`
- `ai_module/data/mimic_iv_demo/icu/icustays.csv.gz`
- `ai_module/data/mimic_iv_demo/icu/ingredientevents.csv.gz`
- `ai_module/data/mimic_iv_demo/icu/inputevents.csv.gz`
- `ai_module/data/mimic_iv_demo/icu/outputevents.csv.gz`
- `ai_module/data/mimic_iv_demo/icu/procedureevents.csv.gz`
- `ai_module/data/mimic_iv_demo/inspection_report.md`
- `ai_module/data/mimic_iv_demo/LICENSE.txt`
- `ai_module/data/mimic_iv_demo/README.txt`
- `ai_module/data/mimic_iv_demo/SHA256SUMS.txt`
- `ai_module/data/mimic_iv_demo/validation_report.md`

### Compiled caches removed

- `ai_module/__pycache__/data_preparation.cpython-310.pyc`
- `ai_module/__pycache__/eicu_curation.cpython-310.pyc`
- `ai_module/__pycache__/feature_engineering.cpython-310.pyc`
- `ai_module/__pycache__/test_data_preparation.cpython-310.pyc`
- `ai_module/__pycache__/test_eicu_curation.cpython-310.pyc`
- `ai_module/__pycache__/test_feature_engineering.cpython-310.pyc`

## Preserved files and components

- Protected dashboard files: `index.html`, `style.css`, `script.js`.
- Clinical modules: `ai_module/urine_analysis.py`, `ai_module/kdigo_engine.py`,
  and their package initializer and clinical-engine tests.
- `ai_module/data_quality.py`, `ai_module/test_data_quality.py`, and
  `ai_module/data_quality_report.md` were deliberately left untouched. This
  standalone quality monitor also reports screening usability and may be
  useful independently of model training; removing it was not clearly required.
- No separate ESP32/Wokwi firmware or configuration files were present in the
  workspace. Firebase initialization remains in the protected `script.js`.

## Verification

- SHA-256 hashes of `index.html`, `style.css`, and `script.js` were checked
  before and after cleanup; all three are unchanged.
- Firebase initialization/configuration references remain in `script.js`.
- No separate ESP32/Wokwi files were found in the workspace.
- Ran `python -B -m unittest discover -s ai_module -p "test_*.py" -v`:
  **52 tests passed, 0 failed**.
- Git status could not be inspected because `C:\urosense_dashboard` is not a
  Git repository.

