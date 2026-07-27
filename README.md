# Group Benefits Claims Investigation Analysis

Portfolio project demonstrating **risk-based claims profiling**, **case prioritization**, and **audit-style investigation write-ups** for Canadian group-benefits style data.

Built to mirror the workflow of a **Claim Investigation Analyst**: identify outliers and suspicious patterns → prioritize providers/members for review → produce an investigation pack and written case notes.

> Data is **synthetic**. Patterns are planted so the detection logic can be demonstrated end-to-end. This is not real insurer data and does not claim production fraud-model performance.

---

## What this project shows

1. **Risk-based data profiling** across ~12k+ group-benefits claims  
2. Detection of investigation-relevant patterns:
   - Near-duplicate / resubmitted billing
   - Same-day multi-service stacking
   - Provider fee outliers vs peer benchmarks
   - Sudden provider volume spikes
3. A scored **investigation queue** with recommended next actions  
4. An **Excel investigation pack** for analyst handoff  
5. Three sample **case notes** written like audit correspondence

---

## How to run

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python src/generate_data.py
python src/investigate.py
```

Outputs land in `outputs/`:
- `investigation_pack.xlsx` — executive summary, queue, provider/member risk, near-duplicates
- `charts/` — risk distribution and priority visuals
- `case_notes/` — INV-2026-001 / 002 / 003 write-ups

---

## Method (short)

| Signal | Logic | Why it matters |
|---|---|---|
| Near duplicate | Same member + provider + service + amount within 3 days | Possible duplicate billing / resubmission abuse |
| Same-day stack | ≥3 distinct services, same member+provider+day | Benefit maximization / medical necessity questions |
| High fee | Claimed amount ≥ service-type P90 | Upcoding / fee schedule outlier |
| Volume spike | Provider monthly volume ≫ baseline | Sudden billing surge needing validation |
| Risk score | Weighted combination of the above (0–100) | Prioritize scarce investigation time |

---

## Relevance to Claim Investigation Analyst roles

This project is intentionally scoped to the job’s core loop:

- profile data for trends and outliers  
- support audit / investigation decisions  
- recommend interviews and documentation requests  
- produce clear written findings for follow-up

It does **not** claim real Group Benefits production experience or a CFE credential. It shows transferable analytical investigation craft.
