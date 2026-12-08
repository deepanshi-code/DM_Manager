// Download the embedding classifier's model files (CLASSIFIER=embedding) at a pinned Hugging Face
// revision and verify each file's SHA-256 against server/src/classifier/embedding_head.json.
//
//   npm run model:fetch            # into CLASSIFIER_MODEL_DIR (default server/.models/<model>, git-ignored)
//
// Files that are already present with the right hash are skipped. A file is only moved into place after
// its hash matches, so an interrupted or tampered download is never used. Exit code 1 on any failure.
import { createHash } from 'node:crypto';
import { createWriteStream } from 'node:fs';
import { mkdir, rename, rm } from 'node:fs/promises';
import path from 'node:path';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { config } from '../src/config.js';
import { HEAD, MODEL_FILES, sha256File } from '../src/classifier/embedding.js';

const dir = path.resolve(config.classifierModelDir);
const { id, revision } = HEAD.model;
const host = process.env.HF_ENDPOINT || 'https://huggingface.co';

async function download(file, expected) {
  const dest = path.join(dir, file);
  try {
    if ((await sha256File(dest)) === expected.sha256) {
      console.log(`[model:fetch] ok (already present)  ${file}`);
      return;
    }
  } catch {
    // not present yet
  }
  await mkdir(path.dirname(dest), { recursive: true });
  const url = `${host}/${id}/resolve/${revision}/${file}`;
  const res = await fetch(url, { redirect: 'follow' });
  if (!res.ok || !res.body) throw new Error(`${file}: HTTP ${res.status} from ${url}`);
  const tmp = `${dest}.part`;
  const hash = createHash('sha256');
  let bytes = 0;
  const body = Readable.fromWeb(res.body);
  body.on('data', (chunk) => {
    hash.update(chunk);
    bytes += chunk.length;
  });
  await pipeline(body, createWriteStream(tmp));
  const got = hash.digest('hex');
  if (got !== expected.sha256 || bytes !== expected.bytes) {
    await rm(tmp, { force: true });
    throw new Error(`${file}: SHA-256 ${got} (${bytes} bytes), expected ${expected.sha256} (${expected.bytes} bytes)`);
  }
  await rename(tmp, dest);
  console.log(`[model:fetch] downloaded and verified  ${file}  (${(bytes / 2 ** 20).toFixed(1)} MB)`);
}

try {
  console.log(`[model:fetch] ${id} @ ${revision} -> ${dir}`);
  for (const [file, expected] of Object.entries(MODEL_FILES)) await download(file, expected);
  console.log('[model:fetch] all files verified');
} catch (err) {
  console.error(`[model:fetch] FAILED: ${err.message}`);
  process.exit(1);
}
