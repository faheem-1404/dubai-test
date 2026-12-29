# Plotline — Decision Log

| Date | Decision | Rationale |
|---|---|---|
| 2026-12-27 | Keep all V1 tables, endpoints, and tests intact | Preserves existing working foundation and enables backward-compatible SQLite migration |
| 2026-12-27 | Add V2 API under `/api/v2` via `backend/v2_router.py` | Clean separation between legacy review workflow and new societal engineering intelligence |
| 2026-12-27 | Use NetworkX `MultiDiGraph` persisted in SQLite (`v2_memory_nodes`, `v2_memory_edges`) | Zero extra DB server, full provenance on edges, version-aware historical retention |
| 2026-12-27 | Use Shapely for all 2D spatial geometry + OpenCV for PDF alignment/contour diff | Deterministic, verifiable calculations; LLM never computes intersections |
| 2026-12-27 | Default AI mode gracefully falls back to deterministic logic when no LLM is configured | Ensures full offline reliability while transparently labeling `live_llm` vs `deterministic_fallback` |
| 2026-12-27 | Isolate `backend/plotbench_data.py` from all inference/agent modules | Guarantees zero ground-truth leakage during evaluation |
| 2026-12-27 | Replace layered neo-brutalist CSS with restrained architectural engineering theme | Commercially credible engineering workspace suited for Dubai Chamber competition judges |
