"""Bounded-output structure metadata parsers used by the worker process."""
from __future__ import absolute_import

from pathlib import Path

UNKNOWN = {"", ".", "?"}
MAX_TEXT_LENGTH = 4096
MAX_CHAINS = 4096


def _as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _clean(value):
    value = str(value).strip()
    return None if value in UNKNOWN else value


def _bounded_text(value):
    if not value:
        return None
    value = str(value).strip()
    if len(value) <= MAX_TEXT_LENGTH:
        return value
    return value[:MAX_TEXT_LENGTH] + "…"


def _first(data, keys):
    for key in keys:
        values = _as_list(data.get(key))
        if values:
            value = _clean(values[0])
            if value is not None:
                return _bounded_text(value)
    return None


def _column_value(column, index):
    if index >= len(column):
        return None
    return _clean(column[index])


def _preferred_value(primary, fallback, index, default=None):
    return _column_value(primary, index) or _column_value(fallback, index) or default


def pdb_metadata(path):
    path = Path(path)
    chains = set()
    residues = set()
    models = set()
    title_parts = []
    method_parts = []
    atom_seen = False
    current_model = "1"
    b_factor_seen = False

    with path.open("r", encoding="ascii", errors="replace") as handle:
        for line in handle:
            record = line[0:6].strip().upper()
            if record == "TITLE":
                if sum(len(part) for part in title_parts) < MAX_TEXT_LENGTH:
                    title_parts.append(line[10:80].strip())
            elif record == "EXPDTA":
                if sum(len(part) for part in method_parts) < MAX_TEXT_LENGTH:
                    method_parts.append(line[10:80].strip())
            elif record == "MODEL":
                current_model = line[10:14].strip() or str(len(models) + 1)
                models.add(current_model)
            elif record in ("ATOM", "HETATM"):
                atom_seen = True
                if not models:
                    models.add(current_model)
                chain = line[21:22].strip() or "_"
                if len(chains) < MAX_CHAINS:
                    chains.add(chain)
                residues.add((chain, line[22:26].strip(), line[26:27].strip()))
                if len(line) >= 66 and line[60:66].strip():
                    try:
                        float(line[60:66])
                        b_factor_seen = True
                    except ValueError:
                        pass

    return {
        "title": _bounded_text(" ".join(part for part in title_parts if part)),
        "method": _bounded_text(" ".join(part for part in method_parts if part)),
        "chains": sorted(chains),
        "residues": len(residues),
        "models": len(models) if atom_seen else 0,
        "plddt_source": "B-factor (ATOM/HETATM temperature-factor field)" if b_factor_seen else None,
    }


def cif_metadata(path):
    from Bio.PDB.MMCIF2Dict import MMCIF2Dict
    data = MMCIF2Dict(str(path))

    auth_chains = _as_list(data.get("_atom_site.auth_asym_id"))
    label_chains = _as_list(data.get("_atom_site.label_asym_id"))
    auth_seq = _as_list(data.get("_atom_site.auth_seq_id"))
    label_seq = _as_list(data.get("_atom_site.label_seq_id"))
    ins_col = _as_list(data.get("_atom_site.pdbx_PDB_ins_code"))
    model_col = _as_list(data.get("_atom_site.pdbx_PDB_model_num"))
    atom_count = max(
        len(auth_chains), len(label_chains), len(auth_seq), len(label_seq), len(model_col)
    )

    chains = set()
    models = set()
    residues = set()
    for index in range(atom_count):
        chain = _preferred_value(auth_chains, label_chains, index, "_")
        seq = _preferred_value(auth_seq, label_seq, index, str(index))
        ins = _column_value(ins_col, index) or ""
        model = _column_value(model_col, index) or "1"
        if len(chains) < MAX_CHAINS:
            chains.add(chain)
        models.add(model)
        residues.add((chain, seq, ins))

    qa_metric_names = [
        str(value).strip().lower() for value in _as_list(data.get("_ma_qa_metric.name"))
    ]
    modelcif_plddt = any("plddt" in name for name in qa_metric_names)
    b_iso_values = [
        str(value).strip() for value in _as_list(data.get("_atom_site.B_iso_or_equiv"))
    ]
    b_iso = any(value not in UNKNOWN for value in b_iso_values)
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


def metadata_for_path(path):
    path = Path(path)
    extension = path.suffix.lower()
    if extension == ".pdb":
        return pdb_metadata(path)
    if extension in (".cif", ".mmcif"):
        return cif_metadata(path)
    return {
        "title": None,
        "method": None,
        "chains": [],
        "residues": None,
        "models": None,
        "plddt_source": None,
        "metadata_note": "BinaryCIF structural metadata is not available on the server",
    }
