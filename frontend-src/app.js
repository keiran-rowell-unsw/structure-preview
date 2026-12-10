import { Viewer } from 'molstar/lib/apps/viewer/app.js';
import { Asset } from 'molstar/lib/mol-util/assets.js';
import 'molstar/build/viewer/molstar.css';
import './app.css';

const $ = (id) => document.getElementById(id);
const elements = {
  browser: $('browser'), path: $('path'), rows: $('rows'), empty: $('empty'),
  back: $('back'), up: $('up'), refresh: $('refresh'), previous: $('previous'), next: $('next'),
  clear: $('clear'), title: $('title'), subtitle: $('subtitle'),
  metadata: $('metadata'), viewer: $('viewer'), busy: $('busy'), error: $('error')
};
const STORE_KEY = 'structure-preview-state-v1';
const LARGE_BYTES = 500 * 1024 * 1024;
const state = {
  cwd: '', parent: null, dirs: [], files: [], selected: '', history: [], historyIndex: -1,
  viewer: null, loading: false
};

function apiUrl(endpoint, params = {}) {
  const url = new URL(`../api/${endpoint}`, import.meta.url);
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') url.searchParams.set(key, value);
  });
  return url.href;
}

async function getJson(endpoint, params) {
  const response = await fetch(apiUrl(endpoint, params), { headers: { Accept: 'application/json' } });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || `${response.status} ${response.statusText}`);
  return body;
}

function readStored() {
  try { return JSON.parse(localStorage.getItem(STORE_KEY) || '{}'); } catch { return {}; }
}
function saveStored() {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify({ cwd: state.cwd, selected: state.selected }));
  } catch {
    // Previewing still works when browser storage is disabled.
  }
}
function showError(message = '') {
  elements.error.textContent = message;
  elements.error.hidden = !message;
}
function setBusy(busy, text = 'Loading structure…') {
  state.loading = busy;
  elements.busy.querySelector('span').textContent = text;
  elements.busy.hidden = !busy;
  for (const button of [elements.previous, elements.next, elements.clear]) button.disabled = busy;
}
function basename(path) { return path ? path.split('/').filter(Boolean).pop() || '/' : ''; }
function dirname(path) {
  if (!path || path === '/') return '/';
  const clean = path.replace(/\/+$/, '');
  const index = clean.lastIndexOf('/');
  return index <= 0 ? '/' : clean.slice(0, index);
}
function formatBytes(bytes) {
  if (bytes === null || bytes === undefined) return '—';
  const units = ['B', 'KiB', 'MiB', 'GiB']; let value = Number(bytes); let unit = 0;
  while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit++; }
  return `${value >= 10 || unit === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[unit]}`;
}
function formatDate(value) {
  if (!value) return '—';
  const date = new Date(value); return Number.isNaN(date.valueOf()) ? String(value) : date.toLocaleString();
}
function fileFormat(file) {
  return (file.format || file.name?.split('.').pop() || '').toLowerCase();
}
function normalizeListing(data) {
  const entries = Array.isArray(data.entries) ? data.entries : [];
  const dirs = data.dirs || entries.filter(e => e.type === 'directory' || e.is_dir);
  const files = data.files || entries.filter(e => e.type === 'file' || (!e.is_dir && e.type !== 'directory'));
  return { cwd: data.cwd || data.path || '', parent: data.parent ?? null, dirs, files };
}

async function browse(path, addHistory = true) {
  showError();
  elements.rows.setAttribute('aria-busy', 'true');
  try {
    const listing = normalizeListing(await getJson('list', { path }));
    state.cwd = listing.cwd; state.parent = listing.parent; state.dirs = listing.dirs; state.files = listing.files;
    if (addHistory && state.history[state.historyIndex] !== state.cwd) {
      state.history = state.history.slice(0, state.historyIndex + 1);
      state.history.push(state.cwd); state.historyIndex = state.history.length - 1;
    }
    renderBrowser(); saveStored();
  } catch (error) { showError(error.message); }
  finally { elements.rows.removeAttribute('aria-busy'); }
}

