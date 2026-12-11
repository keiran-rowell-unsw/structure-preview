from __future__ import absolute_import

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app as backend  # noqa: E402


PDB_TEXT = """HEADER    TEST STRUCTURE
TITLE     A SMALL TEST PROTEIN
EXPDTA    X-RAY DIFFRACTION
ATOM      1  N   ALA A   1      11.104  13.207   9.257  1.00 91.20           N
ATOM      2  CA  ALA A   1      12.560  13.210   9.100  1.00 92.10           C
ATOM      3  N   GLY B   2      13.000  14.000   9.000  1.00 88.00           N
END
"""

CIF_TEXT = """data_test
_entry.id test
_struct.title 'CIF test structure'
_exptl.method 'ELECTRON MICROSCOPY'
loop_
_atom_site.group_PDB
_atom_site.id
_atom_site.label_atom_id
_atom_site.label_comp_id
_atom_site.label_asym_id
_atom_site.auth_asym_id
_atom_site.label_seq_id
_atom_site.auth_seq_id
_atom_site.pdbx_PDB_ins_code
_atom_site.Cartn_x
_atom_site.Cartn_y
_atom_site.Cartn_z
_atom_site.occupancy
_atom_site.B_iso_or_equiv
_atom_site.pdbx_PDB_model_num
ATOM 1 N ALA A A 1 1 ? 1.0 2.0 3.0 1.0 80.0 1
ATOM 2 CA ALA A A 1 1 ? 1.1 2.1 3.1 1.0 82.0 1
ATOM 3 N GLY B B 2 2 ? 2.0 3.0 4.0 1.0 75.0 1
"""

CIF_LABEL_FALLBACK_TEXT = """data_fallback
loop_
_atom_site.group_PDB
_atom_site.id
_atom_site.label_atom_id
_atom_site.label_comp_id
_atom_site.label_asym_id
_atom_site.auth_asym_id
_atom_site.label_seq_id
_atom_site.auth_seq_id
_atom_site.Cartn_x
_atom_site.Cartn_y
_atom_site.Cartn_z
ATOM 1 CA ALA A ? 1 ? 1.0 2.0 3.0
ATOM 2 CA GLY A . 2 . 2.0 3.0 4.0
"""


@pytest.fixture
def files(tmp_path):
    (tmp_path / "visible.pdb").write_text(PDB_TEXT)
    (tmp_path / "sample.mmcif").write_text(CIF_TEXT)
    (tmp_path / "label-fallback.cif").write_text(CIF_LABEL_FALLBACK_TEXT)
    (tmp_path / ".hidden.pdb").write_text(PDB_TEXT)
    (tmp_path / "notes.txt").write_text("not a structure")
    (tmp_path / "folder").mkdir()
    return tmp_path


@pytest.fixture
def client():
    backend.app.config.update(TESTING=True)
    return backend.app.test_client()


def test_list_hides_dot_and_unsupported_entries(client, files):
    response = client.get("/api/list", query_string={"path": str(files)})
    assert response.status_code == 200
    data = response.get_json()
    assert [entry["name"] for entry in data["entries"]] == [
        "folder", "label-fallback.cif", "sample.mmcif", "visible.pdb"
    ]
    assert data["large_file_warning_bytes"] == 500 * 1024 * 1024
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    csp = response.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp
    assert "script-src 'self' 'unsafe-eval'" in csp
    assert "connect-src 'self' blob:" in csp
    assert "connect-src 'self' blob: data:" not in csp
    assert "base-uri 'none'" in csp
    assert "form-action 'none'" in csp
    assert "frame-ancestors 'none'" in csp


def test_directory_listing_is_paginated_at_100_entries(client, tmp_path):
    for index in reversed(range(205)):
        (tmp_path / "model-{:03d}.pdb".format(index)).write_text(PDB_TEXT)

    first = client.get("/api/list", query_string={"path": str(tmp_path)}).get_json()
    assert len(first["entries"]) == 100
    assert first["offset"] == 0
    assert first["limit"] == 100
    assert first["has_previous"] is False
    assert first["has_more"] is True
    assert [entry["name"] for entry in first["entries"]] == [
        "model-{:03d}.pdb".format(index) for index in range(100)
    ]

    second = client.get(
        "/api/list",
        query_string={
            "path": str(tmp_path), "offset": 100, "cursor": first["next_cursor"]
        },
    ).get_json()
    assert len(second["entries"]) == 100
    assert second["has_previous"] is True
    assert second["has_more"] is True
    assert [entry["name"] for entry in second["entries"]] == [
        "model-{:03d}.pdb".format(index) for index in range(100, 200)
    ]

    third = client.get(
        "/api/list",
        query_string={
            "path": str(tmp_path), "offset": 200, "cursor": second["next_cursor"]
        },
    ).get_json()
    assert len(third["entries"]) == 5
    assert third["has_more"] is False
    assert [entry["name"] for entry in third["entries"]] == [
        "model-{:03d}.pdb".format(index) for index in range(200, 205)
    ]


def test_browsing_is_not_confined_to_default_directory(client, files):
    response = client.get("/api/list", query_string={"path": str(files)})
    assert response.status_code == 200
    assert response.get_json()["path"] == os.path.realpath(str(files))


