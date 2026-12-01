"""Evidence run for the HTTP surface against the live database.

Prints what GET /api/match/pairings returns for the current version and what
POST /api/match/factor/score returns for one fictional candidate, using the
in-process test client (no listening socket is opened).
"""
from __future__ import annotations

import os
import sys
import uuid

from fastapi.testclient import TestClient

from app.main import create_app

ORG_ID = os.environ.get("MATCH_ORG_ID", "11111111-1111-4111-8111-111111111111")
SITE_ID = os.environ.get("MATCH_SITE_ID", "22222222-2222-4222-8222-222222222222")
ACTOR = os.environ.get("MATCH_SEED_ACTOR", "ops-supervisor-01")

HEADERS = {
    "x-actor-id": ACTOR,
    "x-org-id": ORG_ID,
    "x-site-id": SITE_ID,
    "x-actor-roles": "member",
}


def main() -> int:
    client = TestClient(create_app())
    listing = client.get("/api/match/pairings", headers=HEADERS)
    body = listing.json()
    print(f"GET /api/match/pairings status={listing.status_code}")
    print(
        f"algo_version={body['algo_version']} is_current={body['is_current']} "
        f"count={body['count']} versions={body['available_versions']}"
    )
    for item in body["items"]:
        print(
            f"  {item['demand_type_code']}\t{item['capability_code']}\t"
            f"{item['strength']:.1f}\t{item['created_by']}"
        )
    anonymous = client.get("/api/match/pairings")
    print(f"GET without actor headers status={anonymous.status_code}")
    payload = {
        "demand_type_code": "demand_customer",
        "candidate_id": "supply-demo-01",
        "capabilities": [
            {
                "code": "cap_channel_resource",
                "source_field": "supply_item.capability",
                "tag_source": "manual",
                "confirmed_at": "2026-11-20T09:30:00+00:00",
                "source_id": "supply-demo-01",
            }
        ],
    }
    scored = client.post("/api/match/factor/score", json=payload, headers=HEADERS)
    result = scored.json()
    print(f"POST /api/match/factor/score status={scored.status_code}")
    print(f"score={result['score']:.1f}")
    for key in ("demand_type_code", "capability_code", "source_field", "confirmed_at"):
        print(f"evidence.{key}={result['evidence'][key]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
