"""Flask backend for the Open OnDemand Structure Preview application."""
from __future__ import absolute_import

import base64
import binascii
import getpass
import heapq
import json
import logging
import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_file, url_for


SUPPORTED_EXTENSIONS = {".pdb", ".cif", ".mmcif", ".bcif"}
LARGE_FILE_BYTES = 500 * 1024 * 1024
METADATA_PARSE_LIMIT_BYTES = 100 * 1024 * 1024
METADATA_OUTPUT_LIMIT_BYTES = 256 * 1024
DIRECTORY_PAGE_SIZE = 100
MAX_DIRECTORY_CURSOR_BYTES = 4096
METADATA_WORKER_SEMAPHORE = threading.BoundedSemaphore(1)

MIME_TYPES = {
    ".pdb": "chemical/x-pdb",
    ".cif": "chemical/x-cif",
    ".mmcif": "chemical/x-mmcif",
    ".bcif": "application/octet-stream",
}

_requested_log_level = os.environ.get("STRUCTURE_PREVIEW_LOG_LEVEL", "INFO").upper()
_log_level = getattr(logging, _requested_log_level, logging.INFO)
logging.basicConfig(level=_log_level, format="%(asctime)s %(levelname)s %(message)s")

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.config["JSON_SORT_KEYS"] = False


def _asset_version():
    parts = []
    for name in ("app.css", "app.js"):
        path = Path(app.root_path) / "static" / name
        try:
            stat = path.stat()
            parts.append("{:x}-{:x}".format(stat.st_size, int(stat.st_mtime * 1000000)))
        except OSError:
            parts.append(name)
    return ".".join(parts)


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


def _directory_offset(value):
    try:
        offset = int(value or 0)
    except (TypeError, ValueError):
        raise APIError("Directory offset must be an integer", 400)
    if offset < 0:
        raise APIError("Directory offset is outside the supported range", 400)
    return offset


