"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, KeyRound, UserPlus } from "lucide-react";
import { useState } from "react";
import { useToast } from "@/components/toast";
import { Badge, Button, Checkbox, ConfirmDialog, ErrorState, Field, InlineError, Input, LoadingBlock, Modal, PageHeader, Select, StatusPill, Table } from "@/components/ui";
import { apiGet, apiPatch, apiPost, apiPut } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { Classification, MemberRow, RolesResponse } from "@/lib/types";

const CLEARANCE_MANAGERS = ["security_engineer", "platform_admin"];

interface NewUser {
  username: string;
  display_name: string;
  email: string;
  roles: string[];
  clearance: Classification;
  password: string;
}

const EMPTY: NewUser = { username: "", display_name: "", email: "", roles: ["read_only_user"], clearance: "internal", password: "" };

export default function UsersPage() {
  const t = useT();
  const toast = useToast();
  const qc = useQueryClient();
  const { me, can, hasRole, allowedClassifications } = useAuth();
  const users = useQuery({ queryKey: ["admin-users"], queryFn: () => apiGet<MemberRow[]>("/admin/users") });
  const roles = useQuery({ queryKey: ["roles"], queryFn: () => apiGet<RolesResponse>("/admin/roles") });
  const [editRoles, setEditRoles] = useState<MemberRow | null>(null);
  const [selRoles, setSelRoles] = useState<string[]>([]);
  const [editClr, setEditClr] = useState<MemberRow | null>(null);
  const [clr, setClr] = useState<Classification>("internal");
  const [reason, setReason] = useState("");
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState<NewUser>(EMPTY);
  const [resetUser, setResetUser] = useState<MemberRow | null>(null);
  const [secret, setSecret] = useState<{ user: string; password: string } | null>(null);
  const done = (msg: string) => { qc.invalidateQueries({ queryKey: ["admin-users"] }); toast("success", msg); };
  const saveRoles = useMutation({ mutationFn: () => apiPatch<MemberRow>(`/admin/users/${editRoles?.user_id}`, { roles: selRoles }), onSuccess: () => { setEditRoles(null); done(t("Roles updated")); } });
  const toggleActive = useMutation({ mutationFn: (u: MemberRow) => apiPatch<MemberRow>(`/admin/users/${u.user_id}`, { is_active: !u.is_active }), onSuccess: () => done(t("Status updated")) });
  const saveClr = useMutation({ mutationFn: () => apiPut<MemberRow>(`/admin/users/${editClr?.user_id}/clearance`, { clearance: clr, reason }), onSuccess: () => { setEditClr(null); done(t("Clearance changed")); } });
  const createUser = useMutation({
    mutationFn: () => apiPost<MemberRow>("/admin/users", {
      username: form.username.trim(), display_name: form.display_name.trim(), email: form.email.trim() || null,
      roles: form.roles, clearance: form.clearance, password: form.password || null, must_change_password: true,
    }),
    onSuccess: (u) => {
      setCreating(false);
      setForm(EMPTY);
      done(t("User created"));
      if (u.temporary_password) setSecret({ user: u.username ?? "", password: u.temporary_password });
    },
  });
  const resetPassword = useMutation({
    mutationFn: (u: MemberRow) => apiPost<MemberRow>(`/admin/users/${u.user_id}/reset-password`, { password: null, must_change_password: true }),
    onSuccess: (u) => {
      setResetUser(null);
      done(t("Password reset"));
      if (u.temporary_password) setSecret({ user: u.username ?? "", password: u.temporary_password });
    },
  });
  const canClearance = CLEARANCE_MANAGERS.some(hasRole);
  const formValid = /^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$/.test(form.username.trim()) && form.display_name.trim().length > 0 && form.roles.length > 0
    && (form.password === "" || form.password.length >= 12);

  return (
    <div>
      <PageHeader
        title={t("Users")}
        description={t("Organization members, their roles and data clearance. Clearance is separate from roles: administrators do not automatically see confidential documents.")}
        actions={can("system.configure") && (
          <Button variant="primary" icon={<UserPlus className="size-4" aria-hidden />} onClick={() => { setForm(EMPTY); setCreating(true); }} data-testid="add-user">
            {t("Add user")}
          </Button>
        )}
      />
      <InlineError error={toggleActive.error} />
      {users.isPending ? <LoadingBlock rows={6} /> : users.error ? <ErrorState error={users.error} onRetry={() => users.refetch()} /> : (
        <div className="rounded-xl border border-border bg-surface">
          <Table>
            <thead><tr><th>{t("User")}</th><th>{t("Sign-in")}</th><th>{t("Roles")}</th><th>{t("Clearance")}</th><th>{t("Status")}</th><th>{t("Last sign-in")}</th><th>{t("Actions")}</th></tr></thead>
            <tbody>
              {users.data.map((u) => (
                <tr key={u.user_id} data-testid="user-row" data-username={u.username ?? ""}>
                  <td>
                    <div className="font-medium">{u.display_name}</div>
                    <div className="text-xs text-muted">{u.username ?? u.email}</div>
                  </td>
                  <td>
                    {u.account_type === "local" ? <Badge tone="primary">{t("Local")}</Badge> : <Badge>{t("SSO")}</Badge>}
                    {u.must_change_password && <div className="mt-1"><Badge tone="warning">{t("must change password")}</Badge></div>}
                  </td>
                  <td className="text-xs">{u.roles.join(", ")}</td>
                  <td><StatusPill status={u.clearance} label={t(u.clearance)} /></td>
                  <td><StatusPill status={u.is_active ? "ok" : "error"} label={u.is_active ? t("active") : t("disabled")} /></td>
                  <td className="text-xs text-muted">{fmtDate(u.last_login_at)}</td>
                  <td className="space-x-1 whitespace-nowrap">
                    {can("system.configure") && <Button size="sm" onClick={() => { setEditRoles(u); setSelRoles(u.roles); }}>{t("Roles")}</Button>}
                    {canClearance && u.user_id !== me.user.id && <Button size="sm" onClick={() => { setEditClr(u); setClr(u.clearance); setReason(""); }}>{t("Clearance")}</Button>}
                    {can("system.configure") && u.account_type === "local" && u.user_id !== me.user.id && (
                      <Button size="sm" icon={<KeyRound className="size-3.5" aria-hidden />} onClick={() => setResetUser(u)} data-testid="reset-password">{t("Reset password")}</Button>
                    )}
                    {can("system.configure") && u.user_id !== me.user.id && <Button size="sm" variant="ghost" onClick={() => toggleActive.mutate(u)}>{u.is_active ? t("Disable") : t("Enable")}</Button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        </div>
      )}

      {creating && (
        <Modal open title={t("Add user")} onClose={() => setCreating(false)} testId="add-user-dialog"
          footer={<><Button onClick={() => setCreating(false)}>{t("Cancel")}</Button><Button variant="primary" loading={createUser.isPending} disabled={!formValid} onClick={() => createUser.mutate()} data-testid="add-user-submit">{t("Create")}</Button></>}>
          <div className="space-y-3">
            <Field label={t("Username")} htmlFor="nu-username" hint={t("Letters, numbers, dot, dash or underscore (3–64).")}>
              <Input id="nu-username" data-testid="nu-username" autoComplete="off" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} />
            </Field>
            <Field label={t("Full name")} htmlFor="nu-name">
              <Input id="nu-name" data-testid="nu-name" value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} />
            </Field>
            <Field label={t("Email (optional)")} htmlFor="nu-email">
              <Input id="nu-email" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
            </Field>
            <Field label={t("Clearance")} htmlFor="nu-clearance" hint={t("At most your own clearance.")}>
              <Select id="nu-clearance" value={form.clearance} onChange={(e) => setForm({ ...form, clearance: e.target.value as Classification })}>
                {allowedClassifications.map((c) => <option key={c} value={c}>{t(c)}</option>)}
              </Select>
            </Field>
            <fieldset>
              <legend className="mb-1 text-sm font-medium">{t("Roles")}</legend>
              <div className="grid grid-cols-2 gap-1">
                {(roles.data?.roles ?? []).map((r) => (
                  <Checkbox key={r.key} label={r.name} checked={form.roles.includes(r.key)}
                    onChange={(v) => setForm({ ...form, roles: v ? [...form.roles, r.key] : form.roles.filter((x) => x !== r.key) })} />
                ))}
              </div>
            </fieldset>
            <Field label={t("Initial password (optional)")} htmlFor="nu-password" hint={t("Leave empty to generate a temporary password. The user must change it at first sign-in.")}>
              <Input id="nu-password" type="password" autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
            </Field>
            <InlineError error={createUser.error} />
          </div>
        </Modal>
      )}

      <ConfirmDialog
        open={resetUser !== null}
        title={t("Reset password")}
        message={t("Generate a new temporary password for {user}? Their current sessions end and they must choose a new password at next sign-in.", { user: resetUser?.username ?? "" })}
        confirmLabel={t("Reset password")}
        busy={resetPassword.isPending}
        error={resetPassword.error}
        onConfirm={() => resetUser && resetPassword.mutate(resetUser)}
        onCancel={() => setResetUser(null)}
      />

      {secret && (
        <Modal open title={t("Temporary password")} onClose={() => setSecret(null)} testId="temporary-password-dialog"
          footer={<Button variant="primary" onClick={() => setSecret(null)}>{t("Done")}</Button>}>
          <p className="mb-3 text-sm">{t("Give this temporary password to {user} through a secure channel. It is shown only once.", { user: secret.user })}</p>
          <div className="flex items-center gap-2">
            <code className="flex-1 select-all rounded-md border border-border bg-subtle px-3 py-2 font-mono text-sm" data-testid="temporary-password">{secret.password}</code>
            <Button size="sm" icon={<Copy className="size-3.5" aria-hidden />}
              onClick={() => navigator.clipboard?.writeText(secret.password).then(() => toast("success", t("Copied")), () => undefined)}>
              {t("Copy")}
            </Button>
          </div>
        </Modal>
      )}

      {editRoles && (
        <Modal open title={`${t("Roles")}: ${editRoles.username ?? editRoles.email ?? editRoles.display_name}`} onClose={() => setEditRoles(null)} footer={<><Button onClick={() => setEditRoles(null)}>{t("Cancel")}</Button><Button variant="primary" loading={saveRoles.isPending} onClick={() => saveRoles.mutate()}>{t("Save")}</Button></>}>
          {editRoles.account_type === "sso" && <p className="mb-3 text-xs text-muted">{t("Saving here stops role synchronization from the identity provider for this user.")}</p>}
          <div className="space-y-2">{(roles.data?.roles ?? []).map((r) => <Checkbox key={r.key} label={<span>{r.name} <span className="text-xs text-muted">({r.key})</span></span>} checked={selRoles.includes(r.key)} onChange={(v) => setSelRoles((l) => (v ? [...l, r.key] : l.filter((x) => x !== r.key)))} />)}</div>
          <div className="mt-3"><InlineError error={saveRoles.error} /></div>
        </Modal>
      )}
      {editClr && (
        <Modal open title={`${t("Clearance")}: ${editClr.username ?? editClr.email ?? editClr.display_name}`} onClose={() => setEditClr(null)} footer={<><Button onClick={() => setEditClr(null)}>{t("Cancel")}</Button><Button variant="primary" loading={saveClr.isPending} disabled={reason.trim().length < 5} onClick={() => saveClr.mutate()}>{t("Save")}</Button></>}>
          <div className="space-y-3">
            <p className="text-xs text-muted">{t("You cannot change your own clearance or grant more than your own ({level}). Every change is audited.", { level: t(me.clearance) })}</p>
            <Field label={t("Clearance")} htmlFor="clr"><Select id="clr" value={clr} onChange={(e) => setClr(e.target.value as Classification)}>{allowedClassifications.map((c) => <option key={c} value={c}>{t(c)}</option>)}</Select></Field>
            <Field label={t("Reason (required, audited)")} htmlFor="clr-reason"><Input id="clr-reason" value={reason} onChange={(e) => setReason(e.target.value)} minLength={5} maxLength={500} /></Field>
            <InlineError error={saveClr.error} />
          </div>
        </Modal>
      )}
    </div>
  );
}
