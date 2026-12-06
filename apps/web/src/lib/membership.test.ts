import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, session } from "./api";
import { LAST_OWNER_MESSAGE, leaveErrorMessage, leaveOrganization } from "./membership";

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("leave organization", () => {
  it("calls DELETE /members/me and clears the current org", async () => {
    session.setOrg("org-1");
    const f = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(null, { status: 204 }));
    await leaveOrganization();
    const [url, init] = f.mock.calls[0];
    expect(String(url)).toMatch(/\/api\/v1\/members\/me$/);
    expect(init!.method).toBe("DELETE");
    expect((init!.headers as Record<string, string>)["X-Organization-Id"]).toBe("org-1");
    expect(session.org()).toBeNull();
  });

  it("keeps the current org when the last owner is refused", async () => {
    session.setOrg("org-1");
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ code: "conflict", title: "Conflict", detail: "An organization must keep at least one owner" }), {
        status: 409,
      }),
    );
    const err = await leaveOrganization().catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(leaveErrorMessage(err)).toBe(LAST_OWNER_MESSAGE);
    expect(session.org()).toBe("org-1");
  });

  it("passes other errors through", () => {
    expect(leaveErrorMessage(new ApiError(403, "forbidden", "Forbidden", "nope"))).toBe("nope");
    expect(leaveErrorMessage("x")).toBe("Could not leave the organization.");
  });
});
