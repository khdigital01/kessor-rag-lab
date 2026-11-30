"""Helpers for integration, security, evaluation tests against the running Docker stack.

Run inside the rag-api container (see Makefile targets). Synthetic users and the dev password
come from the Keycloak development realm and RAG_DEV_USER_PASSWORD.
"""
from __future__ import annotations

import io
import os
import re
import time
import uuid
from functools import lru_cache
from urllib.parse import urljoin, urlsplit

import httpx
import psycopg

API = os.getenv("TEST_API_URL", "http://rag-api:8000")
PROXY = os.getenv("TEST_PROXY_URL", "http://rag-proxy:8080")
PUBLIC = os.getenv("PUBLIC_BASE_URL", "http://localhost:18080")
TOKEN_URL = os.getenv("TEST_TOKEN_URL", "http://rag-keycloak:8080/auth/realms/askbase/protocol/openid-connect/token")
PASSWORD = os.getenv("RAG_DEV_USER_PASSWORD", "")
TERMINAL = {"indexed", "failed", "quarantined", "review_required", "approved"}


def unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


@lru_cache(maxsize=32)
def _token(user: str, _bucket: int) -> str:
    r = httpx.post(TOKEN_URL, data={"grant_type": "password", "client_id": "rag-cli", "username": user,
                                    "password": PASSWORD, "scope": "openid"}, timeout=20)
    r.raise_for_status()
    return r.json()["access_token"]


