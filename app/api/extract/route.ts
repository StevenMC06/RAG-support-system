import { prisma } from "@/lib/prisma";
import { downloadFromS3 } from "@/lib/s3";
import { PDFParse } from "pdf-parse";
import { chunkText } from "@/lib/chunkTest";
import { createEmbeddings } from "@/lib/embeddings";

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

    if(typeof documentId !== "number") {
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

    }).catch(() => undefined);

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

    const pdfBuffer = await downloadFromS3(document.storagePath).catch(() => null);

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

        const result = await parser.getText();

        await parser.destroy();

        text = typeof result.text === "string" ? result.text : "";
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
    
    const embeddings = await createEmbeddings(
        chunks.map((chunk) => chunk.content)
    ).catch(() => null);
    
    if (!embeddings || embeddings.length !== chunks.length) {
        return Response.json(
            { success: false, message: "Unable to create embeddings" },
            { status: 502 }
        );
    }

    const saved = await prisma.$transaction(async (tx) => {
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

        return written;
    }, {
        timeout: 120000,
    }).then(
        (count) => ({ ok: true as const, count }),
        () => ({ ok: false as const })
    );

    if (!saved.ok) {
        return Response.json(
            { success: false, message: "Unable to extract the document" },
            { status: 500 }
        );
    }

    const updatedEmbeddings = saved.count;

    return Response.json({
        success: true,
        documentId: document.id,
        chunkCount: chunks.length,
        embeddingCount: embeddings.length,
        embeddingDimensions: embeddings[0]?.length ?? 0,
        updatedEmbeddings,
    });
}