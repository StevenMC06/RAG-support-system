import { PDFParse } from "pdf-parse";

const chunks = [];
for await (const chunk of process.stdin) {
  chunks.push(chunk);
}

const parser = new PDFParse({ data: Buffer.concat(chunks) });
try {
  const result = await parser.getText();
  process.stdout.write(typeof result.text === "string" ? result.text : "");
} finally {
  await parser.destroy();
}