function renderBrowser() {
  elements.path.value = state.cwd;
  elements.back.disabled = state.historyIndex <= 0;
  elements.up.disabled = !state.parent;
  elements.rows.replaceChildren();
  const fragment = document.createDocumentFragment();
  for (const dir of state.dirs) fragment.appendChild(makeRow(dir, true));
  for (const file of state.files) fragment.appendChild(makeRow(file, false));
  elements.rows.appendChild(fragment);
  elements.empty.hidden = state.dirs.length + state.files.length > 0;
  updateNavigation();
}

function makeRow(item, isDir) {
  const button = document.createElement('button');
  button.className = `file-row${item.path === state.selected ? ' selected' : ''}`;
  button.type = 'button'; button.disabled = item.readable === false;
  button.dataset.path = item.path;
  const icon = document.createElement('span'); icon.className = `file-icon ${isDir ? 'folder' : 'structure'}`;
  const body = document.createElement('span'); body.className = 'file-body';
  const name = document.createElement('span'); name.className = 'file-name'; name.textContent = item.name || basename(item.path);
  const detail = document.createElement('span'); detail.className = 'file-detail';
  detail.textContent = isDir ? 'Folder' : `${String(fileFormat(item)).toUpperCase()} · ${formatBytes(item.size)}`;
  body.append(name, detail); button.append(icon, body);
  button.addEventListener('click', () => isDir ? browse(item.path) : selectFile(item));
  return button;
}

function updateNavigation() {
  const index = state.files.findIndex(file => file.path === state.selected);
  elements.previous.disabled = state.loading || index <= 0;
  elements.next.disabled = state.loading || index < 0 || index >= state.files.length - 1;
}
function navigateFile(delta) {
  const index = state.files.findIndex(file => file.path === state.selected);
  const target = state.files[index + delta]; if (target) selectFile(target);
}

async function initViewer() {
  state.viewer = await Viewer.create(elements.viewer, {
    extensions: ['ma-quality-assessment'],
    layoutIsExpanded: false,
    layoutShowControls: false, layoutShowSequence: false, layoutShowLog: false,
    layoutShowLeftPanel: false, layoutShowRemoteState: false,
    viewportShowExpand: false, viewportShowToggleFullscreen: false,
    viewportShowSelectionMode: false, viewportShowAnimation: false,
    viewportBackgroundColor: '#10161e', illumination: true
  });
}

async function loadStructure(path, metadata) {
  const format = fileFormat(metadata);
  const isBinary = format === 'bcif';
  const parseFormat = isBinary ? 'mmcif' : (format === 'cif' ? 'mmcif' : format);
  const plugin = state.viewer.plugin;
  await plugin.clear();
  const data = await plugin.builders.data.download({ url: Asset.Url(apiUrl('file', { path })), isBinary }, { state: { isGhost: true } });
  const trajectory = await plugin.builders.structure.parseTrajectory(data, parseFormat);
  const model = await plugin.builders.structure.createModel(trajectory);
  const structure = await plugin.builders.structure.createStructure(model);
  const theme = metadata.plddt_source ? { globalName: 'plddt-confidence', focus: { name: 'plddt-confidence' } } : undefined;
  await plugin.builders.structure.representation.applyPreset(structure, 'auto', theme ? { theme } : undefined);
  await plugin.managers.camera.reset();
}

async function selectFile(file, restoring = false, providedMetadata = null) {
  if (state.loading || file.readable === false) return;
  state.selected = file.path; renderBrowser(); saveStored(); showError();
  setBusy(true, 'Reading metadata…');
  try {
    const metadata = providedMetadata || await getJson('metadata', { path: file.path });
    renderMetadata(metadata);
    const large = metadata.large_file || Number(metadata.size) >= LARGE_BYTES;
    if (large && restoring) {
      showError(`${metadata.name || file.name} is ${formatBytes(metadata.size)} (500 MiB or larger). Select it again to confirm loading.`);
      return;
    }
    if (large && !window.confirm(`${metadata.name || file.name} is ${formatBytes(metadata.size)} (500 MiB or larger). Loading it may use substantial memory. Continue?`)) return;
    setBusy(true, 'Loading structure…');
    await loadStructure(file.path, metadata);
    elements.title.textContent = metadata.name || file.name;
    elements.subtitle.textContent = metadata.title || metadata.path;
  } catch (error) { showError(error.message); }
  finally { setBusy(false); updateNavigation(); }
}

