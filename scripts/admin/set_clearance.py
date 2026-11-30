#!/usr/bin/env python3
"""Break-glass clearance change, run by an operator with database access (rag_migrator role).

Inside the application nobody can grant clearance above their own, so the first confidential or
restricted clearance has to be assigned out of band. Every change is written to the audit log.

  make set-clearance USER=security.dev LEVEL=restricted REASON="Initial security officer"
"""
from __future__ import annotations

import json
import sys

from sqlalchemy import text

from shared.constants import CLASSIFICATIONS
from shared.db import plain_session


def main(username: str, level: str, reason: str) -> int:
    if level not in CLASSIFICATIONS:
        print(f"level must be one of {', '.join(CLASSIFICATIONS)}", file=sys.stderr)
        return 2
    if len(reason.strip()) < 5:
        print("a reason of at least 5 characters is required", file=sys.stderr)
        return 2
    with plain_session() as db:
        row = db.execute(text("""SELECT u.id FROM users u LEFT JOIN local_credentials lc ON lc.user_id = u.id
                                 WHERE lower(lc.username) = lower(:n) OR lower(u.email) = lower(:n)"""), {"n": username}).first()
        if row is None:
            print(f"user '{username}' not found", file=sys.stderr)
            return 1
        rows = db.execute(text("""UPDATE memberships SET clearance = :c, managed_by_idp = false, updated_at = now()
                                  WHERE user_id = :u RETURNING org_id"""), {"c": level, "u": row.id}).all()
        for (org_id,) in rows:
            db.execute(text("""INSERT INTO audit_events (org_id, actor_type, action, resource_type, resource_id, details)
                               VALUES (:o, 'system', 'admin.clearance_change', 'user', :u, CAST(:d AS jsonb))"""),
                       {"o": org_id, "u": str(row.id), "d": json.dumps({"to": level, "reason": reason, "via": "break-glass script"})})
    print(f"clearance of '{username}' set to {level} in {len(rows)} organization(s)")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 4:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(*sys.argv[1:]))
