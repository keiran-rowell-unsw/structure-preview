"""Flask backend for the Open OnDemand Structure Preview application."""
from __future__ import absolute_import

import getpass
import os
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, request, send_file, url_for

try:
    from Bio.PDB.MMCIF2Dict import MMCIF2Dict
except ImportError:  # Reported cleanly by the metadata endpoint.
    MMCIF2Dict = None


SUPPORTED_EXTENSIONS = {".pdb", ".cif", ".mmcif", ".bcif"}
LARGE_FILE_BYTES = 500 * 1024 * 1024
METADATA_PARSE_LIMIT_BYTES = 100 * 1024 * 1024
MIME_TYPES = {
    ".pdb": "chemical/x-pdb",
    ".cif": "chemical/x-cif",
    ".mmcif": "chemical/x-mmcif",
    ".bcif": "application/octet-stream",
}

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.config["JSON_SORT_KEYS"] = False


class APIError(Exception):
    def __init__(self, message, status=400):
        Exception.__init__(self, message)
        self.message = message
        self.status = status


def _default_directory():
    username = os.environ.get("USER") or os.environ.get("LOGNAME") or getpass.getuser()
    if not username:
        raise APIError("Unable to determine the current user", 500)
    return Path("/srv/scratch") / username


def _requested_path(value, default=None):
    """Return an absolute, symlink-resolved POSIX path without sandboxing it."""
    if value is None or value == "":
        path = default if default is not None else _default_directory()
    else:
        # Browsing is intentionally not confined to the default directory.
        path = Path(os.path.expanduser(value))
        if not path.is_absolute():
            path = (default if default is not None else _default_directory()) / path
    try:
        return path.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        raise APIError("Path does not exist", 404)


def _check_readable(path, directory=False):
    if directory and not path.is_dir():
        raise APIError("Path is not a directory", 400)
    if not directory and not path.is_file():
        raise APIError("Path is not a file", 400)
    mode = os.R_OK | (os.X_OK if directory else 0)
    if not os.access(str(path), mode):
        raise APIError("Path is not readable", 403)


def _format_for(path):
    suffix = path.suffix.lower()
    return suffix[1:] if suffix in SUPPORTED_EXTENSIONS else None


def _file_facts(path):
    try:
        stat = path.stat()
    except OSError:
        raise APIError("Unable to read file information", 403)
    large = stat.st_size >= LARGE_FILE_BYTES
    return {
        "size": stat.st_size,
        "mtime": datetime.fromtimestamp(stat.st_mtime).isoformat(),
        "mtime_epoch": stat.st_mtime,
        "large_file": large,
        "warning": "File is 500 MiB or larger" if large else None,
    }


def _path_string(path):
    return str(path)


def _list_item(path):
    try:
        resolved = path.resolve(strict=True)
        is_dir = resolved.is_dir()
        readable = os.access(str(resolved), os.R_OK | (os.X_OK if is_dir else 0))
        item = {
            "name": path.name,
            "path": _path_string(resolved),
            "type": "directory" if is_dir else "file",
            "readable": bool(readable),
        }
        if is_dir:
            item["url"] = url_for("list_directory", path=_path_string(resolved))
        else:
            item["format"] = _format_for(resolved)
            item.update(_file_facts(resolved))
            item["file_url"] = url_for("stream_structure", path=_path_string(resolved))
            item["metadata_url"] = url_for("structure_metadata", path=_path_string(resolved))
        return item
    except (OSError, APIError):
        return None


def _as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _first(data, keys):
    for key in keys:
        values = _as_list(data.get(key))
        if values:
            value = str(values[0]).strip()
            if value not in ("", ".", "?"):
                return value
    return None


