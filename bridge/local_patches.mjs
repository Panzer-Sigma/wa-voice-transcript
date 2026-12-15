// Keeps the WhatsApp bridge's vendored-dependency fixes in place: `node local_patches.mjs <bridge dir>`.
// Run by the plugin at every gateway start and by the bridge's `postinstall` (which this script
// re-adds when a Hermes update rewrites package.json). Idempotent. Exits 1 when an anchor is gone,
// so an upstream change is re-verified instead of silently shipping without the fix.
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const SELF = fileURLToPath(import.meta.url);
const PATCHES = [
  {
    // .pipe() does not forward source errors. A media body cut short mid-download
    // (UND_ERR_RES_CONTENT_LENGTH_MISMATCH -> "TypeError: terminated") was an unhandled
    // 'error' event that killed the bridge. Regression test: baileys_download_error.test.mjs.
    file: 'node_modules/@whiskeysockets/baileys/lib/Utils/messages-media.js',
    applied: "fetched.on('error', err => output.destroy(err));",
    anchor: '    return fetched.pipe(output, { end: true });\n',
    insert: "    fetched.on('error', err => output.destroy(err));\n",
  },
];

export function ensurePatches(bridgeDir) {
  const problems = [];
  const pkgPath = join(bridgeDir, 'package.json');
  const pkg = JSON.parse(readFileSync(pkgPath, 'utf8'));
  const hook = `node "${SELF.replace(/\\/g, '/')}" .`;
  // Rewriting package.json changes its hash, which makes the adapter reinstall and restart the
  // bridge, so only write on a real change (Windows paths arrive in either letter case).
  const same = (a, b) => (process.platform === 'win32' ? a?.toLowerCase() === b.toLowerCase() : a === b);
  if (!same(pkg.scripts?.postinstall, hook)) {
    pkg.scripts = { ...pkg.scripts, postinstall: hook };
    writeFileSync(pkgPath, JSON.stringify(pkg, null, 2) + '\n');
    console.log('local_patches: set postinstall in package.json');
  }
  for (const p of PATCHES) {
    const path = join(bridgeDir, p.file);
    if (!existsSync(path)) continue; // not installed yet: postinstall patches it after npm install
    const src = readFileSync(path, 'utf8').replace(/\r\n/g, '\n');
    if (src.includes(p.applied)) continue;
    if (src.split(p.anchor).length !== 2) {
      problems.push(`anchor not found exactly once in ${p.file}; re-verify the fix`);
      continue;
    }
    writeFileSync(path, src.replace(p.anchor, p.insert + p.anchor));
    console.log(`local_patches: patched ${p.file}`);
  }
  return problems;
}

if (process.argv[1] && resolve(process.argv[1]) === SELF) {
  const problems = ensurePatches(resolve(process.argv[2] || '.'));
  for (const m of problems) console.error(`local_patches: ${m}`);
  process.exit(problems.length ? 1 : 0);
}
