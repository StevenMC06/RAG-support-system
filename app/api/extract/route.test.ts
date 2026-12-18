import { beforeEach, describe, expect, it, vi } from "vitest";

const { findUnique, downloadFromS3, getText, destroy, transaction, chunkText, createEmbeddings } = vi.hoisted(() => ({
  findUnique: vi.fn(), downloadFromS3: vi.fn(), getText: vi.fn(), destroy: vi.fn(),
  transaction: vi.fn(), chunkText: vi.fn(), createEmbeddings: vi.fn(),
}));

vi.mock("@/lib/prisma", () => ({ prisma: { document: { findUnique }, $transaction: transaction } }));
vi.mock("@/lib/s3", () => ({ downloadFromS3 }));
vi.mock("pdf-parse", () => ({ PDFParse: class { getText = getText; destroy = destroy; } }));
vi.mock("@/lib/embeddings", () => ({ createEmbeddings }));
vi.mock("@/lib/chunkTest", () => ({ chunkText }));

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
  it("marks the document processed inside the transaction after vectors are saved", async () => {
    findUnique.mockResolvedValue({ id: 1, storagePath: "file.pdf" });
    downloadFromS3.mockResolvedValue(Buffer.from("pdf"));
    getText.mockResolvedValue({ text: "text" });
    chunkText.mockReturnValue([{ chunkIndex: 0, content: "text", tokenCount: 1 }]);
    createEmbeddings.mockResolvedValue([[0.1]]);
    const update = vi.fn().mockResolvedValue({});
    const execute = vi.fn().mockResolvedValue(1);
    transaction.mockImplementation(async callback => callback({
      documentChunk: { deleteMany: vi.fn(), createMany: vi.fn() },
      document: { update }, $executeRaw: execute, $queryRaw: vi.fn().mockResolvedValue([{ acquired: true }]),
    }));
    const response = await POST(request(1));
    expect(response.status).toBe(200);
    expect(update).toHaveBeenCalledWith({ where: { id: 1 }, data: { status: "processed" } });
    expect(execute.mock.invocationCallOrder[0]).toBeLessThan(update.mock.invocationCallOrder[0]);
  });

  it("does not mark a document processed if saving vectors fails", async () => {
    findUnique.mockResolvedValue({ id: 1, storagePath: "file.pdf" });
    downloadFromS3.mockResolvedValue(Buffer.from("pdf"));
    getText.mockResolvedValue({ text: "text" });
    chunkText.mockReturnValue([{ chunkIndex: 0, content: "text", tokenCount: 1 }]);
    createEmbeddings.mockResolvedValue([[0.1]]);
    const update = vi.fn();
    transaction.mockImplementation(async callback => callback({
      documentChunk: { deleteMany: vi.fn(), createMany: vi.fn() },
      document: { update }, $executeRaw: vi.fn().mockResolvedValue(0), $queryRaw: vi.fn().mockResolvedValue([{ acquired: true }]),
    }));
    const response = await POST(request(1));
    expect(response.status).toBe(500);
    expect(update).not.toHaveBeenCalled();
  });

  it("embeds ordered chunks in bounded batches and saves corresponding vectors", async () => {
    findUnique.mockResolvedValue({ id: 1, storagePath: "file.pdf" });
    downloadFromS3.mockResolvedValue(Buffer.from("pdf"));
    getText.mockResolvedValue({ text: "text" });
    const chunks = Array.from({ length: 130 }, (_, i) => ({ chunkIndex: i, content: `chunk ${i}`, tokenCount: 1 }));
    chunkText.mockReturnValue(chunks);
    createEmbeddings.mockImplementation(async (texts: string[]) => texts.map(text => [Number(text.split(" ")[1])]));
    const execute = vi.fn().mockResolvedValue(1);
    transaction.mockImplementation(async callback => callback({
      documentChunk: { deleteMany: vi.fn(), createMany: vi.fn() },
      document: { update: vi.fn() }, $executeRaw: execute, $queryRaw: vi.fn().mockResolvedValue([{ acquired: true }]),
    }));
    const response = await POST(request(1));
    expect(response.status).toBe(200);
    expect(createEmbeddings.mock.calls.map(call => call[0].length)).toEqual([64, 64, 2]);
    expect(createEmbeddings.mock.calls.flatMap(call => call[0])).toEqual(chunks.map(chunk => chunk.content));
    expect(execute.mock.calls.map(call => call[1])).toEqual(chunks.map((_, i) => `[${i}]`));
  });

  it("rejects a concurrent extraction before creating embeddings", async () => {
    findUnique.mockResolvedValue({ id: 1, storagePath: "file.pdf" });
    downloadFromS3.mockResolvedValue(Buffer.from("pdf"));
    getText.mockResolvedValue({ text: "text" });
    chunkText.mockReturnValue([{ chunkIndex: 0, content: "text", tokenCount: 1 }]);
    transaction.mockImplementation(async callback => callback({ $queryRaw: vi.fn().mockResolvedValue([{ acquired: false }]) }));
    const response = await POST(request(1));
    expect(response.status).toBe(409);
    expect(createEmbeddings).not.toHaveBeenCalled();
  });

});
