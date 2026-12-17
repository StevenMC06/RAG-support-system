import { beforeEach, describe, expect, it, vi } from "vitest";

const { queryRaw } = vi.hoisted(() => ({
  queryRaw: vi.fn(),
}));

vi.mock("@/lib/prisma", () => ({
  prisma: { $queryRaw: queryRaw },
}));

import { GET } from "./route";

describe("GET /api/health", () => {
  beforeEach(() => vi.resetAllMocks());

  it("reports ok when the database has pgvector", async () => {
    queryRaw.mockResolvedValue([{ installed: true }]);

    const response = await GET();

    expect(response.status).toBe(200);
    await expect(response.json()).resolves.toEqual({ ok: true });
  });

  it("reports unavailable when pgvector is missing", async () => {
    queryRaw.mockResolvedValue([{ installed: false }]);
    const response = await GET();
    expect(response.status).toBe(503);
    await expect(response.json()).resolves.toEqual({ ok: false });
  });

  it("reports unavailable when the database check fails", async () => {
    queryRaw.mockRejectedValue(new Error("connection refused"));

    const response = await GET();
    const body = await response.json();

    expect(response.status).toBe(503);
    expect(body).toEqual({ ok: false });
    expect(JSON.stringify(body)).not.toContain("connection refused");
  });
});
