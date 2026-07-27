# Investigation Case Note — Near-Duplicate Billing

**Case ID:** INV-2026-001  
**Analyst:** Portfolio demonstration  
**Date opened:** 2026-07-27  
**Priority:** High

## Subject
Potential duplicate / near-duplicate submissions for member `MBR-00083` at provider `PRV-0026`.

## Facts established
- Service type: **Dental**
- Claimed unit amount: **$455.63**
- Number of closely timed claims (≤3 days apart, same amount): **3**
- Claim IDs: CLM-011557, CLM-010025, CLM-001778
- Claim dates: 2024-07-31, 2024-08-01, 2024-08-02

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
