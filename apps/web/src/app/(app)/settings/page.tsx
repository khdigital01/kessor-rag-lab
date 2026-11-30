"use client";

import { useQuery } from "@tanstack/react-query";
import { Card, ErrorState, KV, LoadingBlock, PageHeader, Select, Table, Badge } from "@/components/ui";
import { apiGet } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate } from "@/lib/format";
import { useI18n, type Lang } from "@/lib/i18n";
import { useTheme, type ThemePref } from "@/lib/theme";
import type { SavedConfig } from "@/lib/types";

export default function SettingsPage() {
  const { t, lang, setLang } = useI18n();
  const { pref, setPref } = useTheme();
  const { me } = useAuth();
  const configs = useQuery({ queryKey: ["chunk-configs"], queryFn: () => apiGet<SavedConfig[]>("/chunking/configurations") });
  return (
    <div className="space-y-5">
      <PageHeader title={t("Settings")} />
      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Preferences">
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1">
              <label htmlFor="set-lang" className="block text-sm font-medium">{t("Language")}</label>
              <Select id="set-lang" value={lang} onChange={(e) => setLang(e.target.value as Lang)}>
                <option value="en">English</option>
                <option value="km">ខ្មែរ (Khmer)</option>
              </Select>
            </div>
            <div className="space-y-1">
              <label htmlFor="set-theme" className="block text-sm font-medium">{t("Theme")}</label>
              <Select id="set-theme" value={pref} onChange={(e) => setPref(e.target.value as ThemePref)}>
                <option value="system">{t("Follow system")}</option>
                <option value="light">{t("Light")}</option>
                <option value="dark">{t("Dark")}</option>
              </Select>
            </div>
          </div>
          <p className="mt-3 text-xs text-muted">Preferences are stored in this browser only.</p>
        </Card>
        <Card title="Your account">
          <KV items={[
            ["Name", me.user.display_name],
            ["Email", me.user.email],
            ["Organization", me.organization.name],
            ["Roles", me.roles.join(", ")],
            [t("Clearance"), t(me.clearance)],
            ["Sign-in", me.auth_method === "session" ? "company SSO session" : me.auth_method],
          ]} />
        </Card>
      </div>
      <Card title="Saved chunking configurations">
        {configs.isPending ? <LoadingBlock /> : configs.error ? <ErrorState error={configs.error} /> : (
          <Table>
            <thead><tr><th>{t("Name")}</th><th>{t("Strategy")}</th><th>Size / overlap</th><th>Scope</th><th>{t("Created")}</th></tr></thead>
            <tbody>
              {configs.data.map((c) => (
                <tr key={c.id}>
                  <td>{c.name} {c.is_default && <Badge tone="success">default</Badge>}{c.description && <div className="text-xs text-muted">{c.description}</div>}</td>
                  <td>{c.strategy}</td>
                  <td className="tabular-nums">{String(c.params.chunk_size ?? "—")} / {String(c.params.chunk_overlap ?? "—")}</td>
                  <td className="text-xs">{c.kb_id ? "knowledge base" : "organization"}</td>
                  <td className="text-xs text-muted">{fmtDate(c.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </div>
  );
}
