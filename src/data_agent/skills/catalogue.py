"""Read version-controlled method materials; no runtime loading or installation."""
from pathlib import Path
import hashlib
import yaml

MATERIALS_ROOT = Path(__file__).resolve().parent / "materials"

def method_path(reference: str) -> Path:
    """Resolve one public methods/ reference inside the packaged materials."""
    normalized = reference.replace("\\", "/")
    if not normalized.startswith("methods/"):
        raise ValueError("Expected a methods/ reference")
    root = MATERIALS_ROOT.resolve()
    path = (root / normalized[len("methods/"):]).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Method material leaves its controlled directory")
    return path

def method_catalogue(*, include_content: bool = False) -> tuple[list[dict], list[dict]]:
    """Return the complete static directory and the exact bytes behind it."""
    root = MATERIALS_ROOT.resolve()
    rows, originals = [], []
    if not root.is_dir():
        raise FileNotFoundError("Packaged method materials are unavailable")
    for path in sorted(root.glob("*/SKILL.md")):
        resolved = path.resolve()
        if not resolved.is_relative_to(root):
            raise ValueError("Method material leaves its controlled directory")
        raw = path.read_bytes()
        text = raw.decode("utf-8").replace("\r\n", "\n")
        header = {}
        if text.startswith("---\n"):
            pieces = text.split("---\n", 2)
            if len(pieces) != 3:
                raise ValueError("Method material has incomplete metadata")
            try:
                header = yaml.safe_load(pieces[1]) or {}
            except yaml.YAMLError as exc:
                raise ValueError("Method material metadata is invalid") from exc
        if not isinstance(header, dict):
            raise ValueError("Method metadata must be an object")
        sha = "sha256:" + hashlib.sha256(raw).hexdigest()
        row = {"name": str(header.get("name", path.parent.name)),
                     "description": str(header.get("description", "")),
                     "version": str(header.get("version", "1.0")),
                     "path": "methods/" + path.relative_to(root).as_posix(), "sha256": sha}
        if include_content:
            row['content'] = text
        rows.append(row)
        originals.append({"path": str(resolved), "sha256": sha})
    if len({row["name"] for row in rows}) != len(rows):
        raise ValueError("Method names must be unique")
    return rows, originals
