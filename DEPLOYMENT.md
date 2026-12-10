# Shared Open OnDemand deployment

This runbook targets Open OnDemand 4.2.5 Passenger apps mounted at `/pun/sys/structure-preview/`.

## Security and runtime model

Each request is handled by the requesting user's PUN and Linux UID. The app does not run jobs, accept uploads, create sessions, or write user data. Filesystem access is therefore limited by the same POSIX permissions as the user's shell account.

The shared application tree and virtual environment must be root-owned, readable and traversable by all PUN users, and not writable by them.

## Supported Python runtimes

The preferred shared runtime is Python 3.12. The legacy Rocky 8 Python 3.6 runtime remains tested for the current host, but it is end-of-life and should only be used when a site-supported modern interpreter is unavailable.

`requirements.txt` contains separately pinned dependency sets for Python 3.6 and Python 3.12. Other Python minor versions are intentionally unsupported.

## Release layout

A release/symlink layout makes rollback simple:

```text
/var/www/ood/apps/sys/structure-preview/
├── current -> releases/2026-12-10-281dafe/
└── releases/
    └── 2026-12-10-281dafe/
```

The actual site path may differ; confirm it with the OOD administrator.

## Install a release

Build `static/app.js` and `static/app.css` before packaging. Node is not required on the OOD host because the built assets are committed.

Example administrator procedure:

```bash
release=/var/www/ood/apps/sys/structure-preview/releases/$(date +%Y%m%d%H%M%S)
sudo install -d -m 0755 "$release"
sudo rsync -a --delete \
  --exclude '.git' \
  --exclude '.venv*' \
  --exclude 'node_modules' \
  --exclude 'frontend-src' \
  --exclude 'tests' \
  --exclude 'package.json' \
  --exclude 'package-lock.json' \
  --exclude 'build.mjs' \
  --exclude 'requirements-dev.txt' \
  --exclude '.pytest_cache' \
  --exclude '__pycache__' \
  ./ "$release/"

# Preferred: a site-supported Python 3.12 with the venv module available.
sudo "$release/bin/setup-shared" /path/to/python3.12

sudo ln -sfn "$release" /var/www/ood/apps/sys/structure-preview/current
sudo touch "$release/tmp/restart.txt"
```

Point the OOD system app entry at `current`, or use the release itself if the site does not use symlinked releases.

`bin/setup-shared`:

- accepts only the tested Python 3.6 or 3.12 lines;
- creates a fresh `.venv`;
- installs and verifies pinned dependencies;
- normalizes runtime modes for other users' PUNs;
- removes write permission from the shared virtual environment;
- verifies imports as the unprivileged `nobody` account when `runuser` is available;
- creates `tmp/restart.txt`.

The selected interpreter must support `python -m venv`. If the site's Python distribution omits `ensurepip`, the administrator should create the environment with the site's package manager or `uv`, install `requirements.txt`, then apply equivalent root-owned `0755` directory and `0644` file modes.

## Required permissions

At minimum:

```text
directories                         0755
app.py and other Python source      0644
manifest.yml, templates, static     0644 files
bin/python, bin/setup-shared        0755
.venv directories and bin programs readable/traversable by all users
no application or venv path writable by ordinary users
```

Do not deploy directly from a user's home directory. Home-directory traversal policy commonly prevents other PUN users from reading it.

## Configuration

Optional environment variables:

```text
STRUCTURE_PREVIEW_LOG_LEVEL=INFO
STRUCTURE_PREVIEW_METADATA_TIMEOUT_SECONDS=15
STRUCTURE_PREVIEW_METADATA_WALL_SECONDS=15
STRUCTURE_PREVIEW_METADATA_CPU_SECONDS=10
STRUCTURE_PREVIEW_METADATA_MEMORY_MB=2048
```

The 2048 MiB address-space ceiling includes the virtual address space reserved while importing Biopython and NumPy; it is not an expected resident-memory usage. Lower values must be validated with real CIF files on the deployment host. The app permits only one metadata worker at a time per Passenger process, but multiple Passenger processes can each run one worker. Use site-level Passenger limits or cgroups when a hard aggregate memory ceiling is required.

## Verification

From a staging checkout, test both supported runtimes where available:

```bash
.venv/bin/pytest -q
.venv/bin/pip check
npm ci
npm run build
git diff --exit-code -- static/
```

After deployment, verify with at least two distinct OOD users:

1. Open `/pun/sys/structure-preview/`.
2. Confirm CSS and JavaScript load with a versioned `?v=` URL.
3. Open a structure each user can read.
4. Confirm one user cannot read a path denied by POSIX permissions.
5. Open `api/health` and confirm the intended Python/Flask versions.
6. Check the PUN error logs for import or permission failures.

## Upgrade and rollback

Deploy upgrades to a new immutable release directory. Switch the `current` symlink only after verification. To roll back, repoint `current` to the previous release and touch that release's `tmp/restart.txt`.

Never update the shared `.venv` in place while PUN processes are using it.
