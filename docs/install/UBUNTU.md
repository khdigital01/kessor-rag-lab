# Install KESSOR RAG Lab on an Ubuntu server (DP CLOUD)

This guide installs the full lab on one Ubuntu server, reachable over HTTPS on your own domain
name. We recommend a **DP CLOUD** server, the local cloud in Cambodia. Use **DP CLOUD S3** as
well if you plan to load many documents.

To try the lab on your own computer first, follow the
[Quick start in the README](../../README.md#quick-start-your-computer-for-testing) instead. That setup is for testing only.

> **Status (2026-12-15).** This guide was written from the project's code and settings. These
> parts were checked one by one:
> - the S3 connection: bucket creation, upload, download and delete against an S3-compatible
>   test server;
> - the settings and password files: who owns them and who can read them;
> - the production Compose configuration.
>
> A complete install on a fresh Ubuntu server has **not** been run yet. Treat your first DP
> CLOUD install as a test, and see [Things to check on the first install](#9-things-to-check-on-the-first-install).

## Why DP CLOUD

KESSOR RAG Lab processes everything itself: text extraction, chunking, BGE-M3 embeddings,
keyword, semantic and hybrid search. No external AI service is needed, and external AI is off by
default. Suppose you run the lab on a DP CLOUD server, keep the files in DP CLOUD S3, and leave
external AI off. Then these stay on DP CLOUD in Cambodia:
- your documents;
- the text pieces (chunks);
- the vectors;
- the search index.

The server still downloads from the internet: Ubuntu and Docker updates, container images, the
BGE-M3 model (once, from Hugging Face) and virus signatures. Those are downloads, not your
documents. If an administrator turns on an external AI provider, the top chunks of a question
classified PUBLIC can be sent to that provider. See [EXTERNAL_LLM_POLICY.md](../security/EXTERNAL_LLM_POLICY.md).

The lab has no dependency on DP CLOUD. The same steps work on any Ubuntu server.

## 1. What you need

| | Minimum | For many documents |
|---|---|---|
| CPU | 4 vCPU | 8 vCPU |
| Memory | 8 GB RAM | 16 GB RAM |
| Disk | 60 GB SSD | 100 GB SSD, plus DP CLOUD S3 for the original files |
| System | Ubuntu Server 24.04 LTS or 22.04 LTS (x86-64 or ARM64) | same |

- **Memory:** the stack needs about 6 GB at rest. The embedding model uses about 2.5 GB while it
  works.
- **Disk:** the first start downloads about 4 GB of images and the 2.3 GB model, and builds the
  application images on the server.
- **GPU:** not needed.

You also need:
- **A domain name** for the lab, for example `lab.example.com`, with a DNS `A` record that points
  to the server's public IP address.
- **SSH access** to the server, with a user that can run `sudo`.
- **Firewall:** in the DP CLOUD firewall or security group, allow TCP **22** (SSH), **80** and
  **443** only.
- **Optional, DP CLOUD S3:** a private bucket and an access key that can use only that bucket.

## 2. Prepare Ubuntu

Connect with SSH, then update the system and install the basic tools:

```bash
sudo apt-get update && sudo apt-get -y upgrade
sudo apt-get install -y ca-certificates curl git make ufw
```

Install Docker Engine and the Compose plugin from Docker's official repository:

```bash
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}") stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker "$USER"
```

Log out and log in again so that your user can run `docker`. Then check both:

```bash
docker version
docker compose version     # needs v2.24.4 or newer
```

Turn on the server firewall. Allow SSH **before** you enable it:

```bash
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

Docker manages its own firewall rules for published ports, and those rules bypass `ufw`. Only the
reverse proxy publishes ports (80 and 443). The database, Redis, storage and AI services have no
published ports, so they can't be reached from outside the server.

## 3. Get the code and create the secrets

```bash
git clone <repository-url> kessor-rag-lab
cd kessor-rag-lab
make env        # creates .env (settings) with random values
make secrets    # creates ./secrets/* (passwords used in production)
```

- **`.env`** is readable only by you.
- **`./secrets/`** can be opened only by you, and Docker hands each file to the service that needs
  it.
- **Never commit `.env` or `./secrets/` to Git.**

## 4. HTTPS certificate (Let's Encrypt)

Get a free certificate while port 80 is still unused:

```bash
sudo apt-get install -y certbot
sudo certbot certonly --standalone -d lab.example.com
sudo cp /etc/letsencrypt/live/lab.example.com/fullchain.pem secrets/tls/tls.crt
sudo cp /etc/letsencrypt/live/lab.example.com/privkey.pem   secrets/tls/tls.key
sudo chown "$USER": secrets/tls/tls.crt secrets/tls/tls.key
chmod 644 secrets/tls/tls.crt && chmod 600 secrets/tls/tls.key
```

Let's Encrypt certificates last 90 days. To renew them automatically, add a hook that stops the
proxy for a few seconds and copies the new files. Replace `/home/ubuntu/kessor-rag-lab` with the
real path of your folder:

```bash
sudo tee /etc/letsencrypt/renewal-hooks/pre/kessor-rag-lab.sh > /dev/null <<'EOF'
#!/bin/sh
cd /home/ubuntu/kessor-rag-lab && docker compose stop rag-proxy
EOF
sudo tee /etc/letsencrypt/renewal-hooks/post/kessor-rag-lab.sh > /dev/null <<'EOF'
#!/bin/sh
cd /home/ubuntu/kessor-rag-lab || exit 1
cp /etc/letsencrypt/live/lab.example.com/fullchain.pem secrets/tls/tls.crt
cp /etc/letsencrypt/live/lab.example.com/privkey.pem secrets/tls/tls.key
docker compose start rag-proxy
EOF
sudo chmod +x /etc/letsencrypt/renewal-hooks/pre/kessor-rag-lab.sh /etc/letsencrypt/renewal-hooks/post/kessor-rag-lab.sh
sudo certbot renew --dry-run
```

## 5. Production settings

Open `.env` with `nano .env` and change these lines. Leave every other line as it is.

```bash
COMPOSE_FILE=compose.yml:compose.prod.yml
APP_ENV=production
RAG_PUBLIC_BASE_URL=https://lab.example.com
RAG_OIDC_ISSUER=https://lab.example.com/auth/realms/askbase
RAG_AUTH_SYNC_ROLES_FROM_IDP=false
RAG_DOCUMENT_PURGE_AFTER_DAYS=30
```

- **Internal `askbase` names:** keep `COMPOSE_PROJECT_NAME=askbase` and the `askbase` realm.
  They are internal names, explained in [BRANDING.md](../BRANDING.md).
- **Where passwords come from:** in production the passwords come from `./secrets/`, not from
  `.env`.
- **Development users:** they are not created in production.

## 6. Optional: keep the documents in DP CLOUD S3

Without this step, the original files are kept on the server's disk in the bundled storage
container. That is fine for a class or a small team. For many documents, use DP CLOUD S3. Search
data (text pieces, vectors and the search index) always stays in PostgreSQL on the server.

1. In DP CLOUD, create a **private** bucket, for example `kessor-rag-lab-documents`. Create an
   access key that can use only this bucket. If DP CLOUD S3 offers server-side encryption and
   versioning, turn them on.
2. In `.env`, add the S3 file to `COMPOSE_FILE` and fill in the DP CLOUD S3 details:

   ```bash
   COMPOSE_FILE=compose.yml:compose.prod.yml:compose.external-s3.yml
   RAG_S3_ENDPOINT_URL=https://<DP CLOUD S3 endpoint>
   RAG_S3_REGION=<DP CLOUD S3 region>
   RAG_S3_BUCKET=kessor-rag-lab-documents
   ```

3. Store the access key and secret key in the secret files. The commands read them without
   showing them on screen or saving them in your shell history:

   ```bash
   read -rsp "DP CLOUD S3 access key: " K && printf '%s' "$K" > secrets/s3_access_key && unset K; echo
   read -rsp "DP CLOUD S3 secret key: " K && printf '%s' "$K" > secrets/s3_secret_key && unset K; echo
   ```

[compose.external-s3.yml](../../compose.external-s3.yml) does two things:
- It stops the bundled storage container.
- It lets the small setup step that creates the bucket (also used by `make backup`) reach DP
  CLOUD S3.

The storage service must accept path-style requests with AWS Signature Version 4, as most
S3-compatible services do. This was tested against an S3-compatible test server, not yet against
DP CLOUD S3 itself.

## 7. Start the lab

```bash
export RAG_OIDC_CLIENT_SECRET="$(cat secrets/oidc_client_secret)"   # first start only (sign-in realm import)
docker compose up -d --build
make ps
make health
```

The first start takes a while (often 15 to 30 minutes). It builds the images, downloads the
BGE-M3 model once, prepares the database and downloads virus signatures. Then open
`https://lab.example.com`.

## 8. First sign-in and daily use

1. Show the first administrator's password with `cat secrets/bootstrap_admin_password`.
2. Sign in as `admin` with that password. You must choose a new password.
3. Under **Admin → Users**, create a named account for each person, with the right role and
   clearance.
4. Then disable the `admin` account.

| Task | Command |
|---|---|
| Status of every service | `make ps` |
| Health check | `make health` |
| Logs of one service | `make logs s=rag-api` |
| Stop (data is kept) | `make down` |
| Update to a new version | `git pull && docker compose up -d --build` |
| Back up database, files and settings | `make backup` (then copy `backups/<time>` off the server, encrypted) |
| Check a backup | `make backup-verify BACKUP=backups/<time>` |

Backups contain your documents. Encrypt them before you copy them anywhere; see
[deployment.md](../deployment.md#backup-and-restore). A good place for the encrypted copy is a
separate DP CLOUD S3 bucket.

## 9. Things to check on the first install

These points could not be checked without a real Ubuntu server:

- **Secret file permissions.** On 2026-12-15, `make env` and `make secrets` were changed for
  Linux:
  - `.env` is now owned by your user;
  - the files in `./secrets/` can be read by the services;
  - the `./secrets/` folder stays private to you.

  If a service reports "permission denied" for `/run/secrets/...`, run `ls -l secrets` and report
  what it shows.
- **Keycloak** (single sign-on) reads its database password from a file in production. Single
  sign-on is off by default, and local username and password sign-in does not need Keycloak to
  answer. If `make ps` shows `rag-keycloak` restarting, local sign-in should still work. Report
  the Keycloak log (`make logs s=rag-keycloak`).
- **Memory.** If services restart with exit code 137, the server is out of memory. Use 16 GB RAM
  or more swap.

Send any failure, with the output of `make ps` and the failing service's log, to the project
maintainers so this guide can be corrected.
