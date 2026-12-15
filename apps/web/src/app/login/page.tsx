"use client";

import { useQuery } from "@tanstack/react-query";
import { Languages, LogIn, ShieldCheck } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";
import { BRAND, BrandFooter, BrandMark } from "@/components/brand";
import { Button, Field, Input } from "@/components/ui";
import { ApiError, apiGet, apiPost } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { AuthConfig } from "@/lib/types";

const ERRORS: Record<string, string> = {
  sign_in_cancelled: "Sign-in was cancelled.",
  invalid_state: "The sign-in request expired. Please try again.",
  token_exchange_failed: "The identity provider rejected the sign-in.",
  organization_not_provisioned: "Your organization is not set up in this system.",
  user_disabled: "This account is disabled.",
  membership_disabled: "Your access to this organization is disabled.",
  sso_disabled: "Single sign-on is not enabled. Sign in with your username and password.",
  session_revoked: "Your password was changed. Sign in again.",
};

function LoginInner() {
  const params = useSearchParams();
  const router = useRouter();
  const { t, lang, setLang } = useI18n();
  const [ssoBusy, setSsoBusy] = useState(false);
  const [busy, setBusy] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const config = useQuery({ queryKey: ["auth-config"], queryFn: () => apiGet<AuthConfig>("/auth/config"), staleTime: 300_000 });
  const next = params.get("next");
  const safeNext = next && next.startsWith("/") && !next.startsWith("//") ? next : "/dashboard";
  const error = params.get("error");
  const signedOut = params.get("signed_out");
  const localEnabled = config.data?.local_login ?? true;
  const ssoEnabled = config.data?.sso ?? false;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setFormError(null);
    setBusy(true);
    try {
      const r = await apiPost<{ ok: boolean; next: string; must_change_password: boolean }>("/auth/local-login", {
        username: username.trim(),
        password,
        next: safeNext,
      });
      router.replace(r.must_change_password ? `/change-password?next=${encodeURIComponent(r.next)}` : r.next);
    } catch (err) {
      const code = err instanceof ApiError ? err.code : "";
      setFormError(
        code === "too_many_attempts"
          ? t("Too many failed attempts. Wait 15 minutes and try again.")
          : code === "invalid_credentials"
            ? t("Invalid username or password.")
            : err instanceof ApiError
              ? err.message
              : t("Sign-in failed"),
      );
      setPassword("");
      setBusy(false);
    }
  };

  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-4 p-4">
      <div className="w-full max-w-md rounded-2xl border border-border bg-surface p-8 shadow-sm">
        <div className="mb-6 flex items-center gap-3">
          <BrandMark className="size-11 shrink-0" />
          <div>
            <h1 className="text-xl font-semibold tracking-tight">{BRAND.name}</h1>
            <p className="text-sm text-muted" data-testid="brand-edition">{t(BRAND.edition)}</p>
          </div>
        </div>
        <p className="mb-1 text-sm text-muted">{t("A hands-on lab for learning Retrieval-Augmented Generation on your own infrastructure.")}</p>
        <p className="mb-6 text-sm font-medium">{t(BRAND.tagline)}</p>
        {error && (
          <div role="alert" className="mb-4 rounded-md border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger" data-testid="login-error">
            {t("Sign-in failed")}: {t(ERRORS[error] ?? error)}
          </div>
        )}
        {signedOut && !error && (
          <div role="status" className="mb-4 rounded-md border border-border bg-subtle px-3 py-2 text-sm" data-testid="signed-out">
            {t("You are signed out.")}
          </div>
        )}

        {localEnabled && (
          <form onSubmit={submit} className="space-y-4" data-testid="local-login-form" noValidate>
            <Field label={t("Username")} htmlFor="login-username">
              <Input
                id="login-username"
                data-testid="login-username"
                autoComplete="username"
                autoCapitalize="none"
                spellCheck={false}
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
              />
            </Field>
            <Field label={t("Password")} htmlFor="login-password">
              <Input
                id="login-password"
                data-testid="login-password"
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </Field>
            {formError && (
              <div role="alert" aria-live="assertive" className="rounded-md border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger" data-testid="login-form-error">
                {formError}
              </div>
            )}
            <Button
              type="submit"
              variant="primary"
              className="w-full"
              loading={busy}
              disabled={!username.trim() || !password}
              icon={<LogIn className="size-4" aria-hidden />}
              data-testid="login-submit"
            >
              {busy ? t("Signing in…") : t("Sign in")}
            </Button>
          </form>
        )}

        {ssoEnabled && (
          <>
            {localEnabled && (
              <div className="my-5 flex items-center gap-3 text-xs text-muted" aria-hidden>
                <span className="h-px flex-1 bg-border" /> {t("or")} <span className="h-px flex-1 bg-border" />
              </div>
            )}
            <Button
              variant={localEnabled ? "secondary" : "primary"}
              className="w-full"
              loading={ssoBusy}
              icon={<ShieldCheck className="size-4" aria-hidden />}
              data-testid="sso-login"
              onClick={() => {
                setSsoBusy(true);
                window.location.href = `/api/v1/auth/login?next=${encodeURIComponent(safeNext)}`;
              }}
            >
              {t("Sign in with {name}", { name: config.data?.sso_label ?? "SSO" })}
            </Button>
          </>
        )}

        <div className="mt-6 flex items-center justify-between text-xs text-muted">
          <span>{t("No external AI services are used.")}</span>
          <button type="button" className="flex items-center gap-1 hover:text-fg" onClick={() => setLang(lang === "en" ? "km" : "en")}>
            <Languages className="size-3.5" aria-hidden /> {lang === "en" ? "ខ្មែរ" : "English"}
          </button>
        </div>
      </div>
      <BrandFooter className="text-center text-xs text-muted" />
    </main>
  );
}

export default function LoginPage() {
  return (
    <Suspense>
      <LoginInner />
    </Suspense>
  );
}
