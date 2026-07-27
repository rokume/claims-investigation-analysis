"""Risk-based claims profiling, case prioritization, and investigation pack export."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "group_benefits_claims.csv"
OUT = ROOT / "outputs"
CHARTS = OUT / "charts"
CASES = OUT / "case_notes"


def load_claims() -> pd.DataFrame:
    df = pd.read_csv(DATA, parse_dates=["claim_date"])
    return df


def peer_benchmarks(df: pd.DataFrame) -> pd.DataFrame:
    """Service-level peer stats used to detect fee outliers / upcoding."""
    g = (
        df.groupby("service_type")["claimed_amount"]
        .agg(peer_median="median", peer_p90=lambda s: s.quantile(0.90), peer_mean="mean")
        .reset_index()
    )
    return g


def score_claims(df: pd.DataFrame) -> pd.DataFrame:
    peers = peer_benchmarks(df)
    scored = df.merge(peers, on="service_type", how="left")

    scored["amount_vs_peer"] = scored["claimed_amount"] / scored["peer_median"]
    scored["high_fee_flag"] = scored["claimed_amount"] >= scored["peer_p90"]

    # Near-duplicate: same member + provider + service + amount within 3 days
    scored = scored.sort_values(["member_id", "provider_id", "service_type", "claimed_amount", "claim_date"])
    scored["prev_date"] = scored.groupby(["member_id", "provider_id", "service_type", "claimed_amount"])[
        "claim_date"
    ].shift(1)
    scored["days_since_prev"] = (scored["claim_date"] - scored["prev_date"]).dt.days
    scored["near_duplicate_flag"] = scored["days_since_prev"].between(0, 3)

    # Same-day multi-service stacking
    day_counts = (
        scored.groupby(["member_id", "provider_id", "claim_date"])["service_type"]
        .nunique()
        .rename("services_same_day")
        .reset_index()
    )
    scored = scored.merge(day_counts, on=["member_id", "provider_id", "claim_date"], how="left")
    scored["same_day_stack_flag"] = scored["services_same_day"] >= 3

    # Provider volume spike: claims in rolling 21-day windows vs provider monthly baseline
    provider_month = (
        scored.assign(month=scored["claim_date"].dt.to_period("M"))
        .groupby(["provider_id", "month"])
        .size()
        .rename("claims_in_month")
        .reset_index()
    )
    baseline = provider_month.groupby("provider_id")["claims_in_month"].median().rename("monthly_baseline")
    scored = scored.merge(baseline, on="provider_id", how="left")
    scored["month"] = scored["claim_date"].dt.to_period("M")
    scored = scored.merge(provider_month, on=["provider_id", "month"], how="left")
    scored["volume_spike_flag"] = scored["claims_in_month"] >= (scored["monthly_baseline"].fillna(0) * 2.5).clip(lower=25)

    # Risk score (0-100): weighted combination of investigation-relevant signals
    scored["risk_score"] = (
        scored["near_duplicate_flag"].astype(int) * 50
        + scored["same_day_stack_flag"].astype(int) * 40
        + scored["high_fee_flag"].astype(int) * 20
        + scored["volume_spike_flag"].astype(int) * 20
        + (scored["amount_vs_peer"] > 1.8).astype(int) * 10
    ).clip(upper=100)

    scored["priority"] = pd.cut(
        scored["risk_score"],
        bins=[-0.1, 0, 20, 40, 100],
        labels=["Clear", "Low", "Medium", "High"],
    )
    return scored


def provider_risk_summary(scored: pd.DataFrame) -> pd.DataFrame:
    g = (
        scored.groupby("provider_id")
        .agg(
            claims=("claim_id", "count"),
            total_claimed=("claimed_amount", "sum"),
            avg_risk=("risk_score", "mean"),
            high_risk_claims=("risk_score", lambda s: int((s >= 50).sum())),
            near_duplicates=("near_duplicate_flag", "sum"),
            high_fee_claims=("high_fee_flag", "sum"),
            volume_spike_claims=("volume_spike_flag", "sum"),
            top_service=("service_type", lambda s: s.value_counts().index[0]),
        )
        .reset_index()
    )
    g["provider_risk_index"] = (
        g["avg_risk"] * 0.5
        + (g["high_risk_claims"] / g["claims"] * 100) * 0.3
        + np.log1p(g["total_claimed"]) * 2
    ).round(1)
    return g.sort_values("provider_risk_index", ascending=False)


def member_risk_summary(scored: pd.DataFrame) -> pd.DataFrame:
    g = (
        scored.groupby("member_id")
        .agg(
            claims=("claim_id", "count"),
            total_claimed=("claimed_amount", "sum"),
            avg_risk=("risk_score", "mean"),
            near_duplicates=("near_duplicate_flag", "sum"),
            same_day_stacks=("same_day_stack_flag", "sum"),
            providers=("provider_id", "nunique"),
        )
        .reset_index()
    )
    g = g[(g["near_duplicates"] > 0) | (g["same_day_stacks"] > 0) | (g["avg_risk"] >= 30)]
    return g.sort_values(["avg_risk", "total_claimed"], ascending=False)


def build_case_queue(scored: pd.DataFrame, providers: pd.DataFrame) -> pd.DataFrame:
    """Investigation queue: prioritize high-risk providers and claims for analyst review."""
    top_providers = set(providers.head(25)["provider_id"])
    queue = scored[scored["provider_id"].isin(top_providers) | (scored["risk_score"] >= 50)].copy()
    queue = queue.sort_values(["risk_score", "claimed_amount"], ascending=False)
    queue["recommended_action"] = np.select(
        [
            queue["near_duplicate_flag"],
            queue["same_day_stack_flag"],
            queue["high_fee_flag"] & queue["volume_spike_flag"],
            queue["high_fee_flag"],
            queue["volume_spike_flag"],
        ],
        [
            "Review for duplicate / resubmitted billing; request original invoices",
            "Interview member/provider on same-day multi-service necessity",
            "Open provider audit: fee outlier + volume spike",
            "Benchmark fees vs peers; request clinical notes if needed",
            "Validate sudden claim-volume increase and eligibility",
        ],
        default="Monitor / spot-check documentation",
    )
    cols = [
        "claim_id",
        "claim_date",
        "member_id",
        "provider_id",
        "service_type",
        "claimed_amount",
        "paid_amount",
        "province",
        "risk_score",
        "priority",
        "near_duplicate_flag",
        "same_day_stack_flag",
        "high_fee_flag",
        "volume_spike_flag",
        "recommended_action",
    ]
    return queue[cols]


def write_case_notes(scored: pd.DataFrame, providers: pd.DataFrame) -> list[Path]:
    """Produce 3 sample investigation write-ups (audit-style correspondence)."""
    CASES.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []

    # Case A: near-duplicate billing cluster
    dup = scored[scored["near_duplicate_flag"]].sort_values("claimed_amount", ascending=False)
    if len(dup):
        row = dup.iloc[0]
        cluster = scored[
            (scored["member_id"] == row["member_id"])
            & (scored["provider_id"] == row["provider_id"])
            & (scored["service_type"] == row["service_type"])
            & (scored["claimed_amount"] == row["claimed_amount"])
        ].sort_values("claim_date")
        body = f"""# Investigation Case Note — Near-Duplicate Billing

