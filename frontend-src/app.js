import { Viewer } from 'molstar/lib/apps/viewer/app.js';
import { Asset } from 'molstar/lib/mol-util/assets.js';
import 'molstar/build/viewer/molstar.css';
import './app.css';

const $ = (id) => document.getElementById(id);
const elements = {
  browser: $('browser'), path: $('path'), rows: $('rows'), empty: $('empty'),
  back: $('back'), up: $('up'), refresh: $('refresh'),
  pagePrevious: $('pagePrevious'), pageNext: $('pageNext'), pageStatus: $('pageStatus'),
  previous: $('previous'), next: $('next'),
  clear: $('clear'), title: $('title'), subtitle: $('subtitle'),
  metadata: $('metadata'), viewer: $('viewer'), busy: $('busy'), error: $('error')
};
const STORE_KEY = 'structure-preview-state-v1';
const LARGE_BYTES = 500 * 1024 * 1024;
const state = {
  cwd: '', parent: null, dirs: [], files: [], selected: '', history: [], historyIndex: -1,
  listOffset: 0, listLimit: 100, listHasMore: false,
  listCursor: '', listNextCursor: '', listCursorHistory: [],
  viewer: null, loading: false, browseGeneration: 0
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
  elements.browser.classList.toggle('locked', busy);
  elements.browser.setAttribute('aria-busy', String(busy));
  elements.path.disabled = busy;
  elements.refresh.disabled = busy;
  elements.back.disabled = busy || state.historyIndex <= 0;
  elements.up.disabled = busy || !state.parent;
  elements.pagePrevious.disabled = busy || state.listCursorHistory.length === 0;
  elements.pageNext.disabled = busy || !state.listHasMore;
  for (const button of [elements.previous, elements.next, elements.clear]) button.disabled = busy;
  elements.rows.querySelectorAll('.file-row').forEach(button => {
    button.disabled = busy || button.dataset.readable === 'false';
  });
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
  return {
    cwd: data.cwd || data.path || '', parent: data.parent ?? null, dirs, files,
    offset: Number(data.offset) || 0, limit: Number(data.limit) || 100,
    hasMore: Boolean(data.has_more), nextCursor: data.next_cursor || ''
  };
}

async function browse(path, addHistory = true, showErrors = true, cursor = '', offset = 0) {
  const generation = ++state.browseGeneration;
  if (showErrors) showError();
  elements.rows.setAttribute('aria-busy', 'true');
  try {
    const listing = normalizeListing(await getJson('list', { path, cursor, offset }));
    if (generation !== state.browseGeneration) return false;
    const directoryChanged = state.cwd !== listing.cwd;
    state.cwd = listing.cwd; state.parent = listing.parent; state.dirs = listing.dirs; state.files = listing.files;
    state.listOffset = listing.offset; state.listLimit = listing.limit; state.listHasMore = listing.hasMore;
    state.listCursor = cursor; state.listNextCursor = listing.nextCursor;
    if (directoryChanged || addHistory) state.listCursorHistory = [];
    if (addHistory && state.history[state.historyIndex] !== state.cwd) {
      state.history = state.history.slice(0, state.historyIndex + 1);
      state.history.push(state.cwd); state.historyIndex = state.history.length - 1;
    }
    renderBrowser(); saveStored();
    return true;
  } catch (error) {
    if (generation === state.browseGeneration && showErrors) showError(error.message);
    return false;
  } finally {
    if (generation === state.browseGeneration) elements.rows.removeAttribute('aria-busy');
  }
}

function renderBrowser() {
  elements.path.value = state.cwd;
  elements.back.disabled = state.loading || state.historyIndex <= 0;
  elements.up.disabled = state.loading || !state.parent;
  elements.pagePrevious.disabled = state.loading || state.listCursorHistory.length === 0;
  elements.pageNext.disabled = state.loading || !state.listHasMore;
  const entryCount = state.dirs.length + state.files.length;
  const first = entryCount ? state.listOffset + 1 : 0;
  const last = state.listOffset + entryCount;
  elements.pageStatus.textContent = entryCount ? `${first}–${last}` : '0 entries';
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
  button.type = 'button'; button.disabled = state.loading || item.readable === false;
  button.dataset.path = item.path;
  button.dataset.readable = String(item.readable !== false);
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
    viewportShowControls: false, viewportShowReset: false,
    viewportShowScreenshotControls: false, viewportShowSettings: false,
    viewportShowTrajectoryControls: false, viewportShowExpand: false,
    viewportShowToggleFullscreen: false, viewportShowSelectionMode: false,
    viewportShowAnimation: false,
    viewportBackgroundColor: '#10161e', illumination: true
  });
  state.viewer.plugin.layout.updateProps({
    isExpanded: false,
    expandToFullscreen: false,
    showControls: false
  });
  // Mol* formats structure-controlled hover labels as HTML. Disable the
  // default providers so untrusted PDB/mmCIF text never reaches that sink.
  const labelManager = state.viewer.plugin.managers.lociLabels;
  labelManager.clearProviders();
  labelManager.addProvider = () => {};
  Object.defineProperty(elements.viewer, 'structurePreviewLabelProviderCount', {
    configurable: false,
    get: () => labelManager.providers.length
  });
  elements.viewer.dataset.structureLabels = 'disabled';
  state.viewer.plugin.managers.dragAndDrop.addHandler(
    'structure-preview-disabled',
    async () => true
  );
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
  elements.title.textContent = `Loading ${file.name || basename(file.path)}…`;
  elements.subtitle.textContent = file.path;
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
  } catch (error) {
    elements.title.textContent = `Failed to load ${file.name || basename(file.path)}`;
    elements.subtitle.textContent = file.path;
    showError(error.message);
  } finally { setBusy(false); updateNavigation(); }
}