def test_mount_prefix_is_used_in_generated_urls(client, files):
    response = client.get(
        "/api/list",
        query_string={"path": str(files)},
        environ_overrides={"SCRIPT_NAME": "/pun/sys/structure-preview"},
    )
    item = next(entry for entry in response.get_json()["entries"] if entry["name"] == "visible.pdb")
    assert item["file_url"].startswith("/pun/sys/structure-preview/api/file?")
    assert item["metadata_url"].startswith("/pun/sys/structure-preview/api/metadata?")


def test_pdb_metadata(client, files):
    response = client.get("/api/metadata", query_string={"path": str(files / "visible.pdb")})
    data = response.get_json()
    assert response.status_code == 200
    assert data["title"] == "A SMALL TEST PROTEIN"
    assert data["method"] == "X-RAY DIFFRACTION"
    assert data["chains"] == ["A", "B"]
    assert data["residues"] == 2
    assert data["models"] == 1
    assert data["plddt_source"].startswith("B-factor")
    assert data["large_file"] is False


def test_cif_metadata(client, files):
    response = client.get("/api/metadata", query_string={"path": str(files / "sample.mmcif")})
    data = response.get_json()
    assert response.status_code == 200
    assert data["title"] == "CIF test structure"
    assert data["method"] == "ELECTRON MICROSCOPY"
    assert data["chains"] == ["A", "B"]
    assert data["residues"] == 2
    assert data["models"] == 1
    assert "B_iso_or_equiv" in data["plddt_source"]


def test_cif_metadata_falls_back_to_label_values(client, files):
    response = client.get("/api/metadata", query_string={"path": str(files / "label-fallback.cif")})
    data = response.get_json()
    assert response.status_code == 200
    assert data["chains"] == ["A"]
    assert data["residues"] == 2
    assert data["models"] == 1


def test_file_streaming_and_unsupported_format(client, files):
    response = client.get("/api/file", query_string={"path": str(files / "visible.pdb")})
    assert response.status_code == 200
    assert response.data.startswith(b"HEADER")
    assert response.mimetype == "chemical/x-pdb"
    assert response.headers["Content-Disposition"].startswith("attachment;")

    response = client.get("/api/file", query_string={"path": str(files / "notes.txt")})
    assert response.status_code == 415
    assert response.is_json
    assert response.get_json()["error"] == "Unsupported structure format"


def test_clean_errors(client, files):
    missing = client.get("/api/list", query_string={"path": str(files / "missing")})
    assert missing.status_code == 404
    assert missing.get_json() == {"error": "Path does not exist", "status": 404}

    missing_route = client.get("/api/not-real")
    assert missing_route.status_code == 404
    assert missing_route.is_json

    null_path = client.get("/api/list?path=%00")
    assert null_path.status_code == 404
    assert null_path.is_json


def test_health_reports_runtime(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.get_json()
    assert data["status"] == "ok"
    assert data["python"]
    assert data["flask"]
    assert "executable" not in data
    assert "default_directory" not in data


def test_index_and_static_cache_policy(client):
    index = client.get("/", environ_overrides={"SCRIPT_NAME": "/pun/dev/structure-preview"})
    assert index.status_code == 200
    version = backend._asset_version().encode("ascii")
    assert b'src="/pun/dev/structure-preview/static/app.js?v=' + version + b'"' in index.data
    assert b'href="/pun/dev/structure-preview/static/app.css?v=' + version + b'"' in index.data
    assert index.headers["Cache-Control"] == "no-store"

    static = client.get("/static/app.css")
    assert static.status_code == 200
    assert static.headers["Cache-Control"] == "no-cache"

    versioned = client.get("/static/app.css", query_string={"v": backend._asset_version()})
    assert versioned.status_code == 200
    assert versioned.headers["Cache-Control"] == "private, max-age=31536000, immutable"


def test_cif_identifier_and_worker_output_are_bounded(client, files):
    long_chain = "A" * 1000000
    path = files / "long-chain.cif"
    path.write_text(
        "data_long\n"
        "_atom_site.auth_asym_id '" + long_chain + "'\n"
        "_atom_site.auth_seq_id 1\n"
        "_atom_site.pdbx_PDB_model_num 1\n"
    )
    response = client.get("/api/metadata", query_string={"path": str(path)})
    assert response.status_code == 200
    data = response.get_json()
    assert len(data["chains"]) == 1
    assert len(data["chains"][0]) <= 129
    assert len(response.data) < backend.METADATA_OUTPUT_LIMIT_BYTES


def test_metadata_worker_timeout_is_nonfatal(client, files, monkeypatch):
    def timeout(*_args, **_kwargs):
        raise backend.subprocess.TimeoutExpired(["metadata_worker"], 1)

    monkeypatch.setattr(backend.subprocess, "run", timeout)
    response = client.get("/api/metadata", query_string={"path": str(files / "visible.pdb")})
    assert response.status_code == 200
    data = response.get_json()
    assert data["title"] is None
    assert "time limit" in data["metadata_note"]


def test_large_file_warning_metadata(client, files, monkeypatch):
    original = backend._file_facts

    def fake_facts(path):
        facts = original(path)
        facts.update({"size": backend.LARGE_FILE_BYTES, "large_file": True,
                      "warning": "File is 500 MiB or larger"})
        return facts

    monkeypatch.setattr(backend, "_file_facts", fake_facts)
    response = client.get("/api/metadata", query_string={"path": str(files / "visible.pdb")})
    assert response.get_json()["warning"] == "File is 500 MiB or larger"
