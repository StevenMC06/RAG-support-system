import { prisma } from "@/lib/prisma";
import { downloadFromS3 } from "@/lib/s3";
import { PDFParse } from "pdf-parse";
import { chunkText } from "@/lib/chunkTest";
import { createEmbeddings } from "@/lib/embeddings";

function logError(stage: string, error: unknown) {
    console.error(`${stage}: ${error instanceof Error ? error.message : String(error)}`);
}

export async function POST(request: Request) {
    let body: unknown;

    try {
        body = await request.json();
    } catch {
        return Response.json(
            { success: false, message: "Invalid request body" },
            { status: 400 }
        );
    }

    if (!body || typeof body !== "object") {
        return Response.json(
            { success: false, message: "Invalid request body" },
            { status: 400 }
        );
    }

    const documentId = "documentId" in body ? body.documentId : undefined;

    if(typeof documentId !== "number" || !Number.isInteger(documentId)) {
        return Response.json(
            {
                success: false,
                message: "Invalid document ID",
            },

            {
                status: 400,
            }
        );
    }

    const document = await prisma.document.findUnique({
        where: {
            id: documentId,
        },

    }).catch((error) => { logError("Document lookup failed", error); return undefined; });

    if (document === undefined) {
        return Response.json(
            { success: false, message: "Unable to extract the document" },
            { status: 500 }
        );
    }
    
    if(!document) {
        return Response.json(
            {
                success: false,
                message: "Document not found",

            },
            {
                status: 404,
            }
        );
    }

    const pdfBuffer = await downloadFromS3(document.storagePath).catch((error) => { logError("S3 download failed", error); return null; });

    if (pdfBuffer === null) {
        return Response.json(
            { success: false, message: "Unable to download the document" },
            { status: 502 }
        );
    }

    let text = "";

    try {
        const parser = new PDFParse({
            data: pdfBuffer,
        });

        try {
            const result = await parser.getText();
            text = typeof result.text === "string" ? result.text : "";
        } finally {
            await parser.destroy();
        }
    } catch {
        return Response.json(
            { success: false, message: "Unable to read text from the PDF" },
            { status: 422 }
        );
    }

    let chunks;

    try {
        chunks = chunkText(text, {
            targetTokens: 500,
            maxTokens: 600,
            overlapTokens: 75,
        });
    } catch {
        return Response.json(
            { success: false, message: "Unable to extract the document" },
            { status: 500 }
        );
    }

    if (chunks.length === 0) {
        return Response.json(
            { success: false, message: "The PDF did not contain any text" },
            { status: 422 }
        );
    }
    
    const saved = await prisma.$transaction(async (tx) => {
        const lock = await tx.$queryRaw<{ acquired: boolean }[]>`
            SELECT pg_try_advisory_xact_lock(72841, ${document.id}) AS acquired
        `;
        if (!lock[0]?.acquired) return { kind: "busy" as const };

        const embeddings: number[][] = [];
        try {
            for (let i = 0; i < chunks.length; i += 64) {
                const batch = chunks.slice(i, i + 64);
                const vectors = await createEmbeddings(batch.map((chunk) => chunk.content));
                if (vectors.length !== batch.length) throw new Error("Embedding count mismatch");
                embeddings.push(...vectors);
            }
        } catch (error) {
            logError("Embedding creation failed", error);
            return { kind: "embeddings_failed" as const };
        }

        // delete the existing chunks if old
        await tx.documentChunk.deleteMany({
            where: {
                documentId: document.id,
            },
        });

        // create the chunks in the database
        await tx.documentChunk.createMany({
            data: chunks.map((chunk) => ({
                documentId: document.id,
                chunkIndex: chunk.chunkIndex,
                content: chunk.content,
                tokenCount: chunk.tokenCount,
            })),
        });

        // persist each embedding
        let written = 0;

        for (let i = 0; i < chunks.length; i++) {
            const embedding = `[${embeddings[i].join(",")}]`;

            const updated = await tx.$executeRaw`
                UPDATE "DocumentChunk"
                SET "embedding" = ${embedding}::vector
                WHERE "documentId" = ${document.id}
                AND "chunkIndex" = ${chunks[i].chunkIndex}
            `;

            written += updated;
        }

        if (written !== chunks.length) {
            throw new Error("Failed to save all embeddings");
        }

        await tx.document.update({
            where: { id: document.id },
            data: { status: "processed" },
        });

        return { kind: "success" as const, count: written, embeddings };
    }, {
        timeout: 300000,
    }).then(
        (result) => result,
        (error) => { logError("Chunk save failed", error); return { kind: "save_failed" as const }; }
    );

    if (saved.kind === "busy") {
        return Response.json({ success: false, message: "Document extraction already in progress" }, { status: 409 });
    }

    if (saved.kind === "embeddings_failed") {
        return Response.json({ success: false, message: "Unable to create embeddings" }, { status: 502 });
    }

    if (saved.kind === "save_failed") {
        return Response.json(
            { success: false, message: "Unable to extract the document" },
            { status: 500 }
        );
    }

    const updatedEmbeddings = saved.count;
    const embeddings = saved.embeddings;

    return Response.json({
        success: true,
        documentId: document.id,
        chunkCount: chunks.length,
        embeddingCount: embeddings.length,
        embeddingDimensions: embeddings[0]?.length ?? 0,
        updatedEmbeddings,
    });
}