def token(user: str) -> str:
    return _token(user, int(time.time() // 200))  # tokens live 300 s; refresh every 200 s


class Api:
    """Bearer-token API client for one synthetic user."""

    def __init__(self, user: str):
        self.user = user
        self.c = httpx.Client(base_url=API, timeout=180)

    def _h(self) -> dict:
        return {"Authorization": f"Bearer {token(self.user)}"}

    def get(self, path: str, **kw) -> httpx.Response:
        return self.c.get(path, headers=self._h(), **kw)

    def post(self, path: str, **kw) -> httpx.Response:
        return self.c.post(path, headers={**self._h(), **kw.pop("headers", {})}, **kw)

    def patch(self, path: str, **kw) -> httpx.Response:
        return self.c.patch(path, headers=self._h(), **kw)

    def put(self, path: str, **kw) -> httpx.Response:
        return self.c.put(path, headers=self._h(), **kw)

    def delete(self, path: str, **kw) -> httpx.Response:
        return self.c.delete(path, headers=self._h(), **kw)

    # ---------------------------------------------------------------- workflows
    def create_kb(self, name: str | None = None, **kw) -> dict:
        r = self.post("/api/v1/knowledge-bases", json={"name": name or unique("test-kb"), **kw})
        assert r.status_code == 201, r.text
        return r.json()

    def upload(self, kb_id: str, filename: str, data: bytes, **form) -> httpx.Response:
        return self.post("/api/v1/documents/upload", files={"file": (filename, io.BytesIO(data))},
                         data={"kb_id": kb_id, **{k: v for k, v in form.items() if v is not None}})

    def wait_status(self, doc_id: str, wanted: set[str] | None = None, timeout: int = 600) -> dict:
        wanted = wanted or TERMINAL
        deadline = time.time() + timeout
        while time.time() < deadline:
            d = self.get(f"/api/v1/documents/{doc_id}").json()
            if d.get("status") in wanted:
                return d
            time.sleep(2)
        raise AssertionError(f"document {doc_id} did not reach {wanted}: last {d.get('status')}")

    def wait_job(self, job_id: str, timeout: int = 900) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            j = self.get(f"/api/v1/jobs/{job_id}").json()
            if j["status"] in ("succeeded", "failed", "cancelled"):
                return j
            time.sleep(2)
        raise AssertionError(f"job {job_id} did not finish")

    def ingest_and_publish(self, kb_id: str, filename: str, data: bytes, **form) -> dict:
        """Upload, wait for draft chunks, approve all, embed and publish. Returns the document."""
        r = self.upload(kb_id, filename, data, **form)
        assert r.status_code == 202, r.text
        doc_id = str(r.json()["document"]["id"])
        doc = self.wait_status(doc_id)
        assert doc["status"] in ("review_required", "indexed"), doc
        if doc["status"] == "indexed":
            return doc
        chunks = self.get(f"/api/v1/documents/{doc_id}/chunks").json()
        set_id = chunks["chunk_set"]["id"]
        assert self.post(f"/api/v1/chunk-sets/{set_id}/approve-all").status_code == 200
        pub = self.post(f"/api/v1/chunk-sets/{set_id}/publish", json={"embed_if_needed": True}).json()
        if pub.get("status") == "embedding":
            job = self.wait_job(str(pub["job"]["id"]))
            assert job["status"] == "succeeded", job
        return self.wait_status(doc_id, {"indexed"}, timeout=120)

    def search(self, method: str, query: str, **kw) -> dict:
        r = self.post(f"/api/v1/search/{method}", json={"query": query, **kw})
        assert r.status_code == 200, r.text
        return r.json()


# -------------------------------------------------------------------- local sign-in
def local_login(user: str, password: str | None = None, next_url: str = "/dashboard") -> httpx.Client:
    """Sign in with a local account through the proxy, as the browser login form does."""
    pub = urlsplit(PUBLIC)
    c = httpx.Client(base_url=PROXY, timeout=60, headers={"Host": pub.netloc})
    r = c.post("/api/v1/auth/local-login", json={"username": user, "password": password or PASSWORD, "next": next_url})
    assert r.status_code == 200, r.text
    session_cookie = next((h for h in r.headers.get_list("set-cookie") if h.startswith("rag_session=")), "")
    c.cookies.set("rag_session", session_cookie.split("=", 1)[1].split(";", 1)[0])
    c.session_cookie_header = session_cookie
    c.login_response = r.json()
    return c


def csrf(c: httpx.Client) -> dict:
    return {"X-CSRF-Token": c.get("/api/v1/me").json()["csrf_token"]}


def sso_enabled() -> bool:
    return bool(httpx.get(f"{API}/api/v1/auth/config", timeout=10).json().get("sso"))


# -------------------------------------------------------------------- browser-style sign-in
def browser_login(user: str) -> httpx.Client:
    """Run the real authorization-code + PKCE flow through the proxy, as a browser would, and
    return a client holding the HttpOnly session cookie.

    Keycloak 26 marks its login cookies Secure; browsers still send them to http://localhost
    (a secure context). httpx does not, so this helper keeps the cookies itself."""
    pub = urlsplit(PUBLIC)
    jar: dict[str, str] = {}

    def to_proxy(url: str) -> str:
        u = urlsplit(url)
        if u.netloc == pub.netloc:
            p = urlsplit(PROXY)
            return u._replace(scheme=p.scheme, netloc=p.netloc).geturl()
        return url

    raw = httpx.Client(timeout=30, follow_redirects=False)
    session_header = ""

    def go(method: str, url: str, **kw) -> httpx.Response:
        nonlocal session_header
        headers = {"Host": pub.netloc}
        if jar:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in jar.items())
        raw.cookies.clear()
        r = raw.request(method, to_proxy(url), headers=headers, **kw)
        for h in r.headers.get_list("set-cookie"):
            name, _, rest = h.partition("=")
            value = rest.split(";", 1)[0]
            if name == "rag_session":
                session_header = h
            if value and "max-age=0" not in h.lower():
                jar[name] = value
            else:
                jar.pop(name, None)
        return r

    r = go("GET", f"{PUBLIC}/api/v1/auth/login", params={"next": "/dashboard"})
    for _ in range(10):
        if r.status_code in (301, 302, 303):
            r = go("GET", urljoin(str(r.url), r.headers["location"]))
            continue
        break
    m = re.search(r'action="([^"]+)"', r.text)
    assert m, "Keycloak login form not found"
    r = go("POST", m.group(1).replace("&amp;", "&"), data={"username": user, "password": PASSWORD, "credentialId": ""})
    for _ in range(10):
        if r.status_code in (301, 302, 303):
            loc = urljoin(str(r.url), r.headers["location"])
            if urlsplit(loc).path == "/dashboard":
                break
            r = go("GET", loc)
            continue
        break
    assert "rag_session" in jar, f"no session cookie (last status {r.status_code})"
    c = httpx.Client(base_url=PROXY, timeout=30, headers={"Host": pub.netloc})
    c.cookies.set("rag_session", jar["rag_session"])
    c.session_cookie_header = session_header
    return c


# -------------------------------------------------------------------- direct database access (RLS tests)
def app_db() -> psycopg.Connection:
    """Connect exactly like the API runtime role (rag_app)."""
    return psycopg.connect(host=os.getenv("DB_HOST", "rag-postgres"), dbname=os.getenv("DB_NAME", "rag"),
                           user=os.getenv("DB_USER", "rag_app"), password=os.getenv("DB_PASSWORD", ""), autocommit=False)


def set_ctx(cur, org_id: str = "", user_id: str = "", role_ids: str = "", clearance: int = -1) -> None:  # noqa: ANN001
    cur.execute("SELECT set_config('app.org_id', %s, true), set_config('app.user_id', %s, true), "
                "set_config('app.role_ids', %s, true), set_config('app.clearance', %s, true)",
                (org_id, user_id, role_ids, str(clearance)))


def eicar() -> bytes:
    # Built at runtime so the repository never contains the EICAR test string verbatim.
    return ("X5O!P%@AP[4\\PZX54(P^)7CC)7}$" + "EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*").encode()
