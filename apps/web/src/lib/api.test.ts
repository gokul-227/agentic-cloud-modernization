import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, session } from "./api";

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

const respond = (status: number, body: unknown) =>
  vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(status === 204 ? null : JSON.stringify(body), { status }));

describe("api client", () => {
  it("sends token, organization and idempotency headers", async () => {
    session.setToken("tok");
    session.setOrg("org-1");
    const f = respond(200, { ok: true });
    await api("/api/v1/workspaces", { body: { name: "x" }, idempotencyKey: "k1" });
    const [, init] = f.mock.calls[0];
    const h = init!.headers as Record<string, string>;
    expect(init!.method).toBe("POST");
    expect(h.Authorization).toBe("Bearer tok");
    expect(h["X-Organization-Id"]).toBe("org-1");
    expect(h["Idempotency-Key"]).toBe("k1");
  });

  it("omits the organization header when org=false", async () => {
    session.setOrg("org-1");
    const f = respond(200, {});
    await api("/api/v1/me", { org: false });
    expect((f.mock.calls[0][1]!.headers as Record<string, string>)["X-Organization-Id"]).toBeUndefined();
  });

  it("maps problem+json errors to ApiError", async () => {
    respond(403, { code: "forbidden", title: "Forbidden", detail: "Missing permission: workspace:create", permission: "workspace:create" });
    const err = (await api("/api/v1/workspaces", { body: {} }).catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(403);
    expect(err.code).toBe("forbidden");
    expect(err.body?.permission).toBe("workspace:create");
  });

  it("returns undefined for 204", async () => {
    respond(204, null);
    expect(await api("/api/v1/api-keys/1", { method: "DELETE" })).toBeUndefined();
  });
});