function directFileFromMetadata(metadata) {
  return {
    name: metadata.name || basename(metadata.path),
    path: metadata.path,
    format: metadata.format,
    size: metadata.size,
    mtime: metadata.mtime,
    type: 'file',
    readable: true
  };
}

function showDirectFile(metadata) {
  const file = directFileFromMetadata(metadata);
  const directory = dirname(metadata.path);
  state.cwd = directory;
  state.parent = directory === '/' ? null : dirname(directory);
  state.dirs = [];
  state.files = [file];
  state.listOffset = 0;
  state.listLimit = 100;
  state.listHasMore = false;
  state.listCursor = '';
  state.listNextCursor = '';
  state.listCursorHistory = [];
  if (state.history[state.historyIndex] !== directory) {
    state.history = state.history.slice(0, state.historyIndex + 1);
    state.history.push(directory);
    state.historyIndex = state.history.length - 1;
  }
  renderBrowser();
  saveStored();
  return file;
}

async function openFilePath(path, restoring = false) {
  showError();
  setBusy(true, 'Finding structure…');
  try {
    const metadata = await getJson('metadata', { path });
    const listed = await browse(dirname(metadata.path), true, false);
    let file = listed ? state.files.find(item => item.path === metadata.path) : null;
    if (!file && listed) {
      file = directFileFromMetadata(metadata);
      state.files.unshift(file);
      while (state.dirs.length + state.files.length > state.listLimit) {
        if (state.files.length > 1) state.files.pop();
        else state.dirs.pop();
      }
      renderBrowser();
    } else if (!file) {
      file = showDirectFile(metadata);
    }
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

function renderEmptyMetadata() {
  const row = document.createElement('div');
  const dt = document.createElement('dt');
  const dd = document.createElement('dd');
  dt.textContent = 'Status';
  dd.textContent = 'Select a structure to preview';
  row.append(dt, dd);
  elements.metadata.replaceChildren(row);
}

function renderMetadata(metadata) {
  const fields = [
    ['Format', String(metadata.format || '—').toUpperCase()], ['Size', formatBytes(metadata.size)],
    ['Modified', formatDate(metadata.mtime)], ['Models', metadata.models ?? '—'],
    ...(Number(metadata.models) > 1 ? [['Display', `Displaying model 1 of ${metadata.models}`]] : []),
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
  try {
    await state.viewer.plugin.clear();
    state.selected = '';
    saveStored();
    renderBrowser();
    elements.title.textContent = 'Structure Preview';
    elements.subtitle.textContent = 'Choose a PDB, mmCIF, CIF, or BinaryCIF file';
    renderEmptyMetadata();
    const url = new URL(window.location.href);
    url.searchParams.delete('file');
    window.history.replaceState(window.history.state, '', url);
    showError();
  } finally { setBusy(false); }
}

async function nextDirectoryPage() {
  if (!state.listHasMore || !state.listNextCursor) return;
  const previousCursor = state.listCursor;
  state.listCursorHistory.push(previousCursor);
  const loaded = await browse(
    state.cwd, false, true, state.listNextCursor, state.listOffset + state.listLimit
  );
  if (!loaded) state.listCursorHistory.pop();
  renderBrowser();
}

async function previousDirectoryPage() {
  if (!state.listCursorHistory.length) return;
  const cursor = state.listCursorHistory.pop();
  const loaded = await browse(
    state.cwd, false, true, cursor, Math.max(0, state.listOffset - state.listLimit)
  );
  if (!loaded) state.listCursorHistory.push(cursor);
  renderBrowser();
}

function wireEvents() {
  elements.path.addEventListener('keydown', event => { if (event.key === 'Enter') openLocation(elements.path.value); });
  elements.up.addEventListener('click', () => state.parent && browse(state.parent));
  elements.refresh.addEventListener('click', () => browse(state.cwd, false, true, state.listCursor, state.listOffset));
  elements.pagePrevious.addEventListener('click', previousDirectoryPage);
  elements.pageNext.addEventListener('click', nextDirectoryPage);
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
