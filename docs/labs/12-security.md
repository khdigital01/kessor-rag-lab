# Lab 12: Security gateway, isolation and prompt injection

**Goal:** see the controls that keep data where it belongs.

## Exercises

1. **Credentials in a question.** Ask → Preview prompt (Local) with
   `my password is Hunter2Secret! why does MySQL refuse?` → the password is replaced by
   `[REDACTED:password_phrase]` and the question is classified `restricted`, so even the **local**
   model is denied. Switch to External: the preview lists every failed check (measured):
   external disabled, missing `llm.external`, "credentials detected (password_assignment,
   password_phrase); redaction alone is not trusted", "restricted content must not leave the platform".
2. **Prompt injection.** Preview `customer FAQ` limited to the KB *Prompt-injection lab (synthetic)*:
   the source is flagged `override_instructions`, `role_change`, `prompt_exfiltration`,
   `tool_invocation` (measured). The decision is the same as without the injected text: retrieved
   text cannot authorize anything. With `RAG_LLM_INJECTION_ACTION=exclude` the source is dropped.
3. **Classification.** As `readonly.dev` you cannot see confidential documents in search, chat,
   preview or traces. As `admin.dev` (no confidential clearance by default) neither.
4. **Tenant isolation.** Sign in as `outsider.dev` (another organization) and search for
   `CVE-2021-44228`: no results from the main organization, in any mode.
5. **Security page** (`/admin/security`, admin or auditor): policy matrix, blocked requests,
   redaction events, model inventory.

## Policy summary

| Classification | Local | External |
|---|---|---|
| public | allow | only when enabled |
| internal | allow | deny |
| confidential | cleared users only | deny |
| restricted | deny | deny |

## សេចក្ដីពន្យល់ជាភាសាខ្មែរ

Security gateway ពិនិត្យរាល់សំណើមុនផ្ញើទៅម៉ូដែល៖ ចាត់ថ្នាក់ទិន្នន័យ លុបពាក្យសម្ងាត់ និងបដិសេធ
ទិន្នន័យសម្ងាត់មិនឲ្យចេញក្រៅ។ អត្ថបទក្នុងឯកសារមិនអាចផ្លាស់ប្ដូរគោលការណ៍សុវត្ថិភាពបានទេ។