def _pdb_metadata(path):
    chains = set()
    residues = set()
    models = set()
    title_parts = []
    method_parts = []
    atom_seen = False
    current_model = "1"
    b_factor_seen = False

    try:
        with path.open("r", encoding="ascii", errors="replace") as handle:
            for line in handle:
                record = line[0:6].strip().upper()
                if record == "TITLE":
                    title_parts.append(line[10:80].strip())
                elif record == "EXPDTA":
                    method_parts.append(line[10:80].strip())
                elif record == "MODEL":
                    current_model = line[10:14].strip() or str(len(models) + 1)
                    models.add(current_model)
                elif record in ("ATOM", "HETATM"):
                    atom_seen = True
                    if not models:
                        models.add(current_model)
                    chain = line[21:22].strip() or "_"
                    chains.add(chain)
                    residue = (chain, line[22:26].strip(), line[26:27].strip())
                    residues.add(residue)
                    if len(line) >= 66 and line[60:66].strip():
                        try:
                            float(line[60:66])
                            b_factor_seen = True
                        except ValueError:
                            pass
    except (OSError, UnicodeError):
        raise APIError("Unable to parse structure file", 422)

    return {
        "title": " ".join(part for part in title_parts if part).strip() or None,
        "method": " ".join(part for part in method_parts if part).strip() or None,
        "chains": sorted(chains),
        "residues": len(residues),
        "models": len(models) if atom_seen else 0,
        "plddt_source": "B-factor (ATOM/HETATM temperature-factor field)" if b_factor_seen else None,
    }


def _cif_metadata(path):
    if MMCIF2Dict is None:
        raise APIError("mmCIF metadata support is not installed", 503)
    try:
        data = MMCIF2Dict(str(path))
    except Exception:
        raise APIError("Unable to parse structure file", 422)

    chains_col = _as_list(data.get("_atom_site.auth_asym_id") or data.get("_atom_site.label_asym_id"))
    seq_col = _as_list(data.get("_atom_site.auth_seq_id") or data.get("_atom_site.label_seq_id"))
    ins_col = _as_list(data.get("_atom_site.pdbx_PDB_ins_code"))
    model_col = _as_list(data.get("_atom_site.pdbx_PDB_model_num"))
    atom_count = max(len(chains_col), len(seq_col), len(model_col))

    chains = set(str(value) for value in chains_col if str(value) not in (".", "?", ""))
    models = set(str(value) for value in model_col if str(value) not in (".", "?", ""))
    if atom_count and not models:
        models.add("1")

    residues = set()
    for index in range(atom_count):
        chain = str(chains_col[index]) if index < len(chains_col) else "_"
        seq = str(seq_col[index]) if index < len(seq_col) else str(index)
        ins = str(ins_col[index]) if index < len(ins_col) else ""
        model = str(model_col[index]) if index < len(model_col) else "1"
        residues.add((chain, seq, ins))

    qa_metric_names = [str(value).strip().lower() for value in _as_list(data.get("_ma_qa_metric.name"))]
    modelcif_plddt = any("plddt" in name for name in qa_metric_names)
    b_iso_values = [str(value).strip() for value in _as_list(data.get("_atom_site.B_iso_or_equiv"))]
    b_iso = any(value not in ("", ".", "?") for value in b_iso_values)
    if modelcif_plddt:
        plddt_source = "ModelCIF pLDDT quality assessment"
    elif b_iso:
        plddt_source = "B-factor (_atom_site.B_iso_or_equiv)"
    else:
        plddt_source = None

    return {
        "title": _first(data, ["_struct.title", "_entry.id"]),
        "method": _first(data, ["_exptl.method", "_struct.pdbx_structure_determination_methodology"]),
        "chains": sorted(chains),
        "residues": len(residues),
        "models": len(models),
        "plddt_source": plddt_source,
    }


