#!/usr/bin/env python3
"""Create ./secrets/* files for compose.prod.yml (Docker secrets). Existing files are kept.

The OIDC client secret must match the client configured in the identity provider: for the
bundled Keycloak realm it is imported from this file's value; for company SSO, replace it with
the secret issued by the SSO administrators. Do not commit ./secrets.
"""
import secrets
import sys
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else "secrets")
root.mkdir(mode=0o700, exist_ok=True)
(root / "tls").mkdir(mode=0o700, exist_ok=True)
names = ["postgres_password", "db_migrator_password", "db_app_password", "db_worker_password", "keycloak_db_password",
         "redis_password", "s3_access_key", "s3_secret_key", "oidc_client_secret", "bootstrap_admin_password"]
for n in names:
    f = root / n
    if f.exists():
        print(f"kept    {f}")
        continue
    f.write_text(secrets.token_urlsafe(32))
    print(f"created {f}")
# Compose (without Swarm) bind-mounts secret files with their host permissions, and the services
# read them as non-root users (app uid 10001, postgres, keycloak). The files are therefore 0644;
# the 0700 directory is what keeps other host users out.
root.chmod(0o700)
for n in names:
    (root / n).chmod(0o644)
print(f"First administrator: username 'admin' (RAG_BOOTSTRAP_ADMIN_USERNAME), password in {root}/bootstrap_admin_password; "
      "it must be changed at first sign-in.")
if not (root / "tls" / "tls.crt").exists():
    print(f"NOTE: place the production certificate chain and key at {root}/tls/tls.crt and {root}/tls/tls.key")
