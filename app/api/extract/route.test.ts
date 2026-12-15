import { beforeEach, describe, expect, it, vi } from "vitest";

const { findUnique, downloadFromS3, getText, destroy } = vi.hoisted(() => ({
  findUnique: vi.fn(), downloadFromS3: vi.fn(), getText: vi.fn(), destroy: vi.fn(),
}));

vi.mock("@/lib/prisma", () => ({ prisma: { document: { findUnique } } }));
vi.mock("@/lib/s3", () => ({ downloadFromS3 }));
vi.mock("pdf-parse", () => ({ PDFParse: class { getText = getText; destroy = destroy; } }));
vi.mock("@/lib/embeddings", () => ({ createEmbeddings: vi.fn() }));

import { POST } from "./route";

function request(documentId: number) {
  return new Request("http://localhost/api/extract", { method: "POST", body: JSON.stringify({ documentId }) });
}

describe("POST /api/extract", () => {
  beforeEach(() => vi.resetAllMocks());

  it("rejects fractional document IDs before querying the database", async () => {
    const response = await POST(request(1.5));
    expect(response.status).toBe(400);
    expect(await response.json()).toEqual({ success: false, message: "Invalid document ID" });
    expect(findUnique).not.toHaveBeenCalled();
  });

  it("destroys the parser when PDF text extraction fails", async () => {
    findUnique.mockResolvedValue({ id: 1, storagePath: "file.pdf" });
    downloadFromS3.mockResolvedValue(Buffer.from("invalid"));
    getText.mockRejectedValue(new Error("corrupt PDF"));
    const response = await POST(request(1));
    expect(response.status).toBe(422);
    expect(destroy).toHaveBeenCalledOnce();
  });
});
