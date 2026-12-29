# Plotline — Shared Data Contracts

All 23 entities are defined in `backend/schemas.py` (Pydantic v2) and mirrored in `frontend/src/types.ts` (TypeScript).

## Entities

1. `Project`
2. `Document`
3. `DocumentRevision`
4. `DrawingSheet`
5. `EngineeringElement`
6. `Geometry`
7. `SpatialReference`
8. `EngineeringDecision`
9. `ApprovalCondition`
10. `SupportingEvidence`
11. `Dependency`
12. `DesignChange`
13. `PublicInfrastructureAsset`
14. `CommunityImpact`
15. `ReviewFinding`
16. `CoordinationTask`
17. `AuthorityResponse`
18. `DesignScenario`
19. `DesignAlternative`
20. `AgentExecution`
21. `AuditEvent`
22. `BenchmarkCase`
23. `BenchmarkResult`

## Enums

### `InfoCategory`
- `explicit_condition`
- `observed_property`
- `ai_inferred`

### `ReviewState`
- `supported_by_available_evidence`
- `reassessment_required`
- `insufficient_evidence`
- `contradictory_evidence`
- `awaiting_response`
- `awaiting_corrected_document`
- `awaiting_engineer_confirmation`
- `resolved_by_engineer`
- `reopened`
- `superseded`

### `ImpactStatus`
- `no_identified_issue`
- `potential_impact_review_required`
- `confirmed_geometric_inconsistency`
- `insufficient_evidence`

## Database Strategy

Additive SQLite migrations managed by `backend/migrations.py` via `schema_migrations`.
Existing V1 tables (`projects`, `documents`, `findings`, `events`) remain untouched for full backward compatibility.
