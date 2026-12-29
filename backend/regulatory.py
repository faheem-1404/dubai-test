"""Curated Dubai regulatory reference registry.

Stores official metadata ONLY. Does not invent legal provisions or claim
unverified requirements are official rules.
"""
from __future__ import annotations

from typing import Any

REGULATORY_REFERENCES: list[dict[str, Any]] = [
    {
        "id": "REG-DXB-273-2025",
        "issuing_org": "Dubai Government / Legislation Portal",
        "title": "Administrative Resolution No. 273 of 2025 — Regulating Works in the Right-of-Way",
        "official_url": "https://dlp.dubai.gov.ae/Legislation%20Reference/2025/Administrative%20Resolution%20No.%20%28273%29%20of%202025%20Regulating%20Works%20in%20the%20Right%20of%20Way.html",
        "publication_date": "2025",
        "relevant_section": "Implements Executive Council Resolution No. 54 of 2021 for digging, permanent construction, and utility works in the public right-of-way.",
        "retrieval_date": "2026-12-29",
        "scope_of_applicability": "Public road, pavement, and utility corridors outside the private plot",
        "retrieval_status": "official_deep_link",
    },
    {
        "id": "REG-DXB-54-2021",
        "issuing_org": "The Executive Council of Dubai",
        "title": "Executive Council Resolution No. 54 of 2021",
        "official_url": "https://dlp.dubai.gov.ae/Legislation%20Reference/2025/Administrative%20Resolution%20No.%20%28273%29%20of%202025%20Regulating%20Works%20in%20the%20Right%20of%20Way.html",
        "publication_date": "2021",
        "relevant_section": "Put into practice by Administrative Resolution No. 273 of 2025 for right-of-way works and multi-authority coordination.",
        "retrieval_date": "2026-12-29",
        "scope_of_applicability": "Dubai building permits & multi-authority right-of-way coordination",
        "retrieval_status": "official_deep_link",
    },
    {
        "id": "REG-DM-SINGLE-WINDOW",
        "issuing_org": "Dubai Municipality",
        "title": "Dubai Single Window for Building Permits",
        "official_url": "https://www.dm.gov.ae/dubai-launches-single-window-for-building-permits/",
        "publication_date": "Current portal guidance",
        "relevant_section": "Shared online window for building-permit services across licensing authorities.",
        "retrieval_date": "2026-12-29",
        "scope_of_applicability": "Building permit submission across Dubai licensing authorities",
        "retrieval_status": "official_deep_link",
    },
    {
        "id": "REG-DM-AI-PERMIT",
        "issuing_org": "Dubai Media Office / Dubai Municipality",
        "title": "Dubai AI Building Permits System",
        "official_url": "https://cd1.mediaoffice.ae/en/news/2026/august/09-08/dubai-redefines-the-future-of-building-permits-with-an-ai-system-that-issues-licences-automatically",
        "publication_date": "August 2026",
        "relevant_section": "Automated AI building-permit licensing; Plotline operates upstream during pre-submission reconciliation.",
        "retrieval_date": "2026-12-29",
        "scope_of_applicability": "Pre-submission pack consistency prior to government AI intake",
        "retrieval_status": "official_deep_link",
    },
    {
        "id": "REG-DM-UDC",
        "issuing_org": "Dubai Municipality",
        "title": "Dubai Universal Design Code (Accessibility Guidance)",
        "official_url": "https://www.dm.gov.ae/",
        "publication_date": "2017 (check latest edition)",
        "relevant_section": "Pedestrian realm, step-free access, tactile paving, accessible parking",
        "retrieval_date": "2026-12-29",
        "scope_of_applicability": "Public pavement and building entrance accessibility (synthetic 2.0m demo threshold is NOT cited as official code)",
        "retrieval_status": "offline_reference_only",
    },
    {
        "id": "REG-RTA-NOC",
        "issuing_org": "Roads and Transport Authority (RTA)",
        "title": "RTA Design NOC Service (Right-of-Way Infrastructure Works)",
        "official_url": "https://www.rta.ae/wps/portal/rta/ae/home/rta-services/service-details?serviceId=313",
        "publication_date": "Current portal guidance",
        "relevant_section": "Design NOC for proposed infrastructure works, vehicle access points, kerb cuts, and pedestrian crossings in the right-of-way.",
        "retrieval_date": "2026-12-29",
        "scope_of_applicability": "Private plot driveway interfacing with public road frontage",
        "retrieval_status": "official_deep_link",
    },
    {
        "id": "REG-RTA-CONST-NOC",
        "issuing_org": "Roads and Transport Authority (RTA)",
        "title": "RTA Construction NOC Service & Permit Coordination",
        "official_url": "https://rta.ae/wps/portal/rta/ae/home/rta-services/service-details?serviceId=315",
        "publication_date": "Current portal guidance",
        "relevant_section": "Construction NOC referencing approved drawings and service authority approvals; see also RTA NOC & permit workshop.",
        "retrieval_date": "2026-12-29",
        "scope_of_applicability": "Executing approved infrastructure works in the right-of-way",
        "retrieval_status": "official_deep_link",
    },
    {
        "id": "REG-DEWA-NOC",
        "issuing_org": "Dubai Electricity and Water Authority (DEWA)",
        "title": "DEWA Infrastructure No Objection Certificate (NOC) Guide",
        "official_url": "https://dewa.gov.ae/en/about-us/service-guide/builder-services/infrastructure-no-objection-certificate?bck=1",
        "publication_date": "Current portal guidance",
        "relevant_section": "Water main and 11kV cable corridor clearance & crossing protection in or adjacent to DEWA areas.",
        "retrieval_date": "2026-12-29",
        "scope_of_applicability": "Subsurface water and electrical utility protection",
        "retrieval_status": "official_deep_link",
    },
]


def list_regulatory_references() -> dict[str, Any]:
    return {
        "references": REGULATORY_REFERENCES,
        "count": len(REGULATORY_REFERENCES),
        "note": "Offline metadata registry. Live retrieval requires network access to official portals. Plotline never invents legal provisions.",
    }
