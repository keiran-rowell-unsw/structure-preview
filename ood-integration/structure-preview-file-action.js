/*
 * Open OnDemand 4.2.5 Dashboard Files integration for Structure Preview.
 *
 * Install this file below /var/www/ood/public and register it through
 * custom_javascript_files in the Dashboard configuration.
 */
(() => {
  'use strict';

  // Change this only if the system app has a different name or mount point.
  const STRUCTURE_PREVIEW_URL = '/pun/sys/structure-preview/';
  const SUPPORTED = new Set(['pdb', 'cif', 'mmcif', 'bcif']);
  const TABLE_SELECTOR = '#directory-contents';
  const ACTION_CLASS = 'structure-preview-file-action';

  function extension(name) {
    const value = String(name || '');
    const index = value.lastIndexOf('.');
    return index < 0 ? '' : value.slice(index + 1).toLowerCase();
  }

  function filePath(directory, name) {
    const base = String(directory || '/').replace(/\/+$/, '') || '/';
    return base === '/' ? `/${name}` : `${base}/${name}`;
  }

  function previewUrl(path) {
    const url = new URL(STRUCTURE_PREVIEW_URL, window.location.origin);
    url.searchParams.set('file', path);
    return url.href;
  }

  function addActions() {
    if (!window.jQuery || !jQuery.fn.DataTable || !jQuery.fn.DataTable.isDataTable(TABLE_SELECTOR)) return;
    if (!window.history.state || history.state.currentFilesystem !== 'fs') return;

    const table = jQuery(TABLE_SELECTOR).DataTable();
    table.rows({ page: 'current' }).every(function () {
      const row = this.data();
      if (!row || row.type === 'd' || !SUPPORTED.has(extension(row.name))) return;

      const node = this.node();
      const menu = node && node.querySelector('.actions-btn-group .dropdown-menu');
      if (!menu || menu.querySelector(`.${ACTION_CLASS}`)) return;

      const item = document.createElement('li');
      const link = document.createElement('a');
      link.className = `dropdown-item ${ACTION_CLASS}`;
      link.target = '_blank';
      link.rel = 'noopener';
      link.href = previewUrl(filePath(history.state.currentDirectory, row.name));
      link.innerHTML = '<i class="fas fa-cubes" aria-hidden="true"></i> Preview structure';
      item.appendChild(link);

      const divider = menu.querySelector('.dropdown-divider');
      menu.insertBefore(item, divider || null);
    });
  }

  function connect() {
    if (!window.jQuery || !jQuery.fn.DataTable) {
      window.setTimeout(connect, 250);
      return;
    }

    const table = document.querySelector(TABLE_SELECTOR);
    if (!table) return;

    jQuery(table).on('draw.dt.structurePreview', () => window.setTimeout(addActions, 0));
    addActions();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', connect, { once: true });
  } else {
    connect();
  }
})();