**Case ID:** INV-2026-001  
**Analyst:** Portfolio demonstration  
**Date opened:** 2026-07-27  
**Priority:** High

## Subject
Potential duplicate / near-duplicate submissions for member `{row['member_id']}` at provider `{row['provider_id']}`.

## Facts established
- Service type: **{row['service_type']}**
- Claimed unit amount: **${row['claimed_amount']:,.2f}**
- Number of closely timed claims (≤3 days apart, same amount): **{len(cluster)}**
- Claim IDs: {', '.join(cluster['claim_id'].tolist())}
- Claim dates: {', '.join(cluster['claim_date'].dt.strftime('%Y-%m-%d').tolist())}

## Risk indicators
- Near-duplicate pattern matched automated profiling rules
- Same member, provider, service, and exact claimed amount within a short window

## Recommended next steps
1. Pull original invoices / EOBs for all claims in the cluster.
2. Confirm whether later submissions are corrections, resubmissions, or separate services.
3. If unsupported, prepare recovery correspondence and escalate for provider education / audit.
4. Document member interview notes if benefit usage explanation is required.

## Disposition (demo)
**Recommend:** Open formal review; hold related unpaid claims pending documentation.
"""
        p = CASES / "INV-2026-001_near_duplicate.md"
        p.write_text(body)
        paths.append(p)

    # Case B: provider fee outlier / upcoding-style pattern
    top = providers.iloc[0]
    prov_claims = scored[scored["provider_id"] == top["provider_id"]]
    high_fee = prov_claims[prov_claims["high_fee_flag"]]
    body = f"""# Investigation Case Note — Provider Fee Outlier Review

