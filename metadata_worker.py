#!/usr/bin/env python3
"""Resource-limited metadata parser subprocess."""
from __future__ import absolute_import

import json
import os
import resource
import signal
import sys

MAX_OUTPUT_BYTES = 256 * 1024


def _positive_int(name, default):
    try:
        value = int(os.environ.get(name, default))
    except (TypeError, ValueError):
        value = default
    return max(1, value)


def _protocol_stream():
    """Keep one clean output fd and silence parser/library output."""
    protocol_fd = os.dup(sys.stdout.fileno())
    devnull_fd = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(devnull_fd, sys.stdout.fileno())
        os.dup2(devnull_fd, sys.stderr.fileno())
    finally:
        os.close(devnull_fd)
    return os.fdopen(protocol_fd, "wb", 0)


def _emit(stream, payload):
    encoded = (json.dumps(payload, ensure_ascii=True) + "\n").encode("ascii")
    if len(encoded) > MAX_OUTPUT_BYTES:
        encoded = (
            json.dumps({"ok": False, "error": "Metadata output exceeded its limit"})
            + "\n"
        ).encode("ascii")
    stream.write(encoded)


def apply_limits():
    # Importing Biopython/NumPy reserves substantial virtual address space even
    # for small CIF files, so the address-space ceiling must allow that baseline.
    memory_mb = _positive_int("STRUCTURE_PREVIEW_METADATA_MEMORY_MB", 2048)
    cpu_seconds = _positive_int("STRUCTURE_PREVIEW_METADATA_CPU_SECONDS", 10)
    wall_seconds = _positive_int("STRUCTURE_PREVIEW_METADATA_WALL_SECONDS", 15)
    memory_bytes = memory_mb * 1024 * 1024

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    signal.alarm(wall_seconds)


def main():
    protocol = _protocol_stream()
    if len(sys.argv) != 2:
        _emit(protocol, {"ok": False, "error": "Expected one structure path"})
        return 2

    try:
        apply_limits()
        from structure_metadata import metadata_for_path
        metadata = metadata_for_path(sys.argv[1])
        payload = {"ok": True, "metadata": metadata}
        encoded = (json.dumps(payload, ensure_ascii=True) + "\n").encode("ascii")
        if len(encoded) > MAX_OUTPUT_BYTES:
            _emit(protocol, {"ok": False, "error": "Metadata output exceeded its limit"})
            return 5
        protocol.write(encoded)
        return 0
    except MemoryError:
        _emit(protocol, {"ok": False, "error": "Metadata parser exceeded its memory limit"})
        return 3
    except ImportError:
        _emit(protocol, {"ok": False, "error": "Metadata parser dependency is unavailable"})
        return 4
    except BaseException:
        _emit(protocol, {"ok": False, "error": "Unable to parse structure metadata"})
        return 4


if __name__ == "__main__":
    sys.exit(main())
