/**
 * Guards the WhatsApp bridge against the media-download crash.
 *
 * The bug: a media download cut short by the server killed the whole bridge process (unhandled
 * 'error' event "TypeError: terminated", UND_ERR_RES_CONTENT_LENGTH_MISMATCH), because Baileys'
 * downloadEncryptedContent returns `fetched.pipe(output)` and .pipe() does not forward source
 * errors. Fixed by local_patches.mjs.
 *
 * WAVT_BRIDGE_DIR points at an installed bridge (default: this machine's Hermes bridge).
 */
import { strict as assert } from 'node:assert';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const BRIDGE = process.env.WAVT_BRIDGE_DIR
  || join(process.env.LOCALAPPDATA || '', 'hermes', 'hermes-agent', 'scripts', 'whatsapp-bridge');
const PATCHER = fileURLToPath(new URL('local_patches.mjs', import.meta.url));
const MEDIA = 'node_modules/@whiskeysockets/baileys/lib/Utils/messages-media.js';
const FIX_LINE = "    fetched.on('error', err => output.destroy(err));\n";

// Runs in a child process because the unfixed behavior is the process crashing.
const CHILD = `
import http from 'node:http';
import { downloadEncryptedContent, toBuffer } from '@whiskeysockets/baileys/lib/Utils/messages-media.js';
const srv = http.createServer((req, res) => {
  res.writeHead(200, { 'content-length': '1000' });
  res.write(Buffer.alloc(64));
  setTimeout(() => res.socket.destroy(), 20);
}).listen(0, '127.0.0.1', async () => {
  try {
    await toBuffer(await downloadEncryptedContent('http://127.0.0.1:' + srv.address().port + '/m',
      { cipherKey: Buffer.alloc(32), iv: Buffer.alloc(16) }));
    console.log('RESOLVED');
  } catch {
    console.log('REJECTED');
  }
  setTimeout(() => { console.log('ALIVE'); srv.close(); }, 100);
});
`;

test('a truncated media download rejects to the caller instead of crashing the process', () => {
  const r = spawnSync(process.execPath, ['--input-type=module', '-e', CHILD],
    { cwd: BRIDGE, encoding: 'utf8', timeout: 15000 });
  assert.equal(r.status, 0, `bridge process died:\n${r.stderr}`);
  assert.match(r.stdout, /REJECTED/);
  assert.match(r.stdout, /ALIVE/);
});

test('the patcher restores the fix and the postinstall hook after an update rewrites both', () => {
  // A Hermes update ships a stock package.json, and a reinstall ships stock Baileys.
  const dir = mkdtempSync(join(tmpdir(), 'wavt-bridge-'));
  writeFileSync(join(dir, 'package.json'), JSON.stringify({ name: 'b', scripts: { start: 'node bridge.js' } }));
  mkdirSync(dirname(join(dir, MEDIA)), { recursive: true });
  writeFileSync(join(dir, MEDIA), readFileSync(join(BRIDGE, MEDIA), 'utf8').replace(/\r\n/g, '\n').replace(FIX_LINE, ''));

  for (const run of [1, 2]) {
    const r = spawnSync(process.execPath, [PATCHER, dir], { encoding: 'utf8' });
    assert.equal(r.status, 0, `run ${run}: ${r.stderr}`);
    if (run === 2) assert.equal(r.stdout, '', 'second run must not rewrite anything (package.json hash drives reinstalls)');
  }
  const pkg = JSON.parse(readFileSync(join(dir, 'package.json'), 'utf8'));
  assert.match(pkg.scripts.postinstall, /local_patches\.mjs/);
  assert.equal(pkg.scripts.start, 'node bridge.js');
  assert.equal(readFileSync(join(dir, MEDIA), 'utf8').split(FIX_LINE).length, 2, 'patch applied exactly once');
});

// Same bug class in the bridge's own code: .pipe() leaves the source's errors unhandled.
test('bridge sources use stream.pipeline, never bare .pipe()', () => {
  const offenders = readdirSync(BRIDGE)
    .filter((f) => /\.(m?js)$/.test(f) && !f.endsWith('.test.mjs'))
    .filter((f) => /\.pipe\(/.test(readFileSync(join(BRIDGE, f), 'utf8')));
  assert.deepEqual(offenders, [], 'use stream.pipeline (or forward errors) instead of .pipe()');
});
