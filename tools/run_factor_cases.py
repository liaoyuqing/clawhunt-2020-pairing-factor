"""Acceptance evidence: run the ten fictional pairs against the live database.

Prints one tab-separated line per case (expected vs measured), then the AC2
contrast (the same AI tag before and after confirmation) and a summary.  Exit
code 1 means at least one case disagreed with its expected value.
"""
from __future__ import annotations

import os
import sys
import uuid
from decimal import Decimal

from sqlalchemy import select

from app.core.auth import Principal, ROLE_OPS_SUPERVISOR
from app.core.db import build_engine, build_session_factory, session_scope
from app.match.factor import Candidate, CapabilityTag, score_candidate
from app.match.pairings import PairingChange, current_algo_version, publish_revision
from app.match.seed import seed_pairings
from tests.support import FACTOR_CASES, candidate_for

ORG_ID = uuid.UUID(os.environ.get("MATCH_ORG_ID", "11111111-1111-4111-8111-111111111111"))
SITE_ID = uuid.UUID(os.environ.get("MATCH_SITE_ID", "22222222-2222-4222-8222-222222222222"))
ACTOR = os.environ.get("MATCH_SEED_ACTOR", "ops-supervisor-01")


def _ops() -> Principal:
    return Principal.build(
        actor_id=ACTOR, org_id=ORG_ID, site_id=SITE_ID, roles=[ROLE_OPS_SUPERVISOR]
    )


def main() -> int:
    engine = build_engine()
    factory = build_session_factory(engine)
    failures = 0
    try:
        with session_scope(factory) as session:
            seeded = seed_pairings(session, org_id=ORG_ID, site_id=SITE_ID, actor=ACTOR)
            version = current_algo_version(session, org_id=ORG_ID, site_id=SITE_ID)
            print(
                f"tenant org_id={ORG_ID} site_id={SITE_ID} algo_version={version} "
                f"seed_inserted={seeded.inserted}"
            )
            header = (
                "case\tdemand_type_code\tcapability_code\tsource_field\t"
                "expected\tactual\tmatched\talgo_version\tconfirmed_at\tstatus"
            )
            print(header)
            for case in FACTOR_CASES:
                score = score_candidate(
                    session,
                    org_id=ORG_ID,
                    site_id=SITE_ID,
                    demand_type_code=case.demand_type_code,
                    candidate=candidate_for(case),
                )
                evidence = score.to_evidence()
                ok = abs(score.score - case.expected) < 1e-9
                failures += 0 if ok else 1
                print(
                    f"{case.case_id}\t{case.demand_type_code}\t{case.capability_code}\t"
                    f"{evidence['source_field']}\t{case.expected:.1f}\t{score.score:.1f}\t"
                    f"{evidence['capability_code']}\t{score.algo_version}\t"
                    f"{evidence['confirmed_at']}\t{'PASS' if ok else 'FAIL'}"
                )
            unconfirmed = Candidate(
                "company-ac2",
                (
                    CapabilityTag(
                        "cap_channel_resource",
                        "company.tags.capability",
                        tag_source="ai",
                    ),
                ),
            )
            confirmed = Candidate(
                "company-ac2",
                (
                    CapabilityTag(
                        "cap_channel_resource",
                        "company.tags.capability",
                        tag_source="ai",
                        confirmed_at=candidate_for(FACTOR_CASES[0]).capabilities[0].confirmed_at,
                    ),
                ),
            )
            before = score_candidate(
                session,
                org_id=ORG_ID,
                site_id=SITE_ID,
                demand_type_code="demand_customer",
                candidate=unconfirmed,
            )
            after = score_candidate(
                session,
                org_id=ORG_ID,
                site_id=SITE_ID,
                demand_type_code="demand_customer",
                candidate=confirmed,
            )
            print(
                f"ac2_unconfirmed_ai score={before.score:.1f} skipped={len(before.skipped)} "
                f"matched={len(before.matched)}"
            )
            print(
                f"ac2_confirmed_ai score={after.score:.1f} skipped={len(after.skipped)} "
                f"matched={len(after.matched)} confirmed_at={after.to_evidence()['confirmed_at']}"
            )
            print(
                f"summary cases={len(FACTOR_CASES)} passed={len(FACTOR_CASES) - failures} "
                f"failed={failures}"
            )
            if before.score != 0.0 or after.score != 1.0:
                failures += 1
    finally:
        engine.dispose()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
