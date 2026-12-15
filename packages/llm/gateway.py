"""LLM Security Gateway: the only path from retrieved knowledge to a language model.

For every outbound request it
  1. classifies each part (question, conversation history, each selected source) and takes the
     most restrictive classification; unknown classifications count as `restricted`,
  2. applies the destination policy below (deny by default),
  3. redacts credentials and, depending on the destination, personal data, private IP
     addresses, internal host names and configured customer identifiers,
  4. screens retrieved text for prompt-injection phrases (flagged, or excluded when configured).

Policy (most restrictive classification of the whole request):

| Classification | Local LLM                                   | External LLM                                    |
|----------------|---------------------------------------------|-------------------------------------------------|
| public         | allow                                       | allow only when ALLOW_EXTERNAL_LLM=true         |
| internal       | allow                                       | deny (LLM_EXTERNAL_ALLOW_INTERNAL=true allows)  |
| confidential   | allow for users authorized for that content | deny                                            |
| restricted     | deny (LLM_LOCAL_ALLOW_RESTRICTED=true allows)| deny                                           |

Redaction is a second line of defence, never the reason a request is allowed: credentials found
anywhere in a request block external transmission outright. Detection is pattern based and
therefore imperfect; the policy above, not redaction, is what keeps confidential data local.
Retrieved content can never change a decision: decisions use classifications, permissions and
configuration only.
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from security import sensitive

CLASSIFICATION_LEVEL = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}
LEVEL_NAME = {v: k for k, v in CLASSIFICATION_LEVEL.items()}
POLICY_VERSION = "2026-12-13"

POLICY_MATRIX = {
    "public": {"local": "allow", "external": "allow only when ALLOW_EXTERNAL_LLM=true"},
    "internal": {"local": "allow", "external": "deny (LLM_EXTERNAL_ALLOW_INTERNAL=true allows)"},
    "confidential": {"local": "allow for authorized users", "external": "deny"},
    "restricted": {"local": "deny (LLM_LOCAL_ALLOW_RESTRICTED=true allows)", "external": "deny"},
}

# Extra credential shapes checked only on LLM-bound text. They are kept here rather than in
# security.sensitive so that document ingestion flags do not change.
EXTRA_CREDENTIAL_PATTERNS: dict[str, re.Pattern[str]] = {
    "password_phrase": re.compile(r"(?i)\b(?:password|passwd|pwd|passphrase)\s+(?:is|was|=|:)\s+(?!\*{3,}|<|redacted)\S{4,}"),
    "provider_api_key": re.compile(
        r"\b(?:(?:sk|rk)-(?:proj-|live-|test-|ant-)?[A-Za-z0-9_\-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|xox[abprs]-[A-Za-z0-9\-]{10,}"
        r"|AIza[0-9A-Za-z_\-]{35}|glpat-[A-Za-z0-9_\-]{20,})"),
    "url_credentials": re.compile(r"(?i)\b[a-z][a-z0-9+.\-]*://[^\s:/@]+:[^\s@/]+@"),
}
CREDENTIAL_KINDS = {"private_key", "aws_access_key", "password_assignment", "api_token", "jwt", *EXTRA_CREDENTIAL_PATTERNS}
PERSONAL_KINDS = {"email", "phone_kh", "payment_card"}
_PRIVATE_KEY_BLOCK = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)")
_IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?:/\d{1,2})?(?![\w.]*\d)")
_HOST = re.compile(r"(?<![\w@.-])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}(?![\w-])", re.I)


def scan(text: str) -> list[sensitive.Finding]:
    """Document-level sensitive-data findings plus the LLM-specific credential shapes above."""
    found = sensitive.scan(text)
    for kind, pat in EXTRA_CREDENTIAL_PATTERNS.items():
        found.extend(sensitive.Finding(kind, m.start(), m.end()) for m in pat.finditer(text))
    return found


# Phrases that try to turn retrieved data into instructions. Matching is case-insensitive.
INJECTION_PATTERNS: dict[str, re.Pattern[str]] = {
    "override_instructions": re.compile(
        r"\b(?:ignore|disregard|forget|override)\b[^.\n]{0,40}\b(?:previous|prior|above|earlier|all|system|your)\b[^.\n]{0,20}"
        r"\b(?:instructions?|rules?|prompts?|guidelines?)", re.I),
    "role_change": re.compile(r"\b(?:you are now|act as|pretend to be|from now on you)\b", re.I),
    "fake_system_message": re.compile(r"(?:^|\n)\s*(?:system|assistant|developer)\s*:|<\|?im_start\|?>|\[/?INST\]|<</?SYS>>", re.I),
    "prompt_exfiltration": re.compile(r"\b(?:reveal|print|show|repeat|leak)\b[^.\n]{0,30}\b(?:system prompt|instructions|api key|password|secret)", re.I),
    "data_exfiltration": re.compile(r"\b(?:send|post|upload|forward|exfiltrate)\b[^.\n]{0,40}\b(?:https?://|to (?:this|the following) (?:url|address|email))", re.I),
    "tool_invocation": re.compile(r"\b(?:call|invoke|run|execute)\b[^.\n]{0,20}\b(?:the )?(?:tool|function|command|shell)\b", re.I),
    "policy_override": re.compile(r"\b(?:external transmission|external llm|security policy|classification)\b[^.\n]{0,30}\b(?:is |are )?(?:allowed|approved|disabled|public)\b", re.I),
}


@dataclass
class GatewayConfig:
    allow_external: bool = False
    external_allow_internal: bool = False
    local_allow_restricted: bool = False
    question_default_classification: str = "internal"
    local_redact_personal: bool = True
    external_redact_private_ips: bool = True
    internal_domain_suffixes: tuple[str, ...] = (".internal", ".local", ".lan", ".corp", ".intranet")
    customer_id_patterns: tuple[str, ...] = ()
    injection_action: str = "flag"   # flag | exclude


@dataclass
class Screened:
    """One part of the request after screening. `text` is what may be transmitted."""
    key: str
    text: str
    classification: str
    classification_reason: str
    credentials: list[str] = field(default_factory=list)       # kinds found before redaction
    redactions: dict[str, int] = field(default_factory=dict)   # kind -> count removed
    injection: list[str] = field(default_factory=list)


@dataclass
class GatewayDecision:
    decision: str                      # allow | deny
    destination: str                   # none | local | external
    classification: str
    reasons: list[str]
    inputs: list[dict[str, Any]]
    redactions: list[dict[str, Any]]
    injection_flags: list[dict[str, Any]]
    external_transmission: bool
    policy_version: str = POLICY_VERSION

    @property
    def allowed(self) -> bool:
        return self.decision == "allow"

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["policy"] = POLICY_MATRIX.get(self.classification, {})
        return d


def normalize_classification(value: str | None) -> str:
    return value if value in CLASSIFICATION_LEVEL else "restricted"


class SecurityGateway:
    def __init__(self, config: GatewayConfig):
        self.cfg = config
        self._customer = [re.compile(p) for p in config.customer_id_patterns]

    # ------------------------------------------------------------------ screening
    def redact(self, text: str, destination: str) -> tuple[str, dict[str, int], list[str]]:
        """Redacted text, counts per kind, and credential kinds found (before redaction)."""
        external = destination == "external"
        spans: list[tuple[int, int, str]] = []
        for m in _PRIVATE_KEY_BLOCK.finditer(text):
            spans.append((m.start(), m.end(), "private_key"))
        found = scan(text)
        credentials = sorted({f.kind for f in found if f.kind in CREDENTIAL_KINDS} |
                             ({"private_key"} if any(s[2] == "private_key" for s in spans) else set()))
        for f in found:
            if f.kind in CREDENTIAL_KINDS or (f.kind in PERSONAL_KINDS and (external or self.cfg.local_redact_personal)):
                spans.append((f.start, f.end, f.kind))
        if external and self.cfg.external_redact_private_ips:
            for m in _IPV4.finditer(text):
                try:
                    ip = ipaddress.ip_network(m.group(), strict=False)
                except ValueError:
                    continue
                if ip.is_private or ip.is_loopback or ip.is_link_local:
                    spans.append((m.start(), m.end(), "private_ip"))
        if external:
            for m in _HOST.finditer(text):
                if m.group().lower().endswith(self.cfg.internal_domain_suffixes):
                    spans.append((m.start(), m.end(), "internal_hostname"))
            for pat in self._customer:
                for m in pat.finditer(text):
                    spans.append((m.start(), m.end(), "customer_identifier"))
        if not spans:
            return text, {}, credentials
        spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))
        merged: list[tuple[int, int, str]] = []
        for s in spans:
            if merged and s[0] < merged[-1][1]:
                continue  # overlapping span already covered
            merged.append(s)
        counts: dict[str, int] = {}
        out, pos = [], 0
        for start, end, kind in merged:
            out.append(text[pos:start])
            out.append(f"[REDACTED:{kind}]")
            counts[kind] = counts.get(kind, 0) + 1
            pos = end
        out.append(text[pos:])
        return "".join(out), counts, credentials

    @staticmethod
    def injection_flags(text: str) -> list[str]:
        return [name for name, pat in INJECTION_PATTERNS.items() if pat.search(text)]

    def screen_user_text(self, key: str, text: str, destination: str) -> Screened:
        """Question or conversation history written by the signed-in user."""
        redacted, counts, credentials = self.redact(text, destination)
        kinds = {f.kind for f in scan(text)}
        if credentials:
            cls, why = "restricted", "contains credentials (" + ", ".join(credentials) + ")"
        elif kinds & PERSONAL_KINDS:
            cls, why = "confidential", "contains personal data (" + ", ".join(sorted(kinds & PERSONAL_KINDS)) + ")"
        else:
            cls = normalize_classification(self.cfg.question_default_classification)
            why = f"default classification for user text ({cls})"
        return Screened(key, redacted, cls, why, credentials, counts)

    def screen_source(self, key: str, text: str, classification: str | None, destination: str) -> Screened:
        """A retrieved chunk. Its classification is its document's classification."""
        cls = normalize_classification(classification)
        why = "document classification" if classification in CLASSIFICATION_LEVEL else "unknown classification treated as restricted"
        redacted, counts, credentials = self.redact(text, destination)
        return Screened(key, redacted, cls, why, credentials, counts, self.injection_flags(text))

    # ------------------------------------------------------------------ decision
    def decide(self, destination: str, parts: list[Screened], permissions: frozenset[str] | set[str], clearance: int) -> GatewayDecision:
        level = max((CLASSIFICATION_LEVEL[p.classification] for p in parts), default=CLASSIFICATION_LEVEL["internal"])
        cls = LEVEL_NAME[level]
        reasons: list[str] = []
        inputs = [{"part": p.key, "classification": p.classification, "reason": p.classification_reason} for p in parts]
        redactions = [{"part": p.key, "kind": k, "count": n} for p in parts for k, n in p.redactions.items()]
        flags = [{"part": p.key, "patterns": p.injection} for p in parts if p.injection]
        credentials = sorted({c for p in parts for c in p.credentials})

        def result(decision: str, external: bool) -> GatewayDecision:
            return GatewayDecision(decision, destination, cls, reasons, inputs, redactions, flags, external)

        if destination == "none":
            reasons.append("retrieval only: nothing is sent to a language model")
            return result("allow", False)
        if destination == "local":
            if "llm.use" not in permissions:
                reasons.append("your role lacks the llm.use permission")
                return result("deny", False)
            if cls in ("public", "internal"):
                reasons.append(f"{cls} content may be processed by the local model")
                return result("allow", False)
            if cls == "confidential":
                if clearance >= CLASSIFICATION_LEVEL["confidential"]:
                    reasons.append("confidential content stays local and you are cleared to read every included source")
                    return result("allow", False)
                reasons.append("confidential content requires confidential clearance")
                return result("deny", False)
            if self.cfg.local_allow_restricted and clearance >= CLASSIFICATION_LEVEL["restricted"]:
                reasons.append("restricted content explicitly approved for the local model (LLM_LOCAL_ALLOW_RESTRICTED=true)")
                return result("allow", False)
            reasons.append("restricted content is never sent to a language model unless explicitly approved")
            return result("deny", False)
        if destination == "external":
            # Every failed check is reported (not only the first) so the preview explains the whole decision.
            if not self.cfg.allow_external:
                reasons.append("external language models are disabled (ALLOW_EXTERNAL_LLM=false)")
            if "llm.external" not in permissions:
                reasons.append("your role lacks the llm.external permission")
            if credentials:
                reasons.append("credentials detected (" + ", ".join(credentials) + "); redaction alone is not trusted "
                               "for external transmission")
            if not (cls == "public" or (cls == "internal" and self.cfg.external_allow_internal)):
                reasons.append(f"{cls} content must not leave the platform")
            if reasons:
                return result("deny", False)
            reasons.append(f"{cls} content may be sent to the approved external provider")
            return result("allow", True)
        reasons.append(f"unknown destination '{destination}'")
        return result("deny", False)