def _encode_directory_cursor(sort_key):
    payload = json.dumps(sort_key, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def _decode_directory_cursor(value):
    if not value:
        return None
    if len(value) > MAX_DIRECTORY_CURSOR_BYTES:
        raise APIError("Directory cursor is invalid", 400)
    try:
        padding = "=" * (-len(value) % 4)
        decoded = base64.urlsafe_b64decode((value + padding).encode("ascii"))
        sort_key = json.loads(decoded.decode("ascii"))
    except (binascii.Error, TypeError, ValueError, UnicodeError):
        raise APIError("Directory cursor is invalid", 400)
    if (
        not isinstance(sort_key, list)
        or len(sort_key) != 3
        or sort_key[0] not in (0, 1, 2)
        or not isinstance(sort_key[1], str)
        or not isinstance(sort_key[2], str)
    ):
        raise APIError("Directory cursor is invalid", 400)
    return tuple(sort_key)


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
            if item["format"] is None:
                return None
            item.update(_file_facts(resolved))
            item["file_url"] = url_for("stream_structure", path=_path_string(resolved))
            item["metadata_url"] = url_for("structure_metadata", path=_path_string(resolved))
        return item
    except (OSError, APIError):
        return None


def _empty_metadata(note):
    return {
        "title": None,
        "method": None,
        "chains": [],
        "residues": None,
        "models": None,
        "plddt_source": None,
        "metadata_note": note,
    }


def _environment_int(name, default, minimum=1):
    try:
        value = int(os.environ.get(name, default))
    except (TypeError, ValueError):
        value = default
    return max(minimum, value)


def _metadata(path):
    if path.suffix.lower() == ".bcif":
        return _empty_metadata("BinaryCIF structural metadata is not available on the server")

    worker = Path(app.root_path) / "metadata_worker.py"
    timeout = _environment_int("STRUCTURE_PREVIEW_METADATA_TIMEOUT_SECONDS", 15)
    worker_env = os.environ.copy()
    worker_env.pop("PYTHONHOME", None)
    worker_env.pop("PYTHONPATH", None)
    if not METADATA_WORKER_SEMAPHORE.acquire(timeout=timeout):
        return _empty_metadata("Detailed metadata parser is busy")
    try:
        try:
            completed = subprocess.run(
                [sys.executable, str(worker), str(path)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                universal_newlines=True,
                timeout=timeout,
                check=False,
                close_fds=True,
                start_new_session=True,
                cwd=app.root_path,
                env=worker_env,
            )
        except subprocess.TimeoutExpired:
            return _empty_metadata("Detailed metadata parsing exceeded its time limit")
        except OSError:
            return _empty_metadata("Detailed metadata parser could not be started")

        if len(completed.stdout.encode("utf-8")) > METADATA_OUTPUT_LIMIT_BYTES:
            return _empty_metadata("Detailed metadata output exceeded its limit")
        try:
            payload = json.loads(completed.stdout)
        except (TypeError, ValueError):
            payload = None

        if (
            completed.returncode == 0
            and isinstance(payload, dict)
            and payload.get("ok") is True
            and isinstance(payload.get("metadata"), dict)
        ):
            return payload["metadata"]

        message = payload.get("error") if isinstance(payload, dict) else None
        if not message:
            message = "Detailed metadata parsing exceeded a resource limit or failed"
        return _empty_metadata(message)
    finally:
        METADATA_WORKER_SEMAPHORE.release()


@app.after_request
def security_headers(response):
    if request.endpoint == "static" and request.args.get("v") == _asset_version():
        response.headers["Cache-Control"] = "private, max-age=31536000, immutable"
    elif request.endpoint == "static":
        response.headers["Cache-Control"] = "no-cache"
    else:
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data: blob:; font-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-eval'; "
        "connect-src 'self' blob:; worker-src 'self' blob:; "
        "object-src 'none'; frame-src 'none'; base-uri 'none'; "
        "form-action 'none'; frame-ancestors 'none'"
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
def internal_error(error):
    app.logger.error(
        "Unhandled Structure Preview error",
        exc_info=(type(error), error, error.__traceback__),
    )
    return jsonify({"error": "Internal server error", "status": 500}), 500


@app.route("/api/list", methods=["GET"])
def list_directory():
    directory = _requested_path(request.args.get("path"))
    _check_readable(directory, directory=True)
    offset = _directory_offset(request.args.get("offset"))
    after_key = _decode_directory_cursor(request.args.get("cursor"))

    def eligible_children():
        with os.scandir(str(directory)) as children:
            for child in children:
                if child.name.startswith("."):
                    continue
                try:
                    is_dir = child.is_dir(follow_symlinks=True)
                    if not is_dir and Path(child.name).suffix.lower() not in SUPPORTED_EXTENSIONS:
                        continue
                except OSError:
                    continue
                sort_key = (0 if is_dir else 1, child.name.casefold(), child.name)
                if after_key is None or sort_key > after_key:
                    yield sort_key, Path(child.path)

    try:
        selected = heapq.nsmallest(
            DIRECTORY_PAGE_SIZE + 1,
            eligible_children(),
            key=lambda candidate: candidate[0],
        )
    except OSError:
        raise APIError("Unable to list directory", 403)

    page_candidates = selected[:DIRECTORY_PAGE_SIZE]
    entries = [
        item for item in (_list_item(path) for _sort_key, path in page_candidates)
        if item is not None
    ]
    has_more = len(selected) > DIRECTORY_PAGE_SIZE
    next_cursor = (
        _encode_directory_cursor(page_candidates[-1][0])
        if has_more and page_candidates else None
    )
    parent = directory.parent.resolve()
    return jsonify({
        "path": _path_string(directory),
        "parent": None if parent == directory else _path_string(parent),
        "entries": entries,
        "offset": offset,
        "limit": DIRECTORY_PAGE_SIZE,
        "has_previous": after_key is not None,
        "has_more": has_more,
        "next_cursor": next_cursor,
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
            as_attachment=True,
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
    try:
        from importlib.metadata import version
    except ImportError:
        from importlib_metadata import version
    return jsonify({
        "status": "ok",
        "python": sys.version,
        "flask": version("Flask"),
    })


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", asset_version=_asset_version())


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=False)