async function openFilePath(path, restoring = false) {
  showError();
  setBusy(true, 'Finding structure…');
  try {
    const metadata = await getJson('metadata', { path });
    await browse(dirname(metadata.path), true);
    const file = state.files.find(item => item.path === metadata.path);
    if (!file) throw new Error(`The structure is not present in its parent folder: ${metadata.path}`);
    setBusy(false);
    await selectFile(file, restoring, metadata);
  } catch (error) {
    showError(error.message);
  } finally {
    setBusy(false);
  }
}

function looksLikeStructurePath(path) {
  return /\.(pdb|cif|mmcif|bcif)$/i.test(path);
}

function openLocation(path) {
  const value = String(path || '').trim();
  if (looksLikeStructurePath(value)) return openFilePath(value, false);
  return browse(value);
}

function renderMetadata(metadata) {
  const fields = [
    ['Format', String(metadata.format || '—').toUpperCase()], ['Size', formatBytes(metadata.size)],
    ['Modified', formatDate(metadata.mtime)], ['Models', metadata.models ?? '—'],
    ['Chains', Array.isArray(metadata.chains) ? (metadata.chains.join(', ') || '—') : (metadata.chains || '—')],
    ['Residues', metadata.residues ?? '—'], ['Method', metadata.method || '—'],
    ['Color', metadata.plddt_source ? `pLDDT · ${metadata.plddt_source}` : 'Mol* default'],
    ...(metadata.metadata_note ? [['Note', metadata.metadata_note]] : []),
    ...(metadata.large_file || Number(metadata.size) >= LARGE_BYTES ? [['Warning', metadata.warning || 'File is 500 MiB or larger']] : [])
  ];
  elements.metadata.replaceChildren(...fields.map(([label, value]) => {
    const row = document.createElement('div'); const dt = document.createElement('dt'); const dd = document.createElement('dd');
    dt.textContent = label; dd.textContent = value; row.append(dt, dd); return row;
  }));
}
async function clearStructures() {
  if (state.loading || !state.viewer) return;
  setBusy(true, 'Clearing canvas…');
  try { await state.viewer.plugin.clear(); }
  finally { setBusy(false); }
}

function wireEvents() {
  elements.path.addEventListener('keydown', event => { if (event.key === 'Enter') openLocation(elements.path.value); });
  elements.up.addEventListener('click', () => state.parent && browse(state.parent));
  elements.refresh.addEventListener('click', () => browse(state.cwd, false));
  elements.back.addEventListener('click', () => { if (state.historyIndex > 0) browse(state.history[--state.historyIndex], false); });
  elements.previous.addEventListener('click', () => navigateFile(-1)); elements.next.addEventListener('click', () => navigateFile(1));
  elements.clear.addEventListener('click', clearStructures);
  window.addEventListener('keydown', event => {
    if (event.target.matches('input, textarea, select') || event.metaKey || event.ctrlKey || event.altKey) return;
    if (event.key === 'ArrowLeft') navigateFile(-1); else if (event.key === 'ArrowRight') navigateFile(1);
  });
  window.addEventListener('resize', () => state.viewer?.handleResize());
}

async function start() {
  const stored = readStored();
  const launch = new URLSearchParams(window.location.search);
  const launchFile = launch.get('file') || '';
  const launchDirectory = launch.get('path') || (launchFile ? dirname(launchFile) : '');
  wireEvents();
  try {
    setBusy(true, 'Starting Mol*…'); await initViewer();
    if (launchFile) {
      await openFilePath(launchFile, false);
    } else {
      await browse(launchDirectory || stored.cwd || '', true);
      setBusy(false);
      const restored = state.files.find(file => file.path === stored.selected);
      if (restored) await selectFile(restored, true);
    }
  } catch (error) { showError(error.message); }
  finally { setBusy(false); }
}
start();