def _metadata(path):
    extension = path.suffix.lower()
    if extension == ".pdb":
        return _pdb_metadata(path)
    if extension in (".cif", ".mmcif"):
        return _cif_metadata(path)
    # BinaryCIF streaming is supported, but parsing it would add a large,
    # Python-version-sensitive dependency. File facts remain useful to clients.
    return {
        "title": None,
        "method": None,
        "chains": [],
        "residues": None,
        "models": None,
        "plddt_source": None,
        "metadata_note": "BinaryCIF structural metadata is not available on the server",
    }


@app.after_request
def security_headers(response):
    if request.endpoint == "static":
        response.headers["Cache-Control"] = "private, max-age=3600"
    else:
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data: blob:; "
        "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-eval'; "
        "connect-src 'self' blob:; worker-src 'self' blob:; "
        "object-src 'none'; base-uri 'self'; frame-ancestors 'self'"
    )
    return response


@app.errorhandler(APIError)
def api_error(error):
    return jsonify({"error": error.message, "status": error.status}), error.status


@app.errorhandler(404)
def not_found(_error):
    return jsonify({"error": "Not found", "status": 404}), 404


@app.errorhandler(405)
def method_not_allowed(_error):
    return jsonify({"error": "Method not allowed", "status": 405}), 405


@app.errorhandler(500)
def internal_error(_error):
    return jsonify({"error": "Internal server error", "status": 500}), 500


@app.route("/api/list", methods=["GET"])
def list_directory():
    directory = _requested_path(request.args.get("path"))
    _check_readable(directory, directory=True)
    entries = []
    try:
        children = list(directory.iterdir())
    except OSError:
        raise APIError("Unable to list directory", 403)

    children.sort(key=lambda child: (not child.is_dir(), child.name.casefold()))
    for child in children:
        if child.name.startswith("."):
            continue
        try:
            if not child.is_dir() and child.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
        except OSError:
            continue
        item = _list_item(child)
        if item is not None:
            entries.append(item)

    parent = directory.parent.resolve()
    return jsonify({
        "path": _path_string(directory),
        "parent": None if parent == directory else _path_string(parent),
        "entries": entries,
        "supported_formats": sorted(ext[1:] for ext in SUPPORTED_EXTENSIONS),
        "large_file_warning_bytes": LARGE_FILE_BYTES,
    })


@app.route("/api/file", methods=["GET"])
def stream_structure():
    path = _requested_path(request.args.get("path"))
    _check_readable(path)
    extension = path.suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise APIError("Unsupported structure format", 415)
    try:
        return send_file(
            str(path),
            mimetype=MIME_TYPES[extension],
            as_attachment=False,
            conditional=True,
            last_modified=path.stat().st_mtime,
        )
    except OSError:
        raise APIError("Unable to read structure file", 403)


@app.route("/api/metadata", methods=["GET"])
def structure_metadata():
    path = _requested_path(request.args.get("path"))
    _check_readable(path)
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise APIError("Unsupported structure format", 415)
    result = {
        "name": path.name,
        "path": _path_string(path),
        "format": _format_for(path),
    }
    facts = _file_facts(path)
    result.update(facts)
    if facts["size"] >= METADATA_PARSE_LIMIT_BYTES:
        result.update({
            "title": None,
            "method": None,
            "chains": [],
            "residues": None,
            "models": None,
            "plddt_source": None,
            "metadata_note": "Detailed metadata is skipped for files 100 MiB or larger",
        })
    else:
        result.update(_metadata(path))
    return jsonify(result)


@app.route("/api/health", methods=["GET"])
def health():
    import flask
    import sys
    return jsonify({
        "status": "ok",
        "python": sys.version,
        "executable": sys.executable,
        "flask": flask.__version__,
        "default_directory": _path_string(_default_directory()),
    })


@app.route("/", methods=["GET"])
def index():
    index_path = Path(app.root_path) / "static" / "index.html"
    if index_path.is_file():
        return send_file(str(index_path))
    return jsonify({
        "name": "Structure Preview",
        "list_url": url_for("list_directory"),
        "default_directory": _path_string(_default_directory()),
    })


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=False)
