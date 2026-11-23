"""Stable file-profile identity for the actual source inventory.

File relationships and source permissions are never inferred from names,
shared fields or an active bundle.
"""
from __future__ import annotations
import hashlib
from pathlib import PurePath,PureWindowsPath


def stable_file_id(filename: str, dataset: str = "") -> str:
    """Return a deterministic compact id for a file profile."""

    name = _basename(filename or "").lower()
    payload = f"{name}|{dataset or ''}".encode("utf-8")
    return "file_" + hashlib.sha1(payload).hexdigest()[:10]


def _basename(value: str) -> str:
    text = str(value or "").replace("\\", "/")
    name = PurePath(text).name
    return PureWindowsPath(name).name
