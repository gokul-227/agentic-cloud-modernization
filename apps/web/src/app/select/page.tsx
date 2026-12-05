"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Button, ErrorNotice, Loading } from "@/components/ui";
import { session } from "@/lib/api";
import { useMe } from "@/lib/hooks";

export default function SelectOrganization() {
  const router = useRouter();
  const { data: me, isLoading, isFetching, error } = useMe();

  useEffect(() => {
    if (!session.token()) router.replace("/login/");
    else if (me && !isFetching && me.memberships.length === 0) router.replace("/onboarding/");
  }, [me, isFetching, router]);

  if (isLoading || !me) return error ? <ErrorNotice error={error} /> : <Loading />;
  const choose = (id: string) => {
    session.setOrg(id);
    router.replace("/app/dashboard/");
  };

  return (
    <div className="mx-auto max-w-lg px-4 py-20">
      <h1 className="text-xl font-semibold">Choose an organization</h1>
      <p className="mt-1 text-sm text-slate-500">Signed in as {me.email}</p>
      <ul className="mt-6 divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white dark:divide-slate-800 dark:border-slate-800 dark:bg-slate-900">
        {me.memberships.map((m) => (
          <li key={m.organization.id}>
            <button onClick={() => choose(m.organization.id)} className="flex w-full items-center justify-between px-4 py-3 text-left hover:bg-slate-50 dark:hover:bg-slate-800">
              <span className="font-medium">{m.organization.name}</span>
              <span className="text-xs text-slate-500">{m.role_name}</span>
            </button>
          </li>
        ))}
      </ul>
      <Button variant="secondary" className="mt-4" onClick={() => router.push("/onboarding/")}>
        Create another organization
      </Button>
    </div>
  );
}
