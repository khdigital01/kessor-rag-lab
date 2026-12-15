# Data classification

Every document has exactly one classification. Users have a clearance level. Access and LLM
routing both derive from these two values.

| Level | Value | Meaning | Examples | Default handling |
|---|---|---|---|---|
| 0 | `public` | approved for anyone | published product docs, public CVE advisories | readable by everyone in the organization with access to the knowledge base; the only level that may be sent to an external LLM, and only when enabled |
| 1 | `internal` | for staff | runbooks, internal FAQs | default knowledge-base classification; local LLM allowed; external denied |
| 2 | `confidential` | need-to-know | customer configurations, incident reports | users with clearance ≥ 2; local LLM only for cleared users; external denied |
| 3 | `restricted` | highest | credentials, security investigations, legal | ACL required; never sent to an LLM unless `LLM_LOCAL_ALLOW_RESTRICTED=true` (local only); external denied |

## Rules

* **Who sets it:** the uploader chooses at upload; otherwise the knowledge base's default
  classification applies (`internal` unless the knowledge base sets another). Never above the
  uploader's own clearance (`classification_above_clearance`). Changes are audited.
* **Clearance:** set by a Security Engineer or Platform Administrator, never for oneself, never above
  their own, always with a reason. A Platform Administrator has **no implicit clearance**.
* **Inheritance:** chunks, revisions, vectors and search results inherit the document's
  classification and visibility (PostgreSQL RLS).
* **User text:** questions and conversation history count as `internal`; `confidential` if personal
  data is detected; `restricted` if credentials are detected.
* **Unknown or missing classification** counts as `restricted` (deny by default).
* **Requests:** an LLM request takes the most restrictive classification of everything included.

## Sensitive-content detection

Uploads and chunks are scanned for private keys, cloud keys, password assignments, tokens, JWTs,
e-mail addresses, Cambodian phone numbers, public IPs and Luhn-valid card numbers. Findings are
flags (types and counts) shown to reviewers; they do not change the classification automatically.
Reviewers should raise the classification of documents with credential findings or remove the
secrets. Detection is pattern-based and can miss data or flag false positives.

## Khmer (សេចក្ដីសង្ខេប)

ឯកសារនីមួយៗមានចំណាត់ថ្នាក់មួយ៖ សាធារណៈ (public), ផ្ទៃក្នុង (internal), សម្ងាត់ (confidential),
ហាមឃាត់ (restricted)។ អ្នកប្រើមើលឃើញតែឯកសារដែលមិនលើសកម្រិតសិទ្ធិរបស់ខ្លួន។ មានតែទិន្នន័យ
សាធារណៈប៉ុណ្ណោះ ដែលអាចផ្ញើទៅម៉ូដែល LLM ខាងក្រៅ ហើយលុះត្រាតែបានបើក ALLOW_EXTERNAL_LLM។
