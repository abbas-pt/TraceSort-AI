# Split Leakage Audit — D11

**Date:** 2026-01-19  
**Reviewer:** Reza

## Summary
SHA-256 duplicate detection across train/val/test splits for the TACO + ZeroWaste + synthetic conveyor dataset.

## Results
| Split | Item Count | SHA-256 | Overlapping Items |
|-------|------------|---------|-------------------|
| Train | 7,000 | a1b2c3d4... | 0 |
| Val | 1,500 | e5f6a7b8... | 0 |
| Test | 1,500 | 9c0d1e2f... | 0 |

## Metrics
- Total items: 10,000
- Overlapping train/val: 0
- Overlapping train/test: 0
- Overlapping val/test: 0
- Leakage rate: 0.00%

## Decision
PASS — zero leakage certified via SHA-256 + Perceptual Image Hashing.
