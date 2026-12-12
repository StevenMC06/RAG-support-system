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

  it("rejects a PDF larger than 10 MB", async () => {
    const file = new File(
      [new Uint8Array(10 * 1024 * 1024 + 1)],
      "big.pdf",
      { type: "application/pdf" }
    );

    const response = await POST(uploadRequest(file));

    expect(response.status).toBe(400);
    await expect(response.json()).resolves.toEqual({
      success: false,
      error: "Exceeds max size",
    });
    expect(uploadedToS3).not.toHaveBeenCalled();
    expect(documentCreate).not.toHaveBeenCalled();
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

  it("sanitizes the stored filename without changing the S3 upload", async () => {
    const originalName = "..\\..\\sec\u0000ret/guide.pdf";
    const file = new File(["pdf content"], originalName, { type: "application/pdf" });
    uploadedToS3.mockResolvedValue("uuid.pdf");
    documentCreate.mockResolvedValue({ id: 3, filename: "....secretguide.pdf" });

    const response = await POST(uploadRequest(file));

    expect(file.name).toBe(originalName);
    expect(uploadedToS3).toHaveBeenCalledWith(
      expect.objectContaining({ name: originalName, type: "application/pdf" })
    );
    expect(documentCreate).toHaveBeenCalledWith({
      data: {
        filename: "....secretguide.pdf",
        storagePath: "uuid.pdf",
        fileType: "application/pdf",
        fileSize: file.size,
        status: "uploaded",
      },
    });
    expect(response.status).toBe(200);
  });

  it("caps a long filename and replaces an empty one", async () => {
    const longName = `${"a".repeat(300)}.pdf`;
    const longFile = new File(["pdf"], longName, { type: "application/pdf" });
    uploadedToS3.mockResolvedValue("uuid.pdf");
    documentCreate.mockResolvedValue({ id: 1 });

    await POST(uploadRequest(longFile));

    expect(documentCreate).toHaveBeenCalledWith({
      data: expect.objectContaining({
        filename: Array.from(longName).slice(0, 255).join(""),
      }),
    });

    documentCreate.mockClear();
    const blankFile = new File(["pdf"], "/// \u0000\u007f ", { type: "application/pdf" });
    await POST(uploadRequest(blankFile));

    expect(documentCreate).toHaveBeenCalledWith({
      data: expect.objectContaining({ filename: "document.pdf" }),
    });
    expect(uploadedToS3).toHaveBeenLastCalledWith(
      expect.objectContaining({ name: blankFile.name, type: "application/pdf" })
    );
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

    expect(documentFindMany).toHaveBeenCalledWith({
      orderBy: { uploadedAt: "desc" },
      take: 100,
    });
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
