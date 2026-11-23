from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

import yaml

from data_agent.config import get_config
from data_agent.utils.logging import get_logger

logger = get_logger("project_manager")


class ProjectManager:
    """Manage user-facing analysis projects.

    Projects are organization containers. They do not own long-term knowledge;
    global knowledge and session context handle that separately.
    """

    def __init__(self, projects_dir: Optional[Path] = None):
        cfg = get_config()
        self._projects_dir = projects_dir or cfg.projects_dir

    def _project_path(self,name:str)->Path:
        if not isinstance(name,str) or not name.strip():
            raise ValueError("Project name must be nonempty")
        if Path(name).name!=name or any(c in name for c in '/\\:') or name in {'.','..'}:
            raise ValueError("Project name must be one directory name")
        root=self._projects_dir.resolve()
        path=(root/name).resolve()
        if not path.is_relative_to(root) or path==root:raise ValueError("Project path is outside the workspace")
        return path

    def create(self, name: str, description: str = "") -> dict:
        project_dir = self._project_path(name)
        if project_dir.exists():
            raise FileExistsError(f"Project '{name}' already exists: {project_dir}")

        project_dir.mkdir(parents=True, exist_ok=True)
        (project_dir / "data").mkdir(exist_ok=True)
        meta = {
            "name": name,
            "description": description,
            "created": datetime.now().strftime("%Y-%m-%d"),
            "status": "active",
            "sessions": [],
            "tags": [],
        }
        self._save_meta(name, meta)
        logger.info("Project created", extra={"extra_data": {"name": name}})
        return meta

    def list_projects(self, status: str = "") -> list[dict]:
        results = []
        if not self._projects_dir.exists():
            return results
        for child in sorted(self._projects_dir.iterdir()):
            if not child.is_dir():
                continue
            meta_path = child / "meta.yaml"
            if not meta_path.exists():
                continue
            meta = yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}
            if status and meta.get("status") != status:
                continue
            results.append(meta)
        return results

    def get(self, name: str) -> Optional[dict]:
        meta_path = self._project_path(name) / "meta.yaml"
        if not meta_path.exists():
            return None
        return yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}

    def get_dir(self, name: str) -> Optional[Path]:
        project_dir = self._project_path(name)
        if project_dir.is_dir():
            return project_dir
        return None

    def get_data_dir(self, name: str) -> Optional[Path]:
        project_dir = self.get_dir(name)
        if project_dir:
            data_dir = project_dir / "data"
            data_dir.mkdir(exist_ok=True)
            return data_dir
        return None

    def register_session(self, name: str, session_id: str) -> Optional[dict]:
        meta = self.get(name)
        if meta is None:
            return None
        from data_agent.session.history import load_session
        session = load_session(session_id)
        if session is None or session.get('project_name') != name:
            raise ValueError('Session registration must match its saved project owner')
        sessions = meta.get("sessions", [])
        if session_id not in sessions:
            sessions.append(session_id)
            meta["sessions"] = sessions
            self._save_meta(name, meta)
        return meta

    def _save_meta(self, name: str, meta: dict) -> None:
        meta_path = self._project_path(name) / "meta.yaml"
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(
            yaml.dump(meta, allow_unicode=True, default_flow_style=False),
            encoding="utf-8",
        )


_project_manager: Optional[ProjectManager] = None


def get_project_manager() -> ProjectManager:
    global _project_manager
    cfg = get_config()
    if _project_manager is None or _project_manager._projects_dir != cfg.projects_dir:
        _project_manager = ProjectManager(projects_dir=cfg.projects_dir)
    return _project_manager
