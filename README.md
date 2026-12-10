# Structure Preview

Open OnDemand Passenger app for browsing and previewing local PDB, mmCIF, CIF, and BinaryCIF files with a locally bundled Mol* viewer.

The interface is intentionally similar to an OS image preview: choose a structure in the file browser, use the left/right arrow keys to move between files, and each selection replaces the current preview. The selected folder and file are restored after a browser refresh.

## Features

- Starts in `/srv/scratch/$USER`.
- Can browse any filesystem path readable by the logged-in PUN user.
- Hides dot-prefixed files and directories.
- Supports `.pdb`, `.cif`, `.mmcif`, and `.bcif` (uncompressed only).
- Uses Mol* defaults and applies its pLDDT confidence theme when ModelCIF quality data or B-factor values are available.
- Shows size, modification time, title, method, chains, residues, and models where parseable.
- Warns before loading files of 500 MiB or larger.
- Uses local browser assets and does not require external network access at runtime.
- Accepts `?file=/absolute/path/model.pdb` links from the OOD Files integration.

## OOD Files integration

Open OnDemand 4.2.5 does not expose a supported Passenger-app registration API for file-type handlers. This repository therefore includes a small Dashboard customization at:

```text
ood-integration/structure-preview-file-action.js
```

It adds **Preview structure** to the Actions menu for `.pdb`, `.cif`, `.mmcif`, and `.bcif` files in the normal OOD Files browser. The action opens Structure Preview in a separate tab with the selected file loaded. It only appears for the local POSIX (`fs`) browser, because the Passenger app cannot directly read remote-file-provider paths.

Site administrator installation:

```bash
sudo install -m 0644 \
  ood-integration/structure-preview-file-action.js \
  /var/www/ood/public/structure-preview-file-action.js
```

Add the file to `/etc/ood/config/ondemand.d/ondemand.yml` while preserving any existing entries:

```yaml
custom_javascript_files:
  - structure-preview-file-action.js
```

The integration defaults to the system app URL `/pun/sys/structure-preview/`. For temporary sandbox testing, change `STRUCTURE_PREVIEW_URL` in the integration file to `/pun/dev/structure-preview/`. Restart the user PUN after changing Dashboard configuration; site policy may also require an Apache reload.

This Dashboard customization uses the OOD 4.2.5 Files DataTable DOM/API and should be regression-tested when OOD is upgraded.

## Open OnDemand installation

This repository is an OOD Passenger app (`role: passenger`) targeting the cluster's Python 3.6.8 runtime. From the app directory:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade 'pip==21.3.1'
.venv/bin/pip install -r requirements.txt
```

`bin/python` makes Passenger use `.venv/bin/python`. Alternatively, set `STRUCTURE_PREVIEW_PYTHON` to another compatible interpreter with the requirements installed.

After installation or code changes, restart the PUN if OOD does not automatically reload the app.

The health endpoint reports the interpreter and Flask version:

```text
api/health
```

## API

All URLs are generated or resolved relative to the OOD mount prefix, so the app works under both `/pun/dev/structure-preview/` and `/pun/sys/structure-preview/`.

- `GET api/list?path=/absolute/directory`
- `GET api/file?path=/absolute/structure.pdb`
- `GET api/metadata?path=/absolute/structure.pdb`
- `GET api/health`
- `GET /?file=/absolute/structure.pdb` — open a selected file from OOD Files
- `GET /?path=/absolute/directory` — open a directory in the preview browser

BinaryCIF files are previewed by Mol*, but detailed server-side BinaryCIF metadata is not parsed. To protect the Passenger process from very large parser allocations, detailed metadata parsing is skipped for files of 100 MiB or larger; the separate load confirmation remains at 500 MiB.

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest -q
.venv/bin/pip check
```

## Rebuilding the local Mol* bundle

The built files in `static/` are committed and Node is not needed at runtime. To rebuild them, use a Node version supported by Mol* 5.13.1:

```bash
npm ci
npm run build
```

The build emits third-party legal notices alongside the JavaScript and CSS bundles.
