"""Additive, idempotent SQLite schema migrations for Plotline V2.

Preserves all V1 tables (projects, documents, findings, events) untouched.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


MIGRATIONS: list[tuple[int, str, str]] = [
    (
        1,
        "create_v2_engineering_schema",
        """
        CREATE TABLE IF NOT EXISTS v2_projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            location TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            active_revision_id TEXT NOT NULL,
            is_demo INTEGER NOT NULL DEFAULT 0,
            is_synthetic INTEGER NOT NULL DEFAULT 1,
            coordinate_reference TEXT NOT NULL DEFAULT 'LOCAL_PLOT_METRES',
            units TEXT NOT NULL DEFAULT 'metres',
            plot_width_m REAL NOT NULL DEFAULT 60.0,
            plot_depth_m REAL NOT NULL DEFAULT 45.0,
            metadata TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS v2_revisions (
            id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            revision_code TEXT NOT NULL,
            label TEXT NOT NULL,
            stated_description TEXT NOT NULL,
            parent_revision_id TEXT,
            is_baseline INTEGER NOT NULL DEFAULT 0,
            is_active INTEGER NOT NULL DEFAULT 0,
            site_geometry TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            PRIMARY KEY (project_id, id)
        );

        CREATE TABLE IF NOT EXISTS v2_documents (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            revision_id TEXT NOT NULL,
            drawing_id TEXT,
            title TEXT NOT NULL,
            filename TEXT NOT NULL,
            discipline TEXT NOT NULL,
            role TEXT NOT NULL,
            revision_label TEXT NOT NULL,
            page_count INTEGER NOT NULL DEFAULT 1,
            extraction_method TEXT NOT NULL DEFAULT 'pdf',
            has_text INTEGER NOT NULL DEFAULT 1,
            is_fictional_demo INTEGER NOT NULL DEFAULT 1,
            supersedes_document_id TEXT,
            referenced_drawing TEXT,
            referenced_revision TEXT,
            file_path TEXT,
            extracted_text TEXT NOT NULL DEFAULT '[]',
            metadata TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS v2_elements (
            id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            revision_id TEXT NOT NULL,
            discipline TEXT NOT NULL,
            element_type TEXT NOT NULL,
            name TEXT NOT NULL,
            geometry TEXT NOT NULL,
            coordinate_reference TEXT NOT NULL DEFAULT 'LOCAL_PLOT_METRES',
            units TEXT NOT NULL DEFAULT 'metres',
            attributes TEXT NOT NULL DEFAULT '{}',
            document_refs TEXT NOT NULL DEFAULT '[]',
            source_page INTEGER NOT NULL DEFAULT 1,
            source_region TEXT,
            extraction_method TEXT NOT NULL DEFAULT 'structured_geometry',
            verification_status TEXT NOT NULL DEFAULT 'observed',
            info_category TEXT NOT NULL DEFAULT 'observed_property',
            PRIMARY KEY (project_id, revision_id, id)
        );

        CREATE TABLE IF NOT EXISTS v2_decisions (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            revision_id TEXT NOT NULL,
            title TEXT NOT NULL,
            discipline TEXT NOT NULL,
            summary TEXT NOT NULL,
            rationale TEXT,
            status TEXT NOT NULL,
            related_element_ids TEXT NOT NULL DEFAULT '[]',
            supporting_evidence TEXT NOT NULL DEFAULT '[]',
            decided_by TEXT NOT NULL,
            decided_at TEXT NOT NULL,
            info_category TEXT NOT NULL DEFAULT 'explicit_condition',
            history TEXT NOT NULL DEFAULT '[]'
        );

        CREATE TABLE IF NOT EXISTS v2_conditions (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            source_document_id TEXT NOT NULL,
            source_document_name TEXT NOT NULL,
            source_page INTEGER NOT NULL DEFAULT 1,
            supporting_text TEXT NOT NULL,
            referenced_drawing TEXT,
            referenced_revision TEXT,
            related_element_ids TEXT NOT NULL DEFAULT '[]',
            condition_type TEXT NOT NULL,
            operator TEXT,
            expected_value TEXT,
            observed_value TEXT,
            evidence_status TEXT NOT NULL,
            recorded_revision TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            dependencies TEXT NOT NULL DEFAULT '[]',
            reassessment_history TEXT NOT NULL DEFAULT '[]',
            info_category TEXT NOT NULL DEFAULT 'explicit_condition'
        );

        CREATE TABLE IF NOT EXISTS v2_memory_nodes (
            id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            node_type TEXT NOT NULL,
            label TEXT NOT NULL,
            revision_id TEXT,
            data TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            PRIMARY KEY (project_id, id)
        );

        CREATE TABLE IF NOT EXISTS v2_memory_edges (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            target_id TEXT NOT NULL,
            relation TEXT NOT NULL,
            revision_id TEXT NOT NULL,
            provenance TEXT NOT NULL DEFAULT '{}',
            info_category TEXT NOT NULL DEFAULT 'observed_property',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS v2_findings (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            finding_key TEXT NOT NULL,
            revision_id TEXT NOT NULL,
            payload TEXT NOT NULL,
            verification_status TEXT NOT NULL,
            linked_response_id TEXT,
            engineer_note TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL,
            UNIQUE (project_id, finding_key)
        );

        CREATE TABLE IF NOT EXISTS v2_tasks (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            finding_id TEXT,
            title TEXT NOT NULL,
            discipline TEXT NOT NULL,
            description TEXT NOT NULL,
            status TEXT NOT NULL,
            required_evidence TEXT NOT NULL DEFAULT '',
            draft_request TEXT NOT NULL DEFAULT '',
            assigned_role TEXT NOT NULL DEFAULT '',
            linked_document_ids TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS v2_responses (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            document_id TEXT,
            title TEXT NOT NULL,
            issuing_discipline TEXT NOT NULL,
            referenced_drawing TEXT,
            referenced_revision TEXT,
            response_text TEXT NOT NULL,
            classification TEXT NOT NULL,
            extracted_conditions TEXT NOT NULL DEFAULT '[]',
            target_finding_id TEXT,
            recommended_state TEXT NOT NULL,
            explanation TEXT NOT NULL,
            is_fictional_demo INTEGER NOT NULL DEFAULT 1,
            inference_mode TEXT NOT NULL DEFAULT 'deterministic_fallback',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS v2_scenarios (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            base_revision_id TEXT NOT NULL,
            name TEXT NOT NULL,
            payload TEXT NOT NULL,
            applied INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS v2_agent_runs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            goal TEXT NOT NULL,
            revision_id TEXT NOT NULL,
            status TEXT NOT NULL,
            inference_mode TEXT NOT NULL,
            provider TEXT NOT NULL,
            payload TEXT NOT NULL,
            started_at TEXT NOT NULL,
            completed_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS v2_audit_events (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            actor TEXT NOT NULL,
            detail TEXT NOT NULL,
            metadata TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS v2_benchmark_runs (
            id TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS v2_regulatory_refs (
            id TEXT PRIMARY KEY,
            issuing_org TEXT NOT NULL,
            title TEXT NOT NULL,
            official_url TEXT NOT NULL,
            publication_date TEXT,
            relevant_section TEXT,
            retrieval_date TEXT NOT NULL,
            scope_of_applicability TEXT NOT NULL,
            retrieval_status TEXT NOT NULL
        );
        """,
    ),
    (
        2,
        "add_v4_condition_property_binding_and_setup_status",
        """
        ALTER TABLE v2_conditions ADD COLUMN subject_element_type TEXT;
        ALTER TABLE v2_conditions ADD COLUMN property_key TEXT;
        ALTER TABLE v2_conditions ADD COLUMN expected_unit TEXT;
        ALTER TABLE v2_conditions ADD COLUMN verification_state TEXT NOT NULL DEFAULT 'verified';
        ALTER TABLE v2_projects ADD COLUMN setup_status TEXT NOT NULL DEFAULT 'ready';
        """,
    ),
    (
        3,
        "fix_v5_condition_verification_provenance",
        """
        UPDATE v2_conditions
        SET verification_state = 'unverified_extracted'
        WHERE info_category = 'ai_inferred' AND verification_state = 'verified';
        """,
    ),
    (
        4,
        "add_v6_draft_lifecycle_and_condition_fingerprints",
        """
        ALTER TABLE v2_revisions ADD COLUMN lifecycle_state TEXT NOT NULL DEFAULT 'active';
        ALTER TABLE v2_revisions ADD COLUMN validation_summary TEXT NOT NULL DEFAULT '{}';
        UPDATE v2_revisions SET lifecycle_state = CASE WHEN is_active = 1 THEN 'active' ELSE 'superseded' END;
        ALTER TABLE v2_conditions ADD COLUMN condition_fingerprint TEXT;
        ALTER TABLE v2_conditions ADD COLUMN updated_at TEXT;
        ALTER TABLE v2_responses ADD COLUMN condition_fingerprint_at_submission TEXT;
        """,
    ),
    (
        5,
        "v7_revision_lifecycle_invariants_and_stale_draft_lineage",
        """
        ALTER TABLE v2_revisions ADD COLUMN base_active_revision_id TEXT;
        ALTER TABLE v2_revisions ADD COLUMN base_evidence_fingerprint TEXT;
        UPDATE v2_revisions
        SET lifecycle_state = 'superseded'
        WHERE is_active = 0 AND lifecycle_state = 'active';
        UPDATE v2_revisions
        SET is_active = 0
        WHERE lifecycle_state IN ('draft', 'validation_failed', 'validated', 'archived') AND is_active = 1;
        UPDATE v2_revisions
        SET is_active = 0, lifecycle_state = 'superseded'
        WHERE lifecycle_state = 'active'
          AND id != COALESCE((SELECT p.active_revision_id FROM v2_projects p WHERE p.id = v2_revisions.project_id), '');
        CREATE UNIQUE INDEX IF NOT EXISTS idx_v2_single_is_active_per_project
            ON v2_revisions(project_id) WHERE is_active = 1;
        CREATE UNIQUE INDEX IF NOT EXISTS idx_v2_single_lifecycle_active_per_project
            ON v2_revisions(project_id) WHERE lifecycle_state = 'active';
        """,
    ),
    (
        6,
        "v8_three_way_reconciliation_lineage_and_summary",
        """
        ALTER TABLE v2_revisions ADD COLUMN original_parent_revision_id TEXT;
        ALTER TABLE v2_revisions ADD COLUMN reconciliation_summary TEXT NOT NULL DEFAULT '{}';
        UPDATE v2_revisions SET original_parent_revision_id = COALESCE(base_active_revision_id, parent_revision_id) WHERE original_parent_revision_id IS NULL;
        """,
    ),
]


def migrate(db: sqlite3.Connection) -> list[int]:
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )
    applied_rows = db.execute("SELECT version FROM schema_migrations").fetchall()
    applied = {row[0] for row in applied_rows}
    newly_applied: list[int] = []
    for version, name, sql in MIGRATIONS:
        if version not in applied:
            db.executescript(sql)
            db.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, _now()),
            )
            newly_applied.append(version)
    return newly_applied
