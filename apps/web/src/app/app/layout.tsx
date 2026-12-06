"use client";

import clsx from "clsx";
import { Boxes, LogOut, Moon, Sun } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { NAV } from "@/components/nav";
import { Loading } from "@/components/ui";
import { session } from "@/lib/api";
import { useAuthMode, useCurrentMembership } from "@/lib/hooks";

const BRAND = process.env.NEXT_PUBLIC_BRAND_NAME ?? "Agentic Cloud Factory";

export default function AppLayout({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const qc = useQueryClient();
  const authMode = useAuthMode();
  const { data: me, membership, isLoading, isFetching, error } = useCurrentMembership();
  useEffect(() => {
    if (!session.token()) router.replace("/login/");
  }, [router]);
  useEffect(() => {
    if (!me || isFetching) return; // never redirect on stale data
    if (me.memberships.length === 0) router.replace("/onboarding/");
    else if (!membership) router.replace("/select/");
  }, [me, membership, isFetching, router]);

  useEffect(() => {
    if (error) {
      session.setToken(null);
      router.replace("/login/");
    }
  }, [error, router]);
  if (isLoading || !me || !membership) return <Loading label="Loading your workspace" />;

  const toggleTheme = () => {
    const next = !document.documentElement.classList.contains("dark");
    document.documentElement.classList.toggle("dark", next);
    localStorage.setItem("acf.theme", next ? "dark" : "light");
  };
  const signOut = () => {
    session.setToken(null);
    session.setOrg(null);
    qc.clear();
    router.replace("/login/");
  };
  const switchOrg = (id: string) => {
    session.setOrg(id);
    qc.clear();
    router.replace("/app/dashboard/");
  };

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 flex-col border-r border-slate-200 bg-white md:flex dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-2 px-4 py-4">
          <Boxes className="size-5 text-brand-600" aria-hidden />
          <span className="text-sm font-semibold">{BRAND}</span>
        </div>
        <div className="px-3 pb-3">
          <label className="sr-only" htmlFor="org-switch">
            Organization
          </label>
          <select
            id="org-switch"
            value={membership.organization.id}
            onChange={(e) => switchOrg(e.target.value)}
            className="w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900"
          >
            {me.memberships.map((m) => (
              <option key={m.organization.id} value={m.organization.id}>
                {m.organization.name}
              </option>
            ))}
          </select>
        </div>
        <nav aria-label="Main" className="flex-1 space-y-5 overflow-y-auto px-3 pb-4">
          {NAV.map((g) => (
            <div key={g.label}>
              <p className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">{g.label}</p>
              <ul className="space-y-0.5">
                {g.items.map((it) =>
                  it.href ? (
                    <li key={it.label}>
                      <Link
                        href={it.href}
                        aria-current={pathname?.startsWith(it.href) ? "page" : undefined}
                        className={clsx(
                          "block rounded-md px-2 py-1.5 text-sm",
                          pathname?.startsWith(it.href)
                            ? "bg-brand-50 font-medium text-brand-700 dark:bg-brand-700/20 dark:text-brand-100"
                            : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800",
                        )}
                      >
                        {it.label}
                      </Link>
                    </li>
                  ) : (
                    <li key={it.label} className="flex items-center justify-between px-2 py-1.5 text-sm text-slate-400" title="Not available yet">
                      <span>{it.label}</span>
                      <span className="text-[10px]">Phase {it.phase}</span>
                    </li>
                  ),
                )}
              </ul>
            </div>
          ))}
        </nav>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        {authMode === "demo" && (
          <div role="status" className="bg-amber-100 px-6 py-1 text-center text-xs font-medium text-amber-900 dark:bg-amber-900 dark:text-amber-100">
            Demo environment: data is shared and may be reset.
          </div>
        )}
        <header className="flex items-center justify-end gap-2 border-b border-slate-200 bg-white px-6 py-2.5 dark:border-slate-800 dark:bg-slate-900">
          <span className="mr-auto text-sm text-slate-500 md:hidden">{membership.organization.name}</span>
          <span className="hidden text-sm text-slate-500 sm:inline">
            {me.display_name} · {membership.role_name}
          </span>
          <button onClick={toggleTheme} className="rounded-md p-2 hover:bg-slate-100 dark:hover:bg-slate-800" aria-label="Toggle colour theme">
            <Sun className="hidden size-4 dark:block" aria-hidden />
            <Moon className="size-4 dark:hidden" aria-hidden />
          </button>
          <button onClick={signOut} className="rounded-md p-2 hover:bg-slate-100 dark:hover:bg-slate-800" aria-label="Sign out">
            <LogOut className="size-4" />
          </button>
        </header>
        <main className="mx-auto w-full max-w-6xl flex-1 px-6 py-8">{children}</main>
      </div>
    </div>
  );
}
