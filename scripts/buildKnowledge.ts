import fs from "node:fs";
import path from "node:path";
import { loadAllKnowledgeChunks } from "../server/rag/chunking";

const ROOT = process.cwd();
const OUT_FILE = path.join(ROOT, "public", "knowledge-chunks.json");

function main() {
  const chunks = loadAllKnowledgeChunks(path.join(ROOT, "data"));
  const sources = Array.from(new Set(chunks.map((c) => c.source))).sort();
  const crops = Array.from(new Set(chunks.map((c) => c.crop).filter(Boolean))).sort();

  fs.mkdirSync(path.dirname(OUT_FILE), { recursive: true });
  fs.writeFileSync(
    OUT_FILE,
    JSON.stringify(
      {
        version: "2026.1",
        generated_at: new Date().toISOString(),
        chunk_count: chunks.length,
        crop_count: crops.length,
        sources,
        chunks,
      },
      null,
      2
    ),
    "utf-8"
  );

  console.log(
    `[EBDA Knowledge Build] Compiled ${chunks.length} chunks across ${crops.length} crops from ${sources.length} sources -> public/knowledge-chunks.json`
  );
  sources.forEach((src) => {
    const count = chunks.filter((c) => c.source === src).length;
    console.log(`  - ${src}: ${count} chunks`);
  });
}

main();
