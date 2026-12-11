# Structure Preview

Open OnDemand Passenger app for browsing and previewing local PDB, mmCIF, CIF, and BinaryCIF files with a locally bundled Mol* viewer.

The interface is intentionally similar to an OS image preview: choose a structure in the file browser, use the left/right arrow keys to move between files, and each selection replaces the current preview. The selected folder and file are restored after a browser refresh.

## Features

- Starts in `/srv/scratch/$USER`.
- Can browse any filesystem path readable by the logged-in PUN user.
- Hides dot-prefixed files and directories and lists at most 100 entries per page.
- Supports `.pdb`, `.cif`, `.mmcif`, and `.bcif` (uncompressed only).
- Uses Mol* defaults and applies its pLDDT confidence theme when ModelCIF quality data or B-factor values are available.
- Shows size, modification time, title, method, chains, residues, and models where parseable.
- Displays model 1 for multi-model files and labels it as “Displaying model 1 of N”.
- Warns before loading files of 500 MiB or larger.
- Uses local browser assets and does not require external network access at runtime.
- Accepts direct `?file=/absolute/path/model.pdb` links from jobs, reports, emails, or bookmarks.
- Parses text metadata in a resource-limited subprocess.
- Ships cache-versioned local assets to prevent stale Mol* deployments.

## Direct file links

Direct file-path loading is the primary workflow. Other OOD apps, completed-job pages, reports, emails, and bookmarks can link straight to a structure:

```text
/pun/sys/structure-preview/?file=/srv/scratch/USER/results/model.pdb
```

The app resolves and previews the file, then attempts to list its parent directory for sibling navigation. A readable file still loads when it is hidden or its parent directory cannot be listed. A user can also paste either a structure path or a directory path into the location field. The compact directory list is only a fallback for finding a file; it does not attempt to replace OOD Files operations such as upload, rename, or delete.

Open OnDemand 4.2.5 does not let an ordinary Passenger app register a file handler or receive the current selection from the Dashboard Files app. Adding an action inside OOD Files would require site-level Dashboard configuration, so this app intentionally does not depend on that integration.

## Open OnDemand installation

This repository is an OOD Passenger app (`role: passenger`) requiring Python 3.12. From the app directory:

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

`bin/python` makes Passenger use `.venv/bin/python`. See [`DEPLOYMENT.md`](DEPLOYMENT.md) for the root-owned, read-only `/pun/sys/` installation procedure and [`SECURITY.md`](SECURITY.md) for the security model.

After installation or code changes, restart the PUN if OOD does not automatically reload the app.

The health endpoint reports the interpreter and Flask version:

```text
api/health
```

## API

All URLs are generated or resolved relative to the OOD mount prefix, so the app works under both `/pun/dev/structure-preview/` and `/pun/sys/structure-preview/`.

- `GET api/list?path=/absolute/directory&offset=0` — returns up to 100 entries and an opaque `next_cursor` for the next page
- `GET api/file?path=/absolute/structure.pdb`
- `GET api/metadata?path=/absolute/structure.pdb`
- `GET api/health`
- `GET /?file=/absolute/structure.pdb` — open a selected file directly
- `GET /?path=/absolute/directory` — open a directory in the preview browser

BinaryCIF files are previewed by Mol*, but detailed server-side BinaryCIF metadata is not parsed. Text metadata parsing runs in a separate resource-limited process and is skipped for files of 100 MiB or larger; the separate browser load confirmation remains at 500 MiB.

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest -q
.venv/bin/pip check
npm ci
npx playwright install chromium
npm run test:browser
```

The browser test covers the primary direct-file workflow, a hidden readable file in a non-listable directory, CSP compatibility, and hostile structure metadata that attempts HTML/CSS injection.

## Rebuilding the local Mol* bundle

The built files in `static/` are committed and Node is not needed at runtime. To rebuild them, use a Node version supported by Mol* 5.13.1:

```bash
npm ci
npm run build
```

The build emits third-party legal notices alongside the JavaScript and CSS bundles. The unused Mol* MP4/H.264 encoder is replaced with a local disabled stub and is not included in the browser bundle.

## License

Structure Preview is released under the [MIT License](LICENSE).
