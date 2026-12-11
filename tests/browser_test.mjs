import assert from 'node:assert/strict';
import { mkdtemp, chmod, rm, writeFile } from 'node:fs/promises';
import { spawn } from 'node:child_process';
import { tmpdir } from 'node:os';
import { createServer } from 'node:net';
import path from 'node:path';
import { chromium } from 'playwright';

const root = path.resolve(path.dirname(new URL(import.meta.url).pathname), '..');
const python = process.env.STRUCTURE_PREVIEW_TEST_PYTHON || path.join(root, '.venv', 'bin', 'python');

async function availablePort() {
  if (process.env.STRUCTURE_PREVIEW_TEST_PORT) {
    return Number(process.env.STRUCTURE_PREVIEW_TEST_PORT);
  }
  const probe = createServer();
  await new Promise((resolve, reject) => {
    probe.once('error', reject);
    probe.listen(0, '127.0.0.1', resolve);
  });
  const selected = probe.address().port;
  await new Promise(resolve => probe.close(resolve));
  return selected;
}

const port = await availablePort();
const fixtureDir = await mkdtemp(path.join(tmpdir(), 'structure-preview-browser-'));
const fixture = path.join(fixtureDir, '.hostile.cif');

const cif = `data_hostile
_entry.id hostile
_struct.title '<style>body{display:none}</style><form action="https://attacker.example">phish</form>'
_entity.id 1
_entity.type polymer
_entity.pdbx_description '<style>body{display:none}</style><form action="https://attacker.example">phish</form>'
_atom_site.group_PDB ATOM
_atom_site.id 1
_atom_site.type_symbol C
_atom_site.label_atom_id CA
_atom_site.label_alt_id .
_atom_site.label_comp_id ALA
_atom_site.label_asym_id A
_atom_site.label_entity_id 1
_atom_site.label_seq_id 1
_atom_site.pdbx_PDB_ins_code ?
_atom_site.Cartn_x 0
_atom_site.Cartn_y 0
_atom_site.Cartn_z 0
_atom_site.occupancy 1
_atom_site.B_iso_or_equiv 90
_atom_site.pdbx_PDB_model_num 1
`;

await writeFile(fixture, cif);
// The file remains directly readable by name, but its parent cannot be listed.
await chmod(fixtureDir, 0o300);

const server = spawn(
  python,
  ['-c', `from app import app; app.run(host="127.0.0.1", port=${port}, use_reloader=False)`],
  { cwd: root, stdio: ['ignore', 'pipe', 'pipe'] }
);
let serverLog = '';
server.stdout.on('data', chunk => { serverLog += chunk; });
server.stderr.on('data', chunk => { serverLog += chunk; });

async function waitForServer() {
  for (let attempt = 0; attempt < 60; attempt += 1) {
    try {
      const response = await fetch(`http://127.0.0.1:${port}/api/health`);
      if (response.ok) return;
    } catch (_) {
      // The development server is still starting.
    }
    await new Promise(resolve => setTimeout(resolve, 250));
  }
  throw new Error(`Flask server did not start:\n${serverLog}`);
}

let browser;
try {
  await waitForServer();
  browser = await chromium.launch({
    headless: true,
    args: [
      '--use-angle=swiftshader',
      '--enable-webgl',
      '--ignore-gpu-blocklist',
      '--enable-unsafe-swiftshader'
    ]
  });
  const page = await browser.newPage();
  const browserErrors = [];
  page.on('console', message => {
    if (message.type() === 'error') browserErrors.push(message.text());
  });
  page.on('pageerror', error => browserErrors.push(error.message));

  const url = new URL(`http://127.0.0.1:${port}/`);
  url.searchParams.set('file', fixture);
  const response = await page.goto(url.toString(), { waitUntil: 'networkidle', timeout: 60000 });
  assert.equal(response.status(), 200);
  await page.locator('#busy').waitFor({ state: 'hidden', timeout: 60000 });

  assert.equal(await page.locator('#title').innerText(), '.hostile.cif');
  assert.equal(await page.locator('#error').innerText(), '');
  assert.equal(await page.locator('#viewer').getAttribute('data-structure-labels'), 'disabled');
  const labelProviderCount = await page.locator('#viewer').evaluate(
    element => element.structurePreviewLabelProviderCount
  );
  assert.equal(labelProviderCount, 0);
  assert.equal(await page.locator('#viewer canvas').count(), 1);
  const canvasBox = await page.locator('#viewer canvas').boundingBox();
  assert.ok(canvasBox);
  // Hover the rendered atom. With Mol*'s default label provider enabled, the
  // hostile entity description reaches its dangerouslySetInnerHTML sink here.
  await page.mouse.move(
    canvasBox.x + canvasBox.width / 2,
    canvasBox.y + canvasBox.height / 2
  );
  await page.waitForTimeout(500);
  assert.equal(await page.locator('form').count(), 0);
  assert.equal(await page.locator('body style').count(), 0);
  assert.equal(await page.locator('body').isVisible(), true);
  const unexpectedErrors = browserErrors.filter(
    message => !message.includes('status of 403 (FORBIDDEN)')
  );
  assert.deepEqual(unexpectedErrors, []);

  const listResponse = await fetch(`http://127.0.0.1:${port}/api/list?path=${encodeURIComponent(fixtureDir)}`);
  assert.equal(listResponse.status, 403);

  // When the hidden direct file is not in a full 100-entry listing, the UI
  // inserts it without allowing the browser page to grow to 101 rows.
  await page.close();
  await chmod(fixtureDir, 0o700);
  await Promise.all(Array.from({ length: 100 }, (_, index) => writeFile(
    path.join(fixtureDir, `model-${String(index).padStart(3, '0')}.pdb`),
    'ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 90.00           C\n'
  )));
  const pagedPage = await browser.newPage();
  await pagedPage.goto(url.toString(), { waitUntil: 'domcontentloaded', timeout: 60000 });
  await pagedPage.locator('#busy').waitFor({ state: 'hidden', timeout: 60000 });
  assert.equal(await pagedPage.locator('#rows .file-row').count(), 100);
  assert.equal(await pagedPage.locator('#rows .file-row.selected').count(), 1);
  await pagedPage.close();
} finally {
  if (browser) await browser.close();
  if (server.exitCode === null && server.signalCode === null) {
    const exited = new Promise(resolve => server.once('exit', resolve));
    server.kill('SIGTERM');
    await Promise.race([
      exited,
      new Promise(resolve => setTimeout(resolve, 5000))
    ]);
  }
  await chmod(fixtureDir, 0o700).catch(() => {});
  await rm(fixtureDir, { recursive: true, force: true });
}

console.log('Browser direct-file and hostile-content test passed');
