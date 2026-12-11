# Gold Standard Changelog

## 2026-12-10 — Initial Freeze (`v1.0`)
- Annotated directly from original PDFs (`pdftotext -layout` + 150 DPI PNG visual verification) and original DOCXs.
- Covered all 8 required benchmark sets:
  1. `jb109_2008.jsonl`: 17 main-body quota tables (cell-by-cell, arithmetic sum verified) + Ch 2–4 scale/land constraints + supersession.
  2. `gb50099_2011.jsonl`: All 5 mandatory clauses + Ch 4/7/8 numeric constraints + 4 quota tables + 5 commentary rationales + supersession.
  3. `gb50352_2019.jsonl`: 15 randomly sampled Ch 4–6 PDF pages (seed `20261210`: `[20,21,22,24,26,28,30,31,32,34,36,38,42,44,47]`), all numeric constraints read from scanned PNGs.
  4. `hezhun_2016.jsonl`: Full text process rules (deadlines/validity) and penalty constraints.
  5. `jb144_2010.jsonl`: Non-education elderly care standard (`表1` + commentary `附表1`–`附表8`, arithmetic sum verified) + key constraints.
  6. `cover_only_negatives.jsonl`: 3 cover-only scanned PDFs expecting 0 units and `no_body=true`.
  7. `jiangtai_2025.jsonl`: Ch 3 demand derivation chain (`project_fact` + 10 connected `formula`s) + 5.2.2/5.2.5 `section_pattern` and `citation_usage`.
  8. `cysyxx_2023.jsonl`: Old 15-chapter report technical metrics (`project_fact`) and scale `formula`s.
- Frozen hashes recorded in `MANIFEST.json` prior to pipeline development and prompt tuning.

## 2026-12-11 — Factual Omission Corrections (`v1.1`)
- Strictly corrected genuine manual annotation omissions verified verbatim against original PDFs (zero synthetic/noisy entries added; all non-constraint trigger conditions and duplicate extractions fixed in pipeline instead):
  1. `jb109_2008.jsonl`: Added 5 omitted verbatim track-length constraints in Ch 2 Article 21 paragraph 1 (p10: 60m, 100m straight tracks; 200m, 200m, 300m oval tracks), whose paragraph 2 (`jb109-c-06..12`) was already annotated.
  2. `gb50099_2011.jsonl`: Added omitted mandatory clause `6.2.26` (p39, dormitory gender separation), 2 omitted Ch 8 `8.7.6` handrail-side constraints (p48: `>=1侧`, `=2侧`), and 2 `ambiguous=true` 0.60m width-increment clauses (`8.2.2` p45, `8.7.2` p47).
  3. `gb50352_2019.jsonl`: Added 5 omitted verbatim numeric constraints + 1 mandatory clause (`6.7.4`) located directly on our frozen 15 sampled pages (`5.3.1` p26 `>=0.5m`, `6.6.5` p34 `>=1.3m`, `6.7.3` p36 `<=0.1m`, `6.7.4` p36 mandatory, `6.11.6` p42 `>=0.8m`, `6.11.7` p42 `>=0.9m`).
- Updated `MANIFEST.json` SHA256 hashes accordingly.

## 2026-12-11 — P1 Report Gold Omission Corrections (`v1.2`)
- Strictly corrected genuine verbatim annotation omissions in Ch 3 demand/scale derivation chains (verified directly against original DOCXs; all real extractor errors — unit mismatches, other-school leakage, single-building sub-totals, rounding duplicates, `研究过程` draft estimates — were fixed in code/prompts instead of gold):
  1. `jiangtai_2025.jsonl`: Added 4 omitted Ch 3 formula-input / Table 32 row-1 facts (`jt-pf-51..54`: `teachers_per_class=2.9`, `workers_per_class=0.6`, `footprint_area_m2=6949`, `civil_defense_ratio=9%`), added 7 `ambiguous=true` secondary/overlapping Ch 3 verbatim facts (`jt-pf-55..61`), and marked `jt-pf-49` (`households=36274`) `ambiguous=true` because `36274` is an unprinted sum of 28 rows (the printed `表31 合计` row leaves the households column blank).
  2. `cysyxx_2023.jsonl`: Added 5 omitted Ch 3 formula-input / Table 36 rows 1–3 facts (`cy-pf-38..42`: `staff_per_class=2.4`, `footprint_area_m2=4515`, `sports_field_area_m2=7585`, `standard_green_area_m2=6600`, `equipment_room_ratio=5%`) and 9 `ambiguous=true` secondary/overlapping Ch 3 verbatim facts (`cy-pf-43..51`).
- Updated `MANIFEST.json` SHA256 hashes accordingly.
