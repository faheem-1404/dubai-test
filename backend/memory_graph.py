"""Persistent, version-aware engineering dependency graph backed by NetworkX + SQLite.

Supports all 13 relationship types with provenance on every edge.
Historical nodes and edges are never deleted when a new revision arrives.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

import networkx as nx

VALID_RELATIONS = {
    "references",
    "depends_on",
    "supported_by",
    "applies_to",
    "supersedes",
    "conflicts_with",
    "potentially_affects",
    "located_near",
    "intersects",
    "requires_evidence",
    "resolved_by",
    "verified_by",
    "derived_from",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class EngineeringMemoryGraph:
    def __init__(self, db: sqlite3.Connection, project_id: str):
        self.db = db
        self.project_id = project_id
        self.graph = nx.MultiDiGraph()
        self._load()

    def _load(self) -> None:
        self.graph.clear()
        nodes = self.db.execute(
            "SELECT id, node_type, label, revision_id, data FROM v2_memory_nodes WHERE project_id=?",
            (self.project_id,),
        ).fetchall()
        for r in nodes:
            self.graph.add_node(
                r[0],
                node_type=r[1],
                label=r[2],
                revision_id=r[3],
                data=json.loads(r[4]) if r[4] else {},
            )
        edges = self.db.execute(
            "SELECT id, source_id, target_id, relation, revision_id, provenance, info_category, created_at FROM v2_memory_edges WHERE project_id=?",
            (self.project_id,),
        ).fetchall()
        for r in edges:
            self.graph.add_edge(
                r[1],
                r[2],
                key=r[0],
                id=r[0],
                relation=r[3],
                revision_id=r[4],
                provenance=json.loads(r[5]) if r[5] else {},
                info_category=r[6],
                created_at=r[7],
            )

    def add_node(self, node_id: str, node_type: str, label: str, revision_id: str | None = None, data: dict[str, Any] | None = None) -> None:
        self.db.execute(
            """INSERT OR IGNORE INTO v2_memory_nodes (id, project_id, node_type, label, revision_id, data, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (node_id, self.project_id, node_type, label, revision_id, json.dumps(data or {}), _now()),
        )
        self.graph.add_node(node_id, node_type=node_type, label=label, revision_id=revision_id, data=data or {})

    def add_edge(
        self,
        source_id: str,
        target_id: str,
        relation: str,
        revision_id: str,
        provenance: dict[str, Any] | None = None,
        info_category: str = "observed_property",
    ) -> str:
        if relation not in VALID_RELATIONS:
            raise ValueError(f"Unsupported relation type: {relation}")
        edge_id = f"EDGE-{uuid.uuid4().hex[:10]}"
        ts = _now()
        self.db.execute(
            """INSERT INTO v2_memory_edges (id, project_id, source_id, target_id, relation, revision_id, provenance, info_category, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (edge_id, self.project_id, source_id, target_id, relation, revision_id, json.dumps(provenance or {}), info_category, ts),
        )
        self.graph.add_edge(
            source_id, target_id, key=edge_id, id=edge_id, relation=relation,
            revision_id=revision_id, provenance=provenance or {}, info_category=info_category, created_at=ts,
        )
        return edge_id

    # --- Required Memory Queries ---

    def documents_referencing(self, element_id: str) -> list[dict[str, Any]]:
        results = []
        for u, v, data in self.graph.edges(data=True):
            if v == element_id and self.graph.nodes.get(u, {}).get("node_type") == "document":
                results.append({"id": u, "label": self.graph.nodes[u].get("label"), "relation": data.get("relation"), "provenance": data.get("provenance")})
        return results

    def decisions_depending_on(self, element_id: str) -> list[dict[str, Any]]:
        results = []
        for u, v, data in self.graph.edges(data=True):
            if v == element_id and self.graph.nodes.get(u, {}).get("node_type") == "decision":
                results.append({"id": u, "label": self.graph.nodes[u].get("label"), "relation": data.get("relation"), "revision_id": data.get("revision_id"), "provenance": data.get("provenance")})
        # Also include conditions connected to element_id
        for u, v, data in self.graph.edges(data=True):
            if v == element_id and self.graph.nodes.get(u, {}).get("node_type") == "condition":
                results.append({"id": u, "label": self.graph.nodes[u].get("label"), "relation": data.get("relation"), "node_type": "condition", "revision_id": data.get("revision_id"), "provenance": data.get("provenance")})
        return results

    def affected_infrastructure(self, element_id: str) -> list[dict[str, Any]]:
        results = []
        for u, v, data in self.graph.edges(element_id, data=True):
            target_node = self.graph.nodes.get(v, {})
            if target_node.get("node_type") == "infrastructure" and data.get("relation") in ("intersects", "potentially_affects", "located_near", "conflicts_with"):
                results.append({"id": v, "label": target_node.get("label"), "relation": data.get("relation"), "revision_id": data.get("revision_id"), "provenance": data.get("provenance")})
        return results

    def decision_rationale(self, decision_id: str) -> dict[str, Any]:
        row = self.db.execute(
            "SELECT id, title, summary, rationale, status, supporting_evidence FROM v2_decisions WHERE project_id=? AND id=?",
            (self.project_id, decision_id),
        ).fetchone()
        if not row:
            return {"decision_id": decision_id, "found": False, "rationale": "Undocumented in available project records."}
        rationale = row[3] if row[3] and str(row[3]).strip() else "Undocumented in available project records."
        return {
            "decision_id": row[0],
            "found": True,
            "title": row[1],
            "summary": row[2],
            "rationale": rationale,
            "rationale_documented": bool(row[3] and str(row[3]).strip()),
            "status": row[4],
            "supporting_evidence": json.loads(row[5]) if row[5] else [],
        }

    def superseded_documents(self, revision_id: str | None = None) -> list[dict[str, Any]]:
        results = []
        for u, v, data in self.graph.edges(data=True):
            if data.get("relation") == "supersedes":
                if revision_id and data.get("revision_id") != revision_id:
                    continue
                results.append({
                    "new_document_id": u,
                    "new_label": self.graph.nodes.get(u, {}).get("label", u),
                    "superseded_document_id": v,
                    "superseded_label": self.graph.nodes.get(v, {}).get("label", v),
                    "revision_id": data.get("revision_id"),
                })
        return results

    def previously_resolved_tasks(self) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT id, title, discipline, status, updated_at FROM v2_tasks WHERE project_id=? AND status='resolved_by_engineer'",
            (self.project_id,),
        ).fetchall()
        return [{"id": r[0], "title": r[1], "discipline": r[2], "status": r[3], "updated_at": r[4]} for r in rows]

    def reopening_evidence(self, finding_id: str) -> list[dict[str, Any]]:
        row = self.db.execute(
            "SELECT payload, verification_status, updated_at FROM v2_findings WHERE project_id=? AND id=?",
            (self.project_id, finding_id),
        ).fetchone()
        if not row:
            return []
        payload = json.loads(row[0])
        return payload.get("prior_resolutions", [])

    def export_graph(self) -> dict[str, Any]:
        nodes = [
            {
                "id": nid,
                "node_type": attrs.get("node_type", "unknown"),
                "label": attrs.get("label", nid),
                "revision_id": attrs.get("revision_id"),
                "data": attrs.get("data", {}),
            }
            for nid, attrs in self.graph.nodes(data=True)
        ]
        edges = [
            {
                "id": attrs.get("id"),
                "source": u,
                "target": v,
                "relation": attrs.get("relation"),
                "revision_id": attrs.get("revision_id"),
                "info_category": attrs.get("info_category"),
                "provenance": attrs.get("provenance", {}),
            }
            for u, v, attrs in self.graph.edges(data=True)
        ]
        return {"project_id": self.project_id, "node_count": len(nodes), "edge_count": len(edges), "nodes": nodes, "edges": edges}


def seed_project_memory(
    db: sqlite3.Connection,
    project_id: str,
    doc_specs: list[dict[str, Any]],
    conditions: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
) -> None:
    """Populate initial memory graph nodes and provenance-backed edges."""
    mg = EngineeringMemoryGraph(db, project_id)

    # Core engineering & infrastructure nodes
    core_nodes = [
        ("EL-DRIVEWAY", "element", "Main Vehicle Driveway", "REV-06"),
        ("EL-BUILDING", "element", "G+12 Apartment Building", "REV-06"),
        ("EL-PAVEMENT", "infrastructure", "Southern Public Pavement", "REV-06"),
        ("EL-PED-ROUTE", "infrastructure", "Main Pedestrian Route", "REV-06"),
        ("EL-ACC-BRANCH", "infrastructure", "Accessible Pedestrian Branch", "REV-06"),
        ("EL-CROSSING", "infrastructure", "Mid-Block Pedestrian Crossing", "REV-06"),
        ("EL-WATER", "infrastructure", "Water Corridor (DN300)", "REV-06"),
        ("EL-ELEC", "infrastructure", "Electrical Corridor (11kV)", "REV-06"),
        ("EL-EMERGENCY", "infrastructure", "Emergency Access Corridor", "REV-06"),
    ]
    for nid, ntype, label, rev in core_nodes:
        mg.add_node(nid, ntype, label, rev)

    # Document nodes & reference/supersession edges
    for spec in doc_specs:
        mg.add_node(spec["id"], "document", spec["title"], spec["revision_id"], {"drawing_id": spec["drawing_id"], "discipline": spec["discipline"], "role": spec["role"]})
        if spec.get("supersedes"):
            mg.add_edge(spec["id"], spec["supersedes"], "supersedes", spec["revision_id"], {"source": spec["id"]}, "observed_property")
        if spec["discipline"] in ("roads", "parking"):
            mg.add_edge(spec["id"], "EL-DRIVEWAY", "references", spec["revision_id"], {"source_document": spec["id"], "page": 1}, "observed_property")
        if spec["discipline"] == "utilities_water":
            mg.add_edge(spec["id"], "EL-WATER", "references", spec["revision_id"], {"source_document": spec["id"], "page": 1}, "observed_property")
        if spec["discipline"] == "utilities_electrical":
            mg.add_edge(spec["id"], "EL-ELEC", "references", spec["revision_id"], {"source_document": spec["id"], "page": 1}, "observed_property")
        if spec["discipline"] == "accessibility":
            mg.add_edge(spec["id"], "EL-ACC-BRANCH", "references", spec["revision_id"], {"source_document": spec["id"], "page": 1}, "observed_property")
        if spec["discipline"] == "emergency_access":
            mg.add_edge(spec["id"], "EL-EMERGENCY", "references", spec["revision_id"], {"source_document": spec["id"], "page": 1}, "observed_property")

    # Condition nodes & edges
    for c in conditions:
        mg.add_node(c["id"], "condition", c["supporting_text"][:68] + ("…" if len(c["supporting_text"]) > 68 else ""), "REV-06", {"operator": c["operator"], "expected_value": c["expected_value"]})
        mg.add_edge(c["id"], c["source_document_id"], "supported_by", "REV-06", {"document_id": c["source_document_id"], "page": c["source_page"], "quote": c["supporting_text"]}, "explicit_condition")
        for rel_el in c["related_element_ids"]:
            mg.add_edge(c["id"], rel_el, "applies_to", "REV-06", {"document_id": c["source_document_id"]}, "explicit_condition")

    # Decision nodes & edges
    for d in decisions:
        mg.add_node(d["id"], "decision", d["title"], "REV-06", {"discipline": d["discipline"], "rationale_documented": bool(d["rationale"])})
        for rel_el in d["related"]:
            mg.add_edge(d["id"], rel_el, "depends_on", "REV-06", {"decision_id": d["id"]}, "explicit_condition")
        for ev in d["evidence"]:
            mg.add_edge(d["id"], ev["document_id"], "supported_by", "REV-06", ev, "explicit_condition")
