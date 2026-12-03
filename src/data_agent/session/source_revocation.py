"""Explicit withdrawal of a workspace source version and its descendants."""
import hashlib
import json
from pathlib import Path


def _path(sessions_root, session_id):
    root = sessions_root.resolve()
    owner = (root / session_id).resolve()
    if owner.parent != root or owner.name != session_id:
        raise ValueError("Invalid workspace owner")
    return owner / "revoked-source-versions.json"


def _revocations(session_id, sessions_root=None):
    from data_agent.config import get_config

    root = sessions_root if sessions_root is not None else get_config().sessions_resolved
    path = _path(Path(root), session_id)
    try:
        value = json.loads(path.read_bytes())
    except FileNotFoundError:
        return {}
    if (not isinstance(value, dict) or any(not version or not isinstance(item, dict)
                                          for version, item in value.items())):
        raise ValueError("Invalid source withdrawal record")
    return value


def revoked_versions(session_id, *, sessions_root=None):
    return frozenset(_revocations(session_id, sessions_root))


def path_matches_revoked_source(session_id, path):
    rows = _revocations(session_id)
    hashes = {row.get("sha256") for row in rows.values() if row.get("source_path") == str(path.resolve())}
    if not hashes:
        return False
    try:
        actual = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return True
    return actual in hashes


def identity_revoked(identity, revoked):
    return any(version in revoked for version in (
        identity.get("version_id"), *identity.get("parent_version_ids", ()), *identity.get("ancestor_version_ids", ()),
    ))


def revoke_dataset_version(session_id, name, version_id, *, delete):
    from data_agent.config import get_config
    from data_agent.session.workspace import validate_dataset_alias
    from data_agent.session.workspace_metadata import workspace_metadata_datasets
    from data_agent.utils.atomic_files import write_text_atomic

    validate_dataset_alias(name)
    root = get_config().sessions_resolved
    path = _path(root, session_id)
    metadata = workspace_metadata_datasets(json.loads((path.parent / "workspace_meta.json").read_bytes()))
    dataset = metadata.get(name, {})
    identity = dataset.get("data_identity", {})
    if not isinstance(version_id, str) or not version_id or identity.get("version_id") != version_id:
        raise LookupError("The named dataset version is no longer present")
    revoked = _revocations(session_id, root)
    if version_id not in revoked:
        revoked[version_id] = {}
        if raw_path := dataset.get("source_path"):
            from data_agent.agent.publication.contracts import digest
            source_path = str(Path(raw_path).resolve())
            origin = next((row for row in identity.get("source_origins", ())
                           if row.get("source_id") == digest(source_path) and row.get("file_sha256")), None)
            if origin:
                revoked[version_id] = {"source_path": source_path, "sha256": origin["file_sha256"]}
        write_text_atomic(path, json.dumps(revoked, sort_keys=True))
    if delete:
        data = path.parent / "data"
        for suffix in (".parquet", ".pkl"):
            (data / (name + suffix)).unlink(missing_ok=True)
