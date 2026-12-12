import { beforeEach, describe, expect, it, vi } from "vitest";

const { documentCreate, documentFindMany, uploadedToS3 } = vi.hoisted(() => ({
  documentCreate: vi.fn(),
  documentFindMany: vi.fn(),
  uploadedToS3: vi.fn(),
}));

vi.mock("@/lib/s3", () => ({ uploadedToS3 }));
vi.mock("@/lib/prisma", () => ({
  prisma: { document: { create: documentCreate, findMany: documentFindMany } },
}));

import { GET, POST } from "./route";

function uploadRequest(file?: File) {
  const formData = new FormData();
  if (file) formData.set("document", file);

  return new Request("http://localhost/api/upload", {
    method: "POST",
    body: formData,
  });
}

describe("POST /api/upload", () => {
  beforeEach(() => vi.resetAllMocks());

  it("returns 400 when the body is not form data", async () => {
    const response = await POST(
      new Request("http://localhost/api/upload", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: "{}",
      })
    );

    expect(response.status).toBe(400);
    await expect(response.json()).resolves.toEqual({
      success: false,
      error: "Invalid request body",
    });
    expect(uploadedToS3).not.toHaveBeenCalled();
    expect(documentCreate).not.toHaveBeenCalled();
  });

  it("returns 400 when the multipart body is malformed", async () => {
    const response = await POST(
      new Request("http://localhost/api/upload", {
        method: "POST",
        headers: { "content-type": "multipart/form-data; boundary=----bad" },
        body: "this is not multipart",
      })
    );

    expect(response.status).toBe(400);
    await expect(response.json()).resolves.toEqual({
      success: false,
      error: "Invalid request body",
    });
    expect(uploadedToS3).not.toHaveBeenCalled();
    expect(documentCreate).not.toHaveBeenCalled();
  });

  it("rejects a missing file without persisting anything", async () => {
    const response = await POST(uploadRequest());

    expect(response.status).toBe(400);
    await expect(response.json()).resolves.toEqual({
      success: false,
      error: "No valid file uploaded",
    });
    expect(uploadedToS3).not.toHaveBeenCalled();
    expect(documentCreate).not.toHaveBeenCalled();
  });

  it("rejects non-PDF files", async () => {
    const response = await POST(
      uploadRequest(new File(["hello"], "note.txt", { type: "text/plain" }))
    );

    expect(response.status).toBe(400);
    await expect(response.json()).resolves.toEqual({
      success: false,
      error: "Only PDF files are allowed",
    });
  });

  it("uploads a valid PDF and persists its metadata", async () => {
    const file = new File(["pdf content"], "guide.pdf", { type: "application/pdf" });
    uploadedToS3.mockResolvedValue("documents/guide.pdf");
    const document = { id: 9, filename: "guide.pdf" };
    documentCreate.mockResolvedValue(document);

    const response = await POST(uploadRequest(file));

    expect(uploadedToS3).toHaveBeenCalledWith(expect.objectContaining({ name: "guide.pdf" }));
    expect(documentCreate).toHaveBeenCalledWith({
      data: {
        filename: "guide.pdf",
        storagePath: "documents/guide.pdf",
        fileType: "application/pdf",
        fileSize: file.size,
        status: "uploaded",
      },
    });
    await expect(response.json()).resolves.toEqual({ success: true, document });
  });

  it("returns a safe error when storage fails", async () => {
    uploadedToS3.mockRejectedValue(new Error("S3 unavailable"));

    const response = await POST(
      uploadRequest(new File(["pdf"], "guide.pdf", { type: "application/pdf" }))
    );

    expect(response.status).toBe(500);
    await expect(response.json()).resolves.toEqual({
      success: false,
      error: "Unable to store the uploaded file",
    });
  });
});

describe("GET /api/upload", () => {
  beforeEach(() => vi.resetAllMocks());

  it("returns documents newest first", async () => {
    const documents = [{ id: 2, filename: "b.pdf" }, { id: 1, filename: "a.pdf" }];
    documentFindMany.mockResolvedValue(documents);

    const response = await GET();

    expect(documentFindMany).toHaveBeenCalledWith({ orderBy: { uploadedAt: "desc" } });
    expect(response.status).toBe(200);
    await expect(response.json()).resolves.toEqual({ success: true, documents });
  });

  it("returns a safe error when the list fails", async () => {
    documentFindMany.mockRejectedValue(new Error("database unavailable"));

    const response = await GET();

    expect(response.status).toBe(500);
    await expect(response.json()).resolves.toEqual({
      success: false,
      error: "Unable to list documents",
    });
  });
});
