"use client";

import { useQuery } from "@tanstack/react-query";
import { api, session, type Me } from "./api";

export function useMe() {
  return useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/v1/me", { org: false }), enabled: !!session.token() });
}

export function useCurrentMembership() {
  const me = useMe();
  const orgId = session.org();
  const membership = me.data?.memberships.find((m) => m.organization.id === orgId) ?? null;
  return { ...me, membership };
}

export function newIdempotencyKey() {
  return crypto.randomUUID();
}

/** Sign-in flow the API is configured for ("dev" | "workos" | "demo"). */
export function useAuthMode(): string | undefined {
  const { data } = useQuery({
    queryKey: ["auth-config"],
    queryFn: () => api<{ mode: string }>("/api/v1/auth/config", { org: false }),
    staleTime: Infinity,
    retry: 1,
  });
  return data?.mode;
}