**Case ID:** INV-2026-002  
**Analyst:** Portfolio demonstration  
**Date opened:** 2026-07-27  
**Priority:** High

## Subject
Provider `{top['provider_id']}` flagged for elevated fee profile vs peer benchmarks.

## Facts established
- Total claims reviewed: **{int(top['claims'])}**
- Total claimed amount: **${top['total_claimed']:,.2f}**
- High-fee claims (≥ service P90): **{int(top['high_fee_claims'])}**
- High-risk claims (score ≥ 50): **{int(top['high_risk_claims'])}**
- Dominant service: **{top['top_service']}**
- Provider risk index: **{top['provider_risk_index']}**

## Sample high-fee claims
| Claim ID | Date | Service | Claimed |
|---|---|---|---|
"""
    for _, r in high_fee.head(5).iterrows():
        body += f"| {r['claim_id']} | {r['claim_date'].date()} | {r['service_type']} | ${r['claimed_amount']:,.2f} |\n"

    body += """
## Risk indicators
- Fees systematically above peer P90 for the same service type
- Concentration of elevated risk scores at a single provider

## Recommended next steps
1. Benchmark provider fee schedule against regional peers for the dominant service.
2. Request clinical / treatment notes for a sample of high-fee claims.
3. Engage provider relations / medical consultant if coding or billing practice appears inconsistent.
4. Prepare written audit findings and, if warranted, recovery / compliance correspondence.

## Disposition (demo)
**Recommend:** Provider-level audit; sample-based documentation review.
"""
    p = CASES / "INV-2026-002_provider_fee_outlier.md"
    p.write_text(body)
    paths.append(p)

    # Case C: same-day multi-service stacking
    stack = scored[scored["same_day_stack_flag"]].sort_values("claimed_amount", ascending=False)
    if len(stack):
        row = stack.iloc[0]
        day_claims = scored[
            (scored["member_id"] == row["member_id"])
            & (scored["provider_id"] == row["provider_id"])
            & (scored["claim_date"] == row["claim_date"])
        ]
        body = f"""# Investigation Case Note — Same-Day Multi-Service Stacking

**Case ID:** INV-2026-003  
**Analyst:** Portfolio demonstration  
**Date opened:** 2026-07-27  
**Priority:** Medium-High

## Subject
Member `{row['member_id']}` submitted **{day_claims['service_type'].nunique()}** distinct service types with provider `{row['provider_id']}` on **{row['claim_date'].date()}**.

## Facts established
- Services same day: {', '.join(sorted(day_claims['service_type'].unique()))}
- Total claimed that day: **${day_claims['claimed_amount'].sum():,.2f}**
- Claim IDs: {', '.join(day_claims['claim_id'].tolist())}

## Risk indicators
- Same-day multi-service stacking can indicate benefit maximization or billing abuse
- Requires clinical context before any adverse finding

## Recommended next steps
1. Interview plan member regarding medical necessity and visit timeline.
2. Request provider appointment records / treatment notes for the date of service.
3. Cross-check plan maximums and frequency limits for each benefit category.
4. If unsupported, draft written findings and recovery correspondence.

