"use client";

import clsx from "clsx";
import {
  Binary,
  BookOpen,
  ChartColumn,
  Code,
  Files,
  GraduationCap,
  KeyRound,
  Languages,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquareText,
  Moon,
  PackageCheck,
  Plug,
  ScrollText,
  Scissors,
  Search,
  Server,
  Settings,
  Shield,
  Sun,
  Upload,
  Users,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";
import { apiPost } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { useTheme } from "@/lib/theme";
import { BRAND, BrandFooter, BrandMark } from "./brand";
import { Badge } from "./ui";

interface NavItem {
  href: string;
  label: string;
  icon: ReactNode;
  perm?: string;
  anyOf?: string[];
  /** Served by the API, not by this Next.js app: open as a plain link in a new tab. */
  external?: boolean;
}

const NAV: NavItem[] = [
  { href: "/dashboard", label: "Dashboard", icon: <LayoutDashboard className="size-4" /> },
  { href: "/knowledge-bases", label: "Knowledge Bases", icon: <BookOpen className="size-4" />, perm: "knowledge.read" },
  { href: "/documents", label: "Documents", icon: <Files className="size-4" />, perm: "document.read" },
  { href: "/documents/upload", label: "Upload", icon: <Upload className="size-4" />, perm: "document.upload" },
  { href: "/chunking-studio", label: "Chunking Studio", icon: <Scissors className="size-4" />, perm: "chunk.preview" },
  { href: "/embedding-jobs", label: "Embeddings", icon: <Binary className="size-4" />, perm: "knowledge.read" },
  { href: "/search-lab", label: "Search Lab", icon: <Search className="size-4" />, perm: "search.execute" },
  { href: "/ask", label: "Ask RAG", icon: <MessageSquareText className="size-4" />, perm: "search.execute" },
  { href: "/learning-lab", label: "Learning Lab", icon: <GraduationCap className="size-4" />, perm: "search.execute" },
  { href: "/evaluation", label: "Evaluation", icon: <ChartColumn className="size-4" />, perm: "search.execute" },
  { href: "/connectors", label: "Connectors", icon: <Plug className="size-4" />, perm: "knowledge.read" },
  { href: "/api/docs", label: "API Docs", icon: <Code className="size-4" />, external: true },
  { href: "/settings", label: "Settings", icon: <Settings className="size-4" /> },
];

const ADMIN: NavItem[] = [
  { href: "/admin/users", label: "Users", icon: <Users className="size-4" />, anyOf: ["system.configure", "audit.read"] },
  { href: "/admin/roles", label: "Roles", icon: <KeyRound className="size-4" />, perm: "knowledge.read" },
  { href: "/admin/security", label: "Security", icon: <Shield className="size-4" />, anyOf: ["system.configure", "audit.read"] },
  { href: "/admin/sbom", label: "SBOM", icon: <PackageCheck className="size-4" />, anyOf: ["system.configure", "audit.read"] },
  { href: "/admin/audit", label: "Audit log", icon: <ScrollText className="size-4" />, perm: "audit.read" },
  { href: "/admin/system", label: "System", icon: <Server className="size-4" />, perm: "system.configure" },
];

export function AppShell({ children }: { children: ReactNode }) {
  const { me, can } = useAuth();
  const { t, lang, setLang } = useI18n();
  const { dark, setPref } = useTheme();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const visible = (i: NavItem) => (!i.perm || can(i.perm)) && (!i.anyOf || i.anyOf.some(can));
  const admin = ADMIN.filter(visible);

  const link = (i: NavItem) => {
    if (i.external) {
      return (
        <li key={i.href}>
          <a
            href={i.href}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-center gap-2.5 rounded-md px-3 py-2 text-sm text-fg hover:bg-surface focus-visible:outline-2 focus-visible:outline-primary"
          >
            <span aria-hidden>{i.icon}</span>
            {t(i.label)}
          </a>
        </li>
      );
    }
    const active = pathname === i.href || (i.href !== "/documents" && pathname.startsWith(i.href + "/")) || (i.href === "/documents" && /^\/documents\/(?!upload)/.test(pathname));
    return (
      <li key={i.href}>
        <Link
          href={i.href}
          onClick={() => setOpen(false)}
          aria-current={active ? "page" : undefined}
          className={clsx(
            "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-primary",
            active ? "bg-primary/10 font-medium text-primary" : "text-fg hover:bg-surface",
          )}
        >
          <span aria-hidden>{i.icon}</span>
          {t(i.label)}
        </Link>
      </li>
    );
  };

  const logout = async () => {
    try {
      const r = await apiPost<{ logout_url: string }>("/auth/logout");
      window.location.href = r.logout_url;
    } catch {
      window.location.href = "/login";
    }
  };

  return (
    <div className="min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-surface focus:px-3 focus:py-2">
        Skip to content
      </a>
      <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-white/10 bg-brand px-4 text-white">
        <button type="button" className="rounded-md p-1.5 hover:bg-white/10 lg:hidden" onClick={() => setOpen((o) => !o)} aria-label="Toggle navigation" aria-expanded={open}>
          {open ? <X className="size-5" /> : <Menu className="size-5" />}
        </button>
        <Link href="/" className="flex items-center gap-2" data-testid="brand-home">
          <BrandMark framed={false} className="size-7" />
          <span className="font-semibold tracking-tight">{BRAND.name}</span>
        </Link>
        <span className="hidden border-l border-white/20 pl-3 text-sm text-brand-light sm:inline" data-testid="brand-edition">
          {t(BRAND.edition)}
        </span>
        <div className="ml-auto flex items-center gap-2 text-sm">
          <span className="hidden text-white/75 md:inline" data-testid="current-user">
            {me.user.display_name ?? me.user.email} · {me.organization.name}
          </span>
          <Badge tone={me.clearance === "restricted" || me.clearance === "confidential" ? "warning" : "neutral"} title={t("Clearance")}>
            {t(me.clearance)}
          </Badge>
          <button type="button" className="flex items-center gap-1 rounded-md px-2 py-1.5 hover:bg-white/10" onClick={() => setLang(lang === "en" ? "km" : "en")} aria-label="Switch language" data-testid="lang-toggle">
            <Languages className="size-4" aria-hidden />
            <span>{lang === "en" ? "ខ្មែរ" : "EN"}</span>
          </button>
          <button type="button" className="rounded-md p-1.5 hover:bg-white/10" onClick={() => setPref(dark ? "light" : "dark")} aria-label="Toggle dark mode" data-testid="theme-toggle">
            {dark ? <Sun className="size-4" /> : <Moon className="size-4" />}
          </button>
          {me.account_type === "local" && (
            <Link href="/change-password" className="rounded-md p-1.5 hover:bg-white/10" aria-label={t("Change password")} title={t("Change password")} data-testid="change-password-link">
              <KeyRound className="size-4" aria-hidden />
            </Link>
          )}
          <button type="button" className="flex items-center gap-1 rounded-md px-2 py-1.5 hover:bg-white/10" onClick={logout} data-testid="logout">
            <LogOut className="size-4" aria-hidden />
            <span className="hidden sm:inline">{t("Sign out")}</span>
          </button>
        </div>
      </header>
      <div className="flex">
        <nav
          aria-label="Main"
          className={clsx(
            "fixed inset-y-14 left-0 z-20 w-60 shrink-0 overflow-y-auto border-r border-border bg-subtle p-3 transition-transform lg:sticky lg:top-14 lg:h-[calc(100vh-3.5rem)] lg:translate-x-0",
            open ? "translate-x-0" : "-translate-x-full",
          )}
        >
          <ul className="space-y-0.5">{NAV.filter(visible).map(link)}</ul>
          {admin.length > 0 && (
            <>
              <p className="mb-1 mt-5 px-3 text-xs font-medium uppercase tracking-wide text-muted">{t("Administration")}</p>
              <ul className="space-y-0.5">{admin.map(link)}</ul>
            </>
          )}
        </nav>
        {open && <div className="fixed inset-0 top-14 z-10 bg-black/30 lg:hidden" onClick={() => setOpen(false)} aria-hidden />}
        <main id="main" className="flex min-h-[calc(100vh-3.5rem)] min-w-0 flex-1 flex-col p-4 md:p-6">
          <div className="flex-1">{children}</div>
          <BrandFooter className="mt-10 border-t border-border pt-4 text-center text-xs text-muted" />
        </main>
      </div>
    </div>
  );
}
