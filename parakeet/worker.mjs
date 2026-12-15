// Parakeet worker: loads the GGUF model once, then answers one JSON request per stdin line.
//   argv: <model.gguf> <ffmpeg.exe>
//   in:   {"id": 1, "path": "C:/clip.ogg", "language": "pt", "vocabulary": ["iMessage"]}
//   out:  {"id": 1, "ok": true, "text": "...", "language": "pt", "ms": 812}
//         {"id": 1, "ok": false, "error": "..."}
// First line printed is {"ready": true, "supports": {...}} (or {"ready": false, "error": ...}).
import { spawn } from "node:child_process";
import readline from "node:readline";
import { TranscribeModel } from "transcribe-cpp";

const [modelPath, ffmpeg] = process.argv.slice(2);
const out = (obj) => process.stdout.write(JSON.stringify(obj) + "\n");

// Any decodable audio -> 16 kHz mono float32 PCM (what transcribe-cpp takes).
function decode(path) {
  return new Promise((resolve, reject) => {
    const ff = spawn(ffmpeg, ["-nostdin", "-v", "error", "-i", path, "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"],
      { windowsHide: true });
    const chunks = [];
    let err = "";
    ff.stdout.on("data", (c) => chunks.push(c));
    ff.stderr.on("data", (c) => { err += c; });
    ff.on("error", reject);
    ff.on("close", (code) => {
      if (code !== 0) return reject(new Error(`ffmpeg exit ${code}: ${err.trim().slice(0, 300)}`));
      const buf = Buffer.concat(chunks);
      resolve(new Float32Array(buf.buffer, buf.byteOffset, Math.floor(buf.byteLength / 4)));
    });
  });
}

let model;
try {
  model = await TranscribeModel.load(modelPath);
} catch (e) {
  out({ ready: false, error: String(e?.message || e) });
  process.exit(1);
}
const supportsVocabulary = (() => { try { return model.supports("vocabulary"); } catch { return false; } })();
out({ ready: true, supports: { vocabulary: supportsVocabulary } });

// Requests are handled strictly one at a time: the model is single-compute anyway.
let chain = Promise.resolve();
readline.createInterface({ input: process.stdin }).on("line", (line) => {
  chain = chain.then(async () => {
    let req;
    try { req = JSON.parse(line); } catch { return; }
    const t0 = Date.now();
    try {
      const pcm = await decode(req.path);
      const opts = {};
      if (req.language) opts.language = req.language;
      if (supportsVocabulary && Array.isArray(req.vocabulary) && req.vocabulary.length) opts.vocabulary = req.vocabulary;
      const result = await model.transcribe(pcm, opts);
      out({ id: req.id, ok: true, text: String(result.text || "").trim(), language: result.language || "", ms: Date.now() - t0 });
    } catch (e) {
      out({ id: req.id, ok: false, error: String(e?.message || e) });
    }
  });
});
process.stdin.on("end", () => chain.then(() => { try { model.dispose(); } catch {} process.exit(0); }));