## Disposition (demo)
**Recommend:** Member + provider outreach; documentation review before adjudication decision.
"""
        p = CASES / "INV-2026-003_same_day_stack.md"
        p.write_text(body)
        paths.append(p)

    return paths


def save_charts(scored: pd.DataFrame, providers: pd.DataFrame) -> None:
    CHARTS.mkdir(parents=True, exist_ok=True)

    # 1. Risk score distribution
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.hist(scored["risk_score"], bins=20, color="#0B3A5B", edgecolor="white")
    ax.set_title("Claim Risk Score Distribution")
    ax.set_xlabel("Risk score")
    ax.set_ylabel("Number of claims")
    fig.tight_layout()
    fig.savefig(CHARTS / "01_risk_score_distribution.png", dpi=140)
    plt.close(fig)

    # 2. Top providers by risk index
    top10 = providers.head(10)
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.barh(top10["provider_id"][::-1], top10["provider_risk_index"][::-1], color="#C45C26")
    ax.set_title("Top 10 Providers by Risk Index")
    ax.set_xlabel("Provider risk index")
    fig.tight_layout()
    fig.savefig(CHARTS / "02_top_providers_risk.png", dpi=140)
    plt.close(fig)

    # 3. Flag prevalence
    flags = {
        "Near duplicate": scored["near_duplicate_flag"].mean() * 100,
        "Same-day stack": scored["same_day_stack_flag"].mean() * 100,
        "High fee (≥P90)": scored["high_fee_flag"].mean() * 100,
        "Volume spike": scored["volume_spike_flag"].mean() * 100,
    }
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.bar(list(flags.keys()), list(flags.values()), color="#1F6F5B")
    ax.set_ylabel("% of claims")
    ax.set_title("Prevalence of Investigation Risk Flags")
    ax.tick_params(axis="x", rotation=15)
    fig.tight_layout()
    fig.savefig(CHARTS / "03_flag_prevalence.png", dpi=140)
    plt.close(fig)

    # 4. High-risk claimed $ by service
    high = scored[scored["risk_score"] >= 50]
    by_svc = high.groupby("service_type")["claimed_amount"].sum().sort_values(ascending=True)
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.barh(by_svc.index, by_svc.values, color="#3B4F6B")
    ax.set_title("High-Risk Claimed Amount by Service Type")
    ax.set_xlabel("Claimed amount (CAD)")
    fig.tight_layout()
    fig.savefig(CHARTS / "04_high_risk_by_service.png", dpi=140)
    plt.close(fig)


def export_excel(scored: pd.DataFrame, providers: pd.DataFrame, members: pd.DataFrame, queue: pd.DataFrame) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "investigation_pack.xlsx"
    summary = pd.DataFrame(
        {
            "metric": [
                "Total claims",
                "Total claimed (CAD)",
                "High-priority claims (score≥50)",
                "Near-duplicate flags",
                "Same-day stack flags",
                "Providers in top risk list",
                "Investigation queue size",
            ],
            "value": [
                len(scored),
                round(scored["claimed_amount"].sum(), 2),
                int((scored["risk_score"] >= 50).sum()),
                int(scored["near_duplicate_flag"].sum()),
                int(scored["same_day_stack_flag"].sum()),
                min(25, len(providers)),
                len(queue),
            ],
        }
    )
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        summary.to_excel(writer, sheet_name="Executive_Summary", index=False)
        queue.head(500).to_excel(writer, sheet_name="Investigation_Queue", index=False)
        providers.head(50).to_excel(writer, sheet_name="Provider_Risk", index=False)
        members.head(50).to_excel(writer, sheet_name="Member_Risk", index=False)
        scored.loc[scored["near_duplicate_flag"], [
            "claim_id", "claim_date", "member_id", "provider_id", "service_type",
            "claimed_amount", "days_since_prev", "risk_score"
        ]].to_excel(writer, sheet_name="Near_Duplicates", index=False)
    return path


def main() -> None:
    if not DATA.exists():
        raise SystemExit(f"Missing data file: {DATA}. Run generate_data.py first.")

    scored = score_claims(load_claims())
    providers = provider_risk_summary(scored)
    members = member_risk_summary(scored)
    queue = build_case_queue(scored, providers)

    excel_path = export_excel(scored, providers, members, queue)
    save_charts(scored, providers)
    case_paths = write_case_notes(scored, providers)

    # Persist scored sample for transparency (not full dump of seed columns in resume narrative)
    scored_out = scored.drop(columns=[c for c in scored.columns if c.endswith("_seed") or c in {"prev_date", "month"}], errors="ignore")
    scored_out.to_csv(OUT / "scored_claims_sample.csv", index=False)

    print(f"Claims scored: {len(scored):,}")
    print(f"High-priority claims: {(scored['risk_score'] >= 50).sum():,}")
    print(f"Investigation queue: {len(queue):,}")
    print(f"Excel pack: {excel_path}")
    print(f"Case notes: {len(case_paths)} files in {CASES}")
    print(f"Charts: {CHARTS}")


if __name__ == "__main__":
    main()
