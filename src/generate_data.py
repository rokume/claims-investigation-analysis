"""Generate synthetic Canadian group-benefits claims with planted fraud patterns."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

RNG = np.random.default_rng(42)
N_CLAIMS = 12_000
OUT = Path(__file__).resolve().parents[1] / "data" / "group_benefits_claims.csv"

SERVICE_TYPES = [
    "Dental",
    "Physiotherapy",
    "Massage Therapy",
    "Chiropractic",
    "Psychology",
    "Vision",
    "Prescription Drugs",
    "Paramedical",
]

PROVINCES = ["ON", "BC", "AB", "QC", "MB", "NS"]

# Typical fee ranges by service (CAD)
FEE_RANGES = {
    "Dental": (80, 650),
    "Physiotherapy": (70, 160),
    "Massage Therapy": (60, 140),
    "Chiropractic": (50, 120),
    "Psychology": (120, 250),
    "Vision": (150, 600),
    "Prescription Drugs": (15, 400),
    "Paramedical": (60, 180),
}


def _provider_ids(n: int) -> list[str]:
    return [f"PRV-{i:04d}" for i in range(1, n + 1)]


def _member_ids(n: int) -> list[str]:
    return [f"MBR-{i:05d}" for i in range(1, n + 1)]


def generate() -> pd.DataFrame:
    providers = _provider_ids(180)
    members = _member_ids(3500)
    plan_sponsors = [f"EMP-{i:03d}" for i in range(1, 61)]

    start = pd.Timestamp("2024-01-01")
    dates = start + pd.to_timedelta(RNG.integers(0, 730, size=N_CLAIMS), unit="D")

    services = RNG.choice(SERVICE_TYPES, size=N_CLAIMS, p=[0.22, 0.14, 0.12, 0.10, 0.08, 0.08, 0.18, 0.08])
    claimed = np.empty(N_CLAIMS)
    for i, svc in enumerate(services):
        lo, hi = FEE_RANGES[svc]
        claimed[i] = round(float(RNG.uniform(lo, hi)), 2)

    df = pd.DataFrame(
        {
            "claim_id": [f"CLM-{i:06d}" for i in range(1, N_CLAIMS + 1)],
            "claim_date": dates,
            "member_id": RNG.choice(members, size=N_CLAIMS),
            "provider_id": RNG.choice(providers, size=N_CLAIMS),
            "plan_sponsor_id": RNG.choice(plan_sponsors, size=N_CLAIMS),
            "province": RNG.choice(PROVINCES, size=N_CLAIMS, p=[0.42, 0.16, 0.14, 0.16, 0.07, 0.05]),
            "service_type": services,
            "units": RNG.choice([1, 1, 1, 2, 3], size=N_CLAIMS),
            "claimed_amount": claimed,
            "paid_amount": np.round(claimed * RNG.uniform(0.55, 1.0, size=N_CLAIMS), 2),
            "submission_channel": RNG.choice(["Portal", "Provider EDI", "Paper", "App"], size=N_CLAIMS, p=[0.45, 0.35, 0.08, 0.12]),
            "same_day_multi_service": False,
            "duplicate_flag_seed": False,
            "upcoding_flag_seed": False,
            "provider_volume_spike_seed": False,
        }
    )

    # Pattern 1: Duplicate / near-duplicate billings (same member+provider+service+amount within 3 days)
    dup_members = RNG.choice(members, size=25, replace=False)
    for m in dup_members:
        provider = RNG.choice(providers)
        svc = RNG.choice(SERVICE_TYPES)
        base_amt = round(float(RNG.uniform(*FEE_RANGES[svc])), 2)
        base_date = start + pd.Timedelta(days=int(RNG.integers(30, 650)))
        rows = []
        for offset in (0, 1, 2):
            rows.append(
                {
                    "claim_id": f"CLM-D{len(df)+len(rows):05d}",
                    "claim_date": base_date + pd.Timedelta(days=offset),
                    "member_id": m,
                    "provider_id": provider,
                    "plan_sponsor_id": RNG.choice(plan_sponsors),
                    "province": "ON",
                    "service_type": svc,
                    "units": 1,
                    "claimed_amount": base_amt,
                    "paid_amount": round(base_amt * 0.8, 2),
                    "submission_channel": "Provider EDI",
                    "same_day_multi_service": False,
                    "duplicate_flag_seed": True,
                    "upcoding_flag_seed": False,
                    "provider_volume_spike_seed": False,
                }
            )
        df = pd.concat([df, pd.DataFrame(rows)], ignore_index=True)

    # Pattern 2: Provider upcoding — systematically high fees vs peers for same service
    upcoding_providers = RNG.choice(providers, size=8, replace=False)
    up_rows = []
    for p in upcoding_providers:
        svc = RNG.choice(["Physiotherapy", "Massage Therapy", "Dental", "Chiropractic"])
        lo, hi = FEE_RANGES[svc]
        for _ in range(40):
            amt = round(float(RNG.uniform(hi * 1.35, hi * 1.9)), 2)
            up_rows.append(
                {
                    "claim_id": f"CLM-U{len(df)+len(up_rows):05d}",
                    "claim_date": start + pd.Timedelta(days=int(RNG.integers(0, 700))),
                    "member_id": RNG.choice(members),
                    "provider_id": p,
                    "plan_sponsor_id": RNG.choice(plan_sponsors),
                    "province": RNG.choice(["ON", "BC", "AB"]),
                    "service_type": svc,
                    "units": int(RNG.choice([1, 2])),
                    "claimed_amount": amt,
                    "paid_amount": round(amt * 0.85, 2),
                    "submission_channel": "Provider EDI",
                    "same_day_multi_service": False,
                    "duplicate_flag_seed": False,
                    "upcoding_flag_seed": True,
                    "provider_volume_spike_seed": False,
                }
            )
    df = pd.concat([df, pd.DataFrame(up_rows)], ignore_index=True)

    # Pattern 3: Same-day multi-service stacking for one member at one provider
    stack_members = RNG.choice(members, size=20, replace=False)
    stack_rows = []
    for m in stack_members:
        provider = RNG.choice(providers)
        day = start + pd.Timedelta(days=int(RNG.integers(50, 680)))
        for svc in RNG.choice(SERVICE_TYPES, size=4, replace=False):
            lo, hi = FEE_RANGES[svc]
            amt = round(float(RNG.uniform(lo, hi)), 2)
            stack_rows.append(
                {
                    "claim_id": f"CLM-S{len(df)+len(stack_rows):05d}",
                    "claim_date": day,
                    "member_id": m,
                    "provider_id": provider,
                    "plan_sponsor_id": RNG.choice(plan_sponsors),
                    "province": "ON",
                    "service_type": svc,
                    "units": 1,
                    "claimed_amount": amt,
                    "paid_amount": round(amt * 0.75, 2),
                    "submission_channel": "Portal",
                    "same_day_multi_service": True,
                    "duplicate_flag_seed": False,
                    "upcoding_flag_seed": False,
                    "provider_volume_spike_seed": False,
                }
            )
    df = pd.concat([df, pd.DataFrame(stack_rows)], ignore_index=True)

    # Pattern 4: Sudden provider volume spike in a short window
    spike_providers = RNG.choice(providers, size=5, replace=False)
    spike_rows = []
    for p in spike_providers:
        window_start = start + pd.Timedelta(days=int(RNG.integers(200, 500)))
        for _ in range(90):
            svc = RNG.choice(SERVICE_TYPES)
            lo, hi = FEE_RANGES[svc]
            amt = round(float(RNG.uniform(lo, hi)), 2)
            spike_rows.append(
                {
                    "claim_id": f"CLM-V{len(df)+len(spike_rows):05d}",
                    "claim_date": window_start + pd.Timedelta(days=int(RNG.integers(0, 21))),
                    "member_id": RNG.choice(members),
                    "provider_id": p,
                    "plan_sponsor_id": RNG.choice(plan_sponsors),
                    "province": RNG.choice(PROVINCES),
                    "service_type": svc,
                    "units": 1,
                    "claimed_amount": amt,
                    "paid_amount": round(amt * 0.8, 2),
                    "submission_channel": "Provider EDI",
                    "same_day_multi_service": False,
                    "duplicate_flag_seed": False,
                    "upcoding_flag_seed": False,
                    "provider_volume_spike_seed": True,
                }
            )
    df = pd.concat([df, pd.DataFrame(spike_rows)], ignore_index=True)

    df["claim_date"] = pd.to_datetime(df["claim_date"]).dt.strftime("%Y-%m-%d")
    df = df.sample(frac=1.0, random_state=42).reset_index(drop=True)
    df["claim_id"] = [f"CLM-{i:06d}" for i in range(1, len(df) + 1)]
    return df


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    data = generate()
    data.to_csv(OUT, index=False)
    print(f"Wrote {len(data):,} claims -> {OUT}")
