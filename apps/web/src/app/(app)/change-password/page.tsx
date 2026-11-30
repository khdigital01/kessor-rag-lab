"use client";

import { useQueryClient } from "@tanstack/react-query";
import { KeyRound } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";
import { useToast } from "@/components/toast";
import { Button, Card, Field, Input, PageHeader } from "@/components/ui";
import { ApiError, apiPost } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useT } from "@/lib/i18n";

const MIN_LENGTH = 12;

function ChangePasswordInner() {
  const t = useT();
  const router = useRouter();
  const params = useSearchParams();
  const toast = useToast();
  const qc = useQueryClient();
  const { me } = useAuth();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const target = params.get("next");
  const safeTarget = target && target.startsWith("/") && !target.startsWith("//") && target !== "/change-password" ? target : "/dashboard";

  if (me.account_type !== "local") {
    return (
      <div>
        <PageHeader title={t("Change password")} />
        <Card>
          <p className="text-sm text-muted">{t("Your account uses single sign-on. Change your password with your identity provider.")}</p>
        </Card>
      </div>
    );
  }

  const localProblems: string[] = [];
  if (next && next.length < MIN_LENGTH) localProblems.push(t("Use at least {n} characters", { n: MIN_LENGTH }));
  if (confirm && next !== confirm) localProblems.push(t("The new passwords do not match"));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (localProblems.length || !current || !next || next !== confirm) return;
    setBusy(true);
    try {
      await apiPost("/auth/change-password", { current_password: current, new_password: next });
      await qc.invalidateQueries({ queryKey: ["me"] });
      toast("success", t("Password changed"));
      router.replace(safeTarget);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("The password could not be changed"));
      setBusy(false);
    }
  };

  return (
    <div className="max-w-lg">
      <PageHeader
        title={t("Change password")}
        description={me.must_change_password ? t("You signed in with a temporary password. Choose a new password to continue.") : undefined}
      />
      <Card>
        <form className="space-y-4" onSubmit={submit} data-testid="change-password-form" noValidate>
          <Field label={t("Current password")} htmlFor="pw-current">
            <Input id="pw-current" data-testid="pw-current" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} required />
          </Field>
          <Field label={t("New password")} htmlFor="pw-new" hint={t("At least {n} characters. A long passphrase is best.", { n: MIN_LENGTH })}>
            <Input id="pw-new" data-testid="pw-new" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} required minLength={MIN_LENGTH} />
          </Field>
          <Field label={t("Confirm new password")} htmlFor="pw-confirm">
            <Input id="pw-confirm" data-testid="pw-confirm" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} required />
          </Field>
          {(localProblems.length > 0 || error) && (
            <div role="alert" className="rounded-md border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger" data-testid="pw-error">
              {[...localProblems, ...(error ? [error] : [])].map((m) => <div key={m}>{m}</div>)}
            </div>
          )}
          <Button type="submit" variant="primary" loading={busy} icon={<KeyRound className="size-4" aria-hidden />}
            disabled={!current || !next || !confirm || localProblems.length > 0} data-testid="pw-submit">
            {t("Change password")}
          </Button>
        </form>
      </Card>
    </div>
  );
}

export default function ChangePasswordPage() {
  return (
    <Suspense>
      <ChangePasswordInner />
    </Suspense>
  );
}
