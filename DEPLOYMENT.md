# Shared Open OnDemand deployment

This runbook targets Open OnDemand 4.2.5 at `/pun/sys/structure-preview/` and follows the same system-app layout used by the site's `kod-protein-queries` application.

## Runtime model

Each request runs inside the requesting user's PUN and Linux UID. The app does not submit jobs, accept uploads, create sessions, or write user data. It can read any supported structure path that the user's POSIX permissions allow.

Python 3.12 is required. The shared application tree and virtual environment must be readable and traversable by PUN users but not writable by them.

## Install

Build `static/app.js` and `static/app.css` before packaging. Node is not required on the OOD host because the built assets are committed.

Keep immutable releases outside the OOD system-app directory and make the system-app path itself the symlink:

```text
/srv/ood-apps/structure-preview/releases/<version>/
/var/www/ood/apps/sys/structure-preview -> /srv/ood-apps/structure-preview/releases/<version>
```

Example administrator procedure:

```bash
release=/srv/ood-apps/structure-preview/releases/$(date +%Y%m%d%H%M%S)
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

sudo "$release/bin/setup-shared" /path/to/python3.12

app_root=/var/www/ood/apps/sys/structure-preview
if sudo test -e "$app_root" && ! sudo test -L "$app_root"; then
  sudo mv "$app_root" "${app_root}.previous-$(date +%Y%m%d%H%M%S)"
fi
sudo ln -sfnT "$release" "$app_root"
```

The guarded `mv` handles a one-time migration from an existing real app directory. Later upgrades replace only the app-root symlink.

`bin/setup-shared` creates `.venv`, installs pinned binary wheels, checks imports, normalizes ownership and modes, and creates `tmp/restart.txt`. It deliberately refuses to replace an existing `.venv`; use a fresh release directory for every deployment.

The selected interpreter must support `python -m venv`. If it does not include `ensurepip`, create `.venv` with the site's normal Python tooling, install `requirements.txt`, and apply the same root-owned read-only modes.

## Permissions

At minimum:

```text
directories                         0755
Python source, manifest, templates  0644
static files                        0644
bin/python, bin/setup-shared        0755
.venv readable/traversable by all PUN users
no release or venv path writable by ordinary users
```

Do not serve the development checkout from a user's home directory or group-writable scratch location.

## Configuration

On standard OOD installations, place optional per-app variables in:

```text
/etc/ood/config/apps/structure-preview/env
```

Recognised variables:

```text
STRUCTURE_PREVIEW_LOG_LEVEL=INFO
STRUCTURE_PREVIEW_METADATA_TIMEOUT_SECONDS=15
STRUCTURE_PREVIEW_METADATA_WALL_SECONDS=15
STRUCTURE_PREVIEW_METADATA_CPU_SECONDS=10
STRUCTURE_PREVIEW_METADATA_MEMORY_MB=2048
```

The 2048 MiB address-space value includes virtual address space reserved by Biopython and NumPy; it is not expected resident usage. One metadata worker is allowed per Passenger process.

## Verification

Before copying a release:

```bash
.venv/bin/pytest -q
.venv/bin/pip check
npm ci
npm run build
npm run test:browser
git diff --exit-code -- static/
```

After deployment:

1. Restart the test user's PUN and open `/pun/sys/structure-preview/`.
2. Confirm versioned CSS and JavaScript load.
3. Open a readable PDB or mmCIF file.
4. Confirm a POSIX-denied path remains denied.
5. Check `api/health` for Python 3.12 and the expected Flask version.
6. Check the user's PUN logs for startup or permission failures.

## Upgrade and rollback

Prepare a new release directory, run `bin/setup-shared`, and repoint `/var/www/ood/apps/sys/structure-preview` to it. Restart affected PUNs so Passenger resolves the new application root. Rollback is the same operation pointed at the previous release.

Never modify a shared release or `.venv` in place while PUNs are using it.
