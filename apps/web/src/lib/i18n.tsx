"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type Lang = "en" | "km";

/**
 * Dictionary i18n. Keys are the English UI strings; `km` maps them to Khmer. Strings without a
 * Khmer entry fall back to English. `{name}` placeholders are interpolated.
 * Khmer wording should be reviewed by native-speaking AskBase staff before production.
 */
export const KM: Record<string, string> = {
  // navigation
  "Dashboard": "ផ្ទាំងគ្រប់គ្រង",
  "Knowledge Bases": "មូលដ្ឋានចំណេះដឹង",
  "Knowledge base": "មូលដ្ឋានចំណេះដឹង",
  "Documents": "ឯកសារ",
  "Document": "ឯកសារ",
  "Chunking Studio": "ស្ទូឌីយោបំបែកអត្ថបទ",
  "Embeddings": "វ៉ិចទ័របង្កប់",
  "Embedding jobs": "ការងារបង្កប់វ៉ិចទ័រ",
  "Search Lab": "មន្ទីរពិសោធន៍ស្វែងរក",
  "Evaluation": "ការវាយតម្លៃ",
  "Connectors": "ឧបករណ៍ភ្ជាប់",
  "Settings": "ការកំណត់",
  "Administration": "ការគ្រប់គ្រង",
  "Users": "អ្នកប្រើប្រាស់",
  "Roles": "តួនាទី",
  "Security": "សុវត្ថិភាព",
  "Audit log": "កំណត់ហេតុសវនកម្ម",
  "System": "ប្រព័ន្ធ",
  "Upload": "ផ្ទុកឡើង",
  "Upload document": "ផ្ទុកឯកសារឡើង",
  // auth
  "Username": "ឈ្មោះអ្នកប្រើ",
  "Password": "ពាក្យសម្ងាត់",
  "Sign in": "ចូល",
  "or": "ឬ",
  "Sign in with {name}": "ចូលដោយប្រើ {name}",
  "Invalid username or password.": "ឈ្មោះអ្នកប្រើ ឬពាក្យសម្ងាត់មិនត្រឹមត្រូវ។",
  "Too many failed attempts. Wait 15 minutes and try again.": "ការព្យាយាមបរាជ័យច្រើនពេក។ សូមរង់ចាំ ១៥ នាទី ហើយព្យាយាមម្តងទៀត។",
  "You are signed out.": "អ្នកបានចាកចេញហើយ។",
  "No external AI services are used.": "មិនប្រើសេវា AI ខាងក្រៅទេ។",
  "Change password": "ប្តូរពាក្យសម្ងាត់",
  "Current password": "ពាក្យសម្ងាត់បច្ចុប្បន្ន",
  "New password": "ពាក្យសម្ងាត់ថ្មី",
  "Confirm new password": "បញ្ជាក់ពាក្យសម្ងាត់ថ្មី",
  "Password changed": "បានប្តូរពាក្យសម្ងាត់",
  "The new passwords do not match": "ពាក្យសម្ងាត់ថ្មីមិនដូចគ្នាទេ",
  "Use at least {n} characters": "ប្រើយ៉ាងតិច {n} តួអក្សរ",
  "At least {n} characters. A long passphrase is best.": "យ៉ាងតិច {n} តួអក្សរ។ ឃ្លាសម្ងាត់វែងល្អបំផុត។",
  "You signed in with a temporary password. Choose a new password to continue.": "អ្នកបានចូលដោយប្រើពាក្យសម្ងាត់បណ្តោះអាសន្ន។ សូមជ្រើសរើសពាក្យសម្ងាត់ថ្មីដើម្បីបន្ត។",
  "Your account uses single sign-on. Change your password with your identity provider.": "គណនីរបស់អ្នកប្រើការចូលតែមួយ (SSO)។ សូមប្តូរពាក្យសម្ងាត់តាមរយៈអ្នកផ្តល់អត្តសញ្ញាណ។",
  "The password could not be changed": "មិនអាចប្តូរពាក្យសម្ងាត់បានទេ",
  "Add user": "បន្ថែមអ្នកប្រើប្រាស់",
  "Reset password": "កំណត់ពាក្យសម្ងាត់ឡើងវិញ",
  "Temporary password": "ពាក្យសម្ងាត់បណ្តោះអាសន្ន",
  "Local": "គណនីក្នុងប្រព័ន្ធ",
  "User": "អ្នកប្រើប្រាស់",
  "Sign-in": "ការចូល",
  "Last sign-in": "ការចូលចុងក្រោយ",
  "Full name": "ឈ្មោះពេញ",
  "Email (optional)": "អ៊ីមែល (ស្រេចចិត្ត)",
  "Done": "រួចរាល់",
  "User created": "បានបង្កើតអ្នកប្រើប្រាស់",
  "Password reset": "បានកំណត់ពាក្យសម្ងាត់ឡើងវិញ",
  "must change password": "ត្រូវប្តូរពាក្យសម្ងាត់",
  "active": "សកម្ម",
  "disabled": "បានបិទ",
  "Disable": "បិទ",
  "Enable": "បើក",
  "Roles updated": "បានធ្វើបច្ចុប្បន្នភាពតួនាទី",
  "Status updated": "បានធ្វើបច្ចុប្បន្នភាពស្ថានភាព",
  "Clearance changed": "បានប្តូរកម្រិតសិទ្ធិ",
  "Initial password (optional)": "ពាក្យសម្ងាត់ដំបូង (ស្រេចចិត្ត)",
  "At most your own clearance.": "មិនលើសកម្រិតសិទ្ធិរបស់អ្នកទេ។",
  "Single sign-on is not enabled. Sign in with your username and password.": "ការចូលតែមួយ (SSO) មិនទាន់បើកទេ។ សូមចូលដោយប្រើឈ្មោះអ្នកប្រើ និងពាក្យសម្ងាត់។",
  "Your password was changed. Sign in again.": "ពាក្យសម្ងាត់របស់អ្នកត្រូវបានប្តូរ។ សូមចូលម្តងទៀត។",
  "Sign out": "ចាកចេញ",
  "Signing in…": "កំពុងចូល…",
  "Private knowledge processing and retrieval for support teams.": "ការដំណើរការ និងការស្វែងរកចំណេះដឹងឯកជនសម្រាប់ក្រុមគាំទ្រ AskBase។",
  "Sign-in failed": "ការចូលបរាជ័យ",
  "Clearance": "កម្រិតសិទ្ធិ",
  // common actions
  "Search": "ស្វែងរក",
  "Save": "រក្សាទុក",
  "Cancel": "បោះបង់",
  "Close": "បិទ",
  "Delete": "លុប",
  "Edit": "កែសម្រួល",
  "Create": "បង្កើត",
  "Approve": "អនុម័ត",
  "Approve all": "អនុម័តទាំងអស់",
  "Exclude": "ដកចេញ",
  "Restore": "ស្ដារ",
  "Split": "បំបែក",
  "Split here": "បំបែកនៅទីនេះ",
  "Merge with next": "បញ្ចូលជាមួយបន្ទាប់",
  "Retry": "ព្យាយាមម្ដងទៀត",
  "Refresh": "ផ្ទុកឡើងវិញ",
  "Confirm": "បញ្ជាក់",
  "Copy": "ចម្លង",
  "Copied": "បានចម្លង",
  "Export": "នាំចេញ",
  "Open document": "បើកឯកសារ",
  "Open in Chunking Studio": "បើកក្នុងស្ទូឌីយោបំបែកអត្ថបទ",
  "Preview chunks": "មើលផ្នែកជាមុន",
  "Compare configurations": "ប្រៀបធៀបការកំណត់",
  "Add to comparison": "បន្ថែមទៅការប្រៀបធៀប",
  "Regenerate draft chunks": "បង្កើតផ្នែកព្រាងឡើងវិញ",
  "Save configuration": "រក្សាទុកការកំណត់",
  "Generate embeddings": "បង្កើតវ៉ិចទ័របង្កប់",
  "Publish searchable version": "បោះពុម្ពកំណែដែលអាចស្វែងរកបាន",
  "Create draft from this set": "បង្កើតសេចក្ដីព្រាងពីសំណុំនេះ",
  "Back to saved chunks": "ត្រឡប់ទៅផ្នែកដែលបានរក្សាទុក",
  "Run evaluation": "ដំណើរការការវាយតម្លៃ",
  "Save test query": "រក្សាទុកសំណួរសាកល្បង",
  "Compare methods": "ប្រៀបធៀបវិធីសាស្ត្រ",
  "Context package preview": "មើលកញ្ចប់បរិបទជាមុន",
  "Re-extract": "ទាញយកអត្ថបទម្ដងទៀត",
  "Upload new version": "ផ្ទុកកំណែថ្មីឡើង",
  "Sync now": "ធ្វើសមកាលកម្មឥឡូវ",
  "Full sync": "សមកាលកម្មពេញលេញ",
  "Incremental sync": "សមកាលកម្មបន្ថែម",
  // states
  "Loading…": "កំពុងផ្ទុក…",
  "No data yet": "មិនទាន់មានទិន្នន័យ",
  "Something went wrong": "មានបញ្ហាកើតឡើង",
  "Request ID": "លេខសម្គាល់សំណើ",
  "Saved": "បានរក្សាទុក",
  // statuses
  "uploaded": "បានផ្ទុកឡើង",
  "scanning": "កំពុងស្កេន",
  "extracting": "កំពុងទាញយកអត្ថបទ",
  "extracted": "បានទាញយកអត្ថបទ",
  "chunking": "កំពុងបំបែក",
  "review_required": "ត្រូវការពិនិត្យ",
  "approved": "បានអនុម័ត",
  "embedding": "កំពុងបង្កប់",
  "indexed": "បានធ្វើលិបិក្រម",
  "failed": "បរាជ័យ",
  "quarantined": "បានដាក់ដាច់ដោយឡែក",
  "archived": "បានទុកក្នុងបណ្ណសារ",
  "pending": "រង់ចាំ",
  "edited": "បានកែសម្រួល",
  "excluded": "បានដកចេញ",
  "queued": "ក្នុងជួរ",
  "running": "កំពុងដំណើរការ",
  "succeeded": "ជោគជ័យ",
  "cancelled": "បានបោះបង់",
  "draft": "សេចក្ដីព្រាង",
  "published": "បានបោះពុម្ព",
  "superseded": "ត្រូវបានជំនួស",
  "discarded": "បានបោះបង់ចោល",
  "not_embedded": "មិនទាន់បង្កប់",
  "embedded": "បានបង្កប់",
  "stale": "ហួសសម័យ",
  "searchable": "អាចស្វែងរកបាន",
  "ok": "ល្អ",
  "error": "កំហុស",
  // dashboard
  "Knowledge dashboard": "ផ្ទាំងចំណេះដឹង",
  "Knowledge processing pipeline": "បំពង់ដំណើរការចំណេះដឹង",
  "Document extraction": "ការទាញយកអត្ថបទ",
  "Chunking": "ការបំបែក",
  "Review": "ការពិនិត្យ",
  "Embedding coverage": "ការគ្របដណ្ដប់វ៉ិចទ័រ",
  "Recent documents": "ឯកសារថ្មីៗ",
  "Recent searches": "ការស្វែងរកថ្មីៗ",
  "Service health": "សុខភាពសេវា",
  "Total chunks": "ផ្នែកសរុប",
  "Approved chunks": "ផ្នែកបានអនុម័ត",
  "Embedded chunks": "ផ្នែកបានបង្កប់",
  "Pending review": "រង់ចាំការពិនិត្យ",
  "Failed jobs": "ការងារបរាជ័យ",
  "Extracted documents": "ឯកសារបានទាញយកអត្ថបទ",
  "Vector storage": "ទំហំផ្ទុកវ៉ិចទ័រ",
  // classification
  "Classification": "ចំណាត់ថ្នាក់",
  "public": "សាធារណៈ",
  "internal": "ផ្ទៃក្នុង",
  "confidential": "សម្ងាត់",
  "restricted": "ហាមឃាត់",
  // settings
  "Language": "ភាសា",
  "Theme": "រចនាប័ទ្ម",
  "Light": "ភ្លឺ",
  "Dark": "ងងឹត",
  "Follow system": "តាមប្រព័ន្ធ",
  // search
  "Query": "សំណួរ",
  "Method": "វិធីសាស្ត្រ",
  "Vector": "វ៉ិចទ័រ",
  "Keyword": "ពាក្យគន្លឹះ",
  "Hybrid": "ចម្រុះ",
  "Results": "លទ្ធផល",
  "Relevant": "ពាក់ព័ន្ធ",
  "Irrelevant": "មិនពាក់ព័ន្ធ",
  "Phase 1: preview only — not sent to any language model": "ដំណាក់កាលទី១៖ សម្រាប់មើលជាមុនតែប៉ុណ្ណោះ — មិនបានផ្ញើទៅម៉ូដែលភាសាណាមួយទេ",
  "Scores rank results; they are not probabilities of correctness.": "ពិន្ទុប្រើសម្រាប់តម្រៀបលទ្ធផល មិនមែនជាប្រូបាប៊ីលីតេនៃភាពត្រឹមត្រូវទេ។",
  "No results": "គ្មានលទ្ធផល",
  "Latency": "ពេលវេលាឆ្លើយតប",
  // studio
  "Original document": "ឯកសារដើម",
  "Generated chunks": "ផ្នែកដែលបានបង្កើត",
  "Chunk configuration": "ការកំណត់ការបំបែក",
  "Strategy": "យុទ្ធសាស្ត្រ",
  "Chunk size (tokens)": "ទំហំផ្នែក (តូខឹន)",
  "Chunk overlap (tokens)": "ការត្រួតគ្នា (តូខឹន)",
  "Minimum chunk size (tokens)": "ទំហំផ្នែកអប្បបរមា (តូខឹន)",
  "Tokens": "តូខឹន",
  "Page": "ទំព័រ",
  "Sections": "ផ្នែកមាតិកា",
  "Pages": "ទំព័រ",
  "Search within document": "ស្វែងរកក្នុងឯកសារ",
  "Preview (not saved)": "មើលជាមុន (មិនបានរក្សាទុក)",
  "Revision history": "ប្រវត្តិកែប្រែ",
  "Metadata": "ទិន្នន័យមេតា",
  "Chunk set": "សំណុំផ្នែក",
  "Select a document": "ជ្រើសរើសឯកសារ",
  // misc
  "Name": "ឈ្មោះ",
  "Description": "ការពិពណ៌នា",
  "Title": "ចំណងជើង",
  "Status": "ស្ថានភាព",
  "Actions": "សកម្មភាព",
  "Datasets": "សំណុំទិន្នន័យ",
  "Queries": "សំណួរ",
  "Created": "បានបង្កើត",
  "Updated": "បានធ្វើបច្ចុប្បន្នភាព",
  "Versions": "កំណែ",
  "Jobs": "ការងារ",
  "Access control": "ការគ្រប់គ្រងការចូលប្រើ",
  "Extracted text": "អត្ថបទដែលបានទាញយក",
  "Overview": "ទិដ្ឋភាពទូទៅ",
  "Processing": "ដំណើរការ",
};

interface I18nValue {
  lang: Lang;
  setLang: (l: Lang) => void;
  t: (key: string, vars?: Record<string, string | number>) => string;
}

const I18nContext = createContext<I18nValue | null>(null);

export function translate(lang: Lang, key: string, vars?: Record<string, string | number>): string {
  let s = lang === "km" ? KM[key] ?? key : key;
  if (vars) for (const [k, v] of Object.entries(vars)) s = s.replaceAll(`{${k}}`, String(v));
  return s;
}

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>("en");
  useEffect(() => {
    try {
      const saved = window.localStorage.getItem("rag-lang");
      if (saved === "km" || saved === "en") setLangState(saved);
    } catch {
      /* storage unavailable */
    }
  }, []);
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);
  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    try {
      window.localStorage.setItem("rag-lang", l);
    } catch {
      /* ignore */
    }
  }, []);
  const t = useCallback((key: string, vars?: Record<string, string | number>) => translate(lang, key, vars), [lang]);
  const value = useMemo(() => ({ lang, setLang, t }), [lang, setLang, t]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nValue {
  const ctx = useContext(I18nContext);
  if (!ctx) throw new Error("useI18n outside I18nProvider");
  return ctx;
}

export function useT() {
  return useI18n().t;
}
