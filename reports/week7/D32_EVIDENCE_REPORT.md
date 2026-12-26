# D32 Evidence Report - Waste Metadata Catalog (Reza)

**Date**: 2026-12-23  
**Module**: `backend/waste_metadata.json`  
**Scope**: D32 only.  
**Author**: Reza  
**Status**: COMPLETE — signed off

---

## Source of Truth

Appendix F of `tracesort_ai_agent_roadmap_v3_5_full_complete_lines_preserved.md` is the primary source of truth.

---

## D32 Tasks per Appendix F

| Task | Owner | Status | Deliverable | Acceptance |
|------|-------|--------|-------------|------------|
| Waste metadata catalog | Reza | Complete | `backend/waste_metadata.json` | Valid JSON schema; all 10 items present; loadable via standard json.load() without errors |

---

## Validation Results

| Check | Result | Detail |
|-------|--------|--------|
| File exists and is valid JSON | PASS | Parseable via `json.load()` without errors |
| Exactly 10 waste item entries | PASS | 10 items: waste-001 through waste-010 |
| Required fields present | PASS | item_id, name, mass_kg, dimensions_mm, material_class, grasp_difficulty_score |
| Material classes map to operational streams | PASS | plastic, metal, glass, paper, organic |
| grasp_difficulty_score in range [0.0, 1.0] | PASS | All scores between 0.15 and 0.5 |
| No hardcoded secrets or sensitive data | PASS | No passwords, tokens, API keys, or credentials |

---

## Waste Item Summary

| item_id | name | material_class | mass_kg | dimensions_mm (LxWxH) | grasp_difficulty_score |
|---------|------|----------------|---------|----------------------|----------------------|
| waste-001 | PET_Bottle | plastic | 0.03 | 70x70x280 | 0.20 |
| waste-002 | Aluminum_Can | metal | 0.015 | 65x65x120 | 0.30 |
| waste-003 | Glass_Jar | glass | 0.25 | 90x90x150 | 0.50 |
| waste-004 | Cardboard_Box | paper | 0.10 | 200x150x100 | 0.25 |
| waste-005 | Banana_Peel | organic | 0.05 | 180x40x20 | 0.40 |
| waste-006 | Steel_Can | metal | 0.04 | 75x75x110 | 0.35 |
| waste-007 | HDPE_Container | plastic | 0.045 | 95x95x180 | 0.20 |
| waste-008 | Wine_Bottle | glass | 0.45 | 80x80x320 | 0.45 |
| waste-009 | Newspaper | paper | 0.08 | 300x400x10 | 0.15 |
| waste-010 | Apple_Core | organic | 0.06 | 80x60x50 | 0.30 |

**Material class distribution:**
- plastic: 2 items (PET_Bottle, HDPE_Container)
- metal: 2 items (Aluminum_Can, Steel_Can)
- glass: 2 items (Glass_Jar, Wine_Bottle)
- paper: 2 items (Cardboard_Box, Newspaper)
- organic: 2 items (Banana_Peel, Apple_Core)

---

## Sign-off

**D32 (Reza) — Complete**

All acceptance criteria met:
1. `backend/waste_metadata.json` exists and is valid JSON (parseable via `json.load()`)
2. Contains exactly 10 waste item entries with all required fields
3. All material classes map to operational streams (plastic, metal, glass, paper, organic)
4. All grasp_difficulty_score values are in range [0.0, 1.0]
5. No hardcoded secrets or sensitive data present

Signed: Reza — D32 Implementation Lead  
Date: 2026-12-23
