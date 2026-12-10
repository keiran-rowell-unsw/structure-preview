#!/usr/bin/env python3
"""Resource-limited metadata parser subprocess."""
from __future__ import absolute_import

import json
import os
import resource
import signal
import sys


def _positive_int(name, default):
    try:
        value = int(os.environ.get(name, default))
    except (TypeError, ValueError):
        value = default
    return max(1, value)


def apply_limits():
    # Importing Biopython/NumPy reserves substantial virtual address space even
    # for small CIF files, so the address-space ceiling must allow that baseline.
    memory_mb = _positive_int("STRUCTURE_PREVIEW_METADATA_MEMORY_MB", 2048)
    cpu_seconds = _positive_int("STRUCTURE_PREVIEW_METADATA_CPU_SECONDS", 10)
    memory_bytes = memory_mb * 1024 * 1024

    wall_seconds = _positive_int("STRUCTURE_PREVIEW_METADATA_WALL_SECONDS", 15)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    signal.alarm(wall_seconds)


def main():
    if len(sys.argv) != 2:
        print(json.dumps({"ok": False, "error": "Expected one structure path"}))
        return 2

    try:
        apply_limits()
        from structure_metadata import metadata_for_path
        metadata = metadata_for_path(sys.argv[1])
        print(json.dumps({"ok": True, "metadata": metadata}, ensure_ascii=True))
        return 0
    except MemoryError:
        print(json.dumps({"ok": False, "error": "Metadata parser exceeded its memory limit"}))
        return 3
    except ImportError:
        print(json.dumps({"ok": False, "error": "Metadata parser dependency is unavailable"}))
        return 4
    except BaseException:
        print(json.dumps({"ok": False, "error": "Unable to parse structure metadata"}))
        return 4


if __name__ == "__main__":
    sys.exit(main())
