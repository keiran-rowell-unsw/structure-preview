# Security notes

## Trust boundary

Structure Preview runs inside each authenticated user's Open OnDemand PUN. It deliberately allows the user to request any local path their Linux UID can traverse and read. POSIX permissions are the authorization boundary; the app does not attempt to create a second filesystem sandbox.

## Untrusted structure files

PDB, mmCIF, CIF, and BinaryCIF contents are treated as untrusted.

- Application text is inserted into the DOM with `textContent`, never application `innerHTML`.
- Mol*'s default loci-label providers are disabled because Mol* formats structure-controlled hover labels as HTML.
- Drag-and-drop loading is disabled so files cannot bypass the app's validation and large-file confirmation flow.
- Raw structure responses use explicit chemical MIME types, `Content-Disposition: attachment`, and `X-Content-Type-Options: nosniff`.
- Detailed text metadata is parsed in a separate process with CPU, wall-clock, address-space, file-descriptor, and core-dump limits.
- BinaryCIF metadata is parsed only by Mol* in the browser.

## Content Security Policy

The application sends a restrictive CSP:

```text
default-src 'self';
img-src 'self' data: blob:;
font-src 'self' data:;
style-src 'self' 'unsafe-inline';
script-src 'self';
connect-src 'self' blob:;
worker-src 'self' blob:;
object-src 'none';
frame-src 'none';
base-uri 'self';
form-action 'self';
frame-ancestors 'none'
```

Mol* requires inline styles, so `style-src 'unsafe-inline'` remains. Inline scripts, external scripts, `eval`, plugins, external forms, and framing are prohibited.

## Shared deployment

The system application and virtual environment must be root-owned, readable/executable by all PUN users, and not writable by ordinary users. See `DEPLOYMENT.md`.

The app writes no files in its installation directory. `bin/python` sets `PYTHONDONTWRITEBYTECODE=1` for read-only deployments.

## Reporting

Report suspected vulnerabilities to the site administrator and include the deployed git commit, Python version, Mol* version, request URL, and relevant PUN log excerpt. Avoid attaching sensitive structure files unless an approved secure channel is available.
