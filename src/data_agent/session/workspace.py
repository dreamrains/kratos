"""工作空间管理，存储已加载的数据集，支持项目绑定和变换血缘追踪。"""

from __future__ import annotations

import copy
from io import BytesIO
from contextlib import contextmanager
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Optional
import weakref

import pandas as pd

from data_agent.agent.context import (
    _ensure_context_workspace_scope,
    _install_context_workspace_binding,
    _is_context_workspace_token,
    _operate_context_workspace,
    get_current_context,
)
from data_agent.utils.logging import get_logger

logger = get_logger("workspace")


def _create_workspace_context_sync(current_context_getter):
    """Capture the trusted getter used by legacy raw-storage project updates."""

    def sync(project_name):
        ctx = current_context_getter()
        if ctx is not None:
            ctx.project_name = project_name

    return sync


_sync_current_workspace_project = _create_workspace_context_sync(get_current_context)
del _create_workspace_context_sync


def _catalog_result(datasets, transform_log):
    """One metadata projection of the visible, loaded object namespace."""
    names = set(datasets)
    return {
        "scope": "current_visible_datasets",
        "datasets": {
            name: {"rows": info["rows"], "columns": info["columns"],
                   "column_names": list(info["column_names"]),
                   "derived_from": info.get("derived_from") if info.get("derived_from") in names else None}
            for name, info in sorted(datasets.items())
        },
        "transform_history": [
            {key: entry[key] for key in ("from", "op", "to")}
            for entry in transform_log
            if entry.get("from") in names and entry.get("to") in names
        ],
    }


def validate_dataset_alias(name):
    """Dataset names become persistence filenames and must remain one segment."""
    if not isinstance(name, str) or not name or len(name) > 128 or any(c in name for c in '/\\') or name in {".", ".."} or any(ord(c) < 32 for c in name):
        raise ValueError("invalid dataset alias")


def _validate_persistence_alias(name, existing_names):
    """Reject unsafe write paths without changing existing snapshot reads."""
    import os
    validate_dataset_alias(name)
    if getattr(os.path, "isreserved", lambda value: False)(name):
        raise ValueError("platform-reserved dataset persistence name")
    normalized = os.path.normcase(name)
    if any(other != name and os.path.normcase(other) == normalized for other in existing_names):
        raise ValueError("dataset persistence path conflicts with an existing object")


def _publication_record_check(storage, owner, originals, row_scope):
    """Existing original-record inclusion, shared by native publication readers.

    Transform masks remain private to their actual producer and this read.
    Neither a row ledger nor another permission/fact owner is persisted.
    """
    import numpy as np
    from data_agent.agent.publication.source_scope import frame_row_scope_contains,row_scope_intervals
    from data_agent.tools.data_transform import transform_publication_row_groups,_transform_parameters
    from data_agent.agent.publication.facts import read_receipt_payload
    links={};checked_frames={}
    def actual(dataset,expected):
        if not expected or storage.get_data_identity(dataset)!=expected:
            raise ValueError('Actual source version or bytes changed')
        previous=checked_frames.get(dataset)
        if previous is not None and previous[1]==expected:return previous[0]
        frame=storage.get(dataset)
        if frame is None or storage._frame_fingerprint(frame)!=expected.get('fingerprint'):
            raise ValueError('Actual source version or bytes changed')
        checked_frames[dataset]=(frame,dict(expected))
        return frame
    if not originals:raise ValueError('No exact original source identity')
    for source,value in originals.items():actual(source,value)
    def trace(dataset,expected,positions,visiting):
        frame=actual(dataset,expected)
        if dataset in originals and originals[dataset]==expected:
            reference=None
            if row_scope_intervals(row_scope) is None:
                column=row_scope.get('filters',{}).get('date_column')
                if column not in frame or not len(frame):return True,None
                dates=pd.to_datetime(frame[column],errors='coerce')
                if not dates.notna().all():return True,None
                reference=dates.max().normalize()
            return True,frame_row_scope_contains(frame.iloc[positions],row_scope,reference_date=reference)
        # Equal version hashes on differently named original inputs do not
        # establish source identity. Only the named creator chain can do so.
        if not expected.get('parent_version_ids'):return False,True
        if dataset in visiting or owner is None:return True,None
        if dataset not in links:
            candidates=[receipt for receipt in owner.analysis_state.tool_receipts
                if receipt['tool_name']=='transform_data' and receipt.get('data_identities',{}).get(dataset)==expected
                and receipt.get('operation_binding',{}).get('session_id')==owner.session_id
                and dataset not in receipt['operation_binding'].get('source_data_identities',{})
                and dataset not in receipt['operation_binding'].get('existing_objects',())]
            matches=[]
            for receipt in candidates:
                result=read_receipt_payload(owner,receipt)
                if result.get('dataset')==dataset:matches.append((receipt,result))
            if len(matches)!=1:return True,None
            receipt,result=matches[0];before=receipt['operation_binding'];parents=before['source_data_identities']
            if (set(expected.get('parent_version_ids',()))!={value['version_id'] for value in parents.values()}
                    or result.get('parameters')!=_transform_parameters(receipt['method_parameters'])):return True,None
            parent_frames={parent:actual(parent,value) for parent,value in parents.items()}
            params=receipt['method_parameters'];source=params['name']
            other=next((value for parent,value in parent_frames.items() if parent!=source),parent_frames[source]) if params['operation']=='merge' else None
            groups=transform_publication_row_groups(parent_frames[source],params,frame,other=other)
            if set(groups)!=set(parents):return True,None
            links[dataset]=(parents,groups)
        parents,groups=links[dataset];results=[]
        wanted={value['version_id'] for value in originals.values()}
        for parent,value in parents.items():
            if not wanted.intersection({value['version_id'],*value.get('ancestor_version_ids',())}):continue
            selected=np.unique(np.concatenate([groups[parent][int(i)] for i in positions])) if len(positions) else np.array([],dtype=int)
            relevant,within=trace(parent,value,selected,visiting|{dataset})
            if relevant:results.append(None if not len(selected) and len(positions) else within)
        if not results:return False,True
        return True,None if any(value is None for value in results) else all(results)
    def within(dataset,expected,positions=None):
        frame=actual(dataset,expected)
        if positions is None:positions=np.arange(len(frame),dtype=int)
        relevant,result=trace(dataset,expected,positions,set())
        return result if relevant else None
    return within


class Workspace:
    """管理工作空间中的数据集快照，支持分析项目绑定和变换血缘。"""

    def __init__(self):
        self._datasets: dict[str, pd.DataFrame] = {}
        self._metadata: dict[str, dict[str, Any]] = {}
        self._derived_lineage: dict[str, dict[str, Any]] = {}
        self._transform_log: list[dict[str, Any]] = []
        self._lineage_known = True
        self._active_project: Optional[str] = None

    @staticmethod
    def _frame_fingerprint(df: pd.DataFrame) -> str:
        """Return a value-safe, deterministic identity for a dataframe snapshot."""
        digest = hashlib.sha256()
        digest.update(json.dumps([str(col) for col in df.columns], ensure_ascii=False).encode("utf-8"))
        digest.update(json.dumps([str(dtype) for dtype in df.dtypes], ensure_ascii=False).encode("utf-8"))
        digest.update(pd.util.hash_pandas_object(df, index=True, categorize=True).values.tobytes())
        return f"sha256:{digest.hexdigest()}"

    def _set_identity(
        self,
        name: str,
        df: pd.DataFrame,
        *,
        role: str,
        parent_version_ids: list[str] | None = None,
        source_fingerprint: str = "",
        expression: str = "",
        source_origins: list[dict[str, Any]] | None = None,
        ancestor_version_ids: list[str] | None = None,
    ) -> None:
        fingerprint = self._frame_fingerprint(df)
        parents = list(parent_version_ids or [])
        origins = copy.deepcopy(source_origins or [{"kind":"in_memory","source_id":name}])
        ancestors = sorted(set(parents + list(ancestor_version_ids or [])))
        version_digest = hashlib.sha256(
            json.dumps(
                {
                    "fingerprint": fingerprint,
                    "role": role,
                    "parents": parents,
                    "expression": expression,
                    "source_origins": origins,
                    "ancestor_version_ids": ancestors,
                },
                ensure_ascii=False,
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
        self.set_metadata(name, "data_identity", {
            "version_id": f"dv_{version_digest[:16]}",
            "role": role,
            "fingerprint": fingerprint,
            "source_fingerprint": source_fingerprint or fingerprint,
            "parent_version_ids": parents,
            "expression": expression,
            "source_origins": origins,
            "ancestor_version_ids": ancestors,
        })

    @property
    def active_project(self) -> Optional[str]:
        return self._active_project

    def set_project(self, name: str) -> str:
        """绑定到分析项目。"""
        from data_agent.project_manager import get_project_manager

        mgr = get_project_manager()
        meta = mgr.get(name)
        if meta is None:
            return f"Error: 项目 '{name}' 不存在。"

        self._active_project = name
        try:
            _sync_current_workspace_project(name)
        except Exception:
            pass
        logger.info("Project activated", extra={"extra_data": {"project": name}})
        return f"已切换到项目 '{name}'"

    def clear_project(self) -> str:
        """解除项目绑定，切回 inbox 模式。"""
        old = self._active_project
        self._active_project = None
        try:
            _sync_current_workspace_project(None)
        except Exception:
            pass
        if old:
            logger.info("Project deactivated", extra={"extra_data": {"project": old}})
        return "已切回到 inbox 模式"

    def add(self, name: str, df: pd.DataFrame, *, source_origin: dict[str, Any] | None = None) -> str:
        self._datasets[name] = df.copy()
        self._set_identity(name, self._datasets[name], role="raw", source_origins=[source_origin] if source_origin else None)
        return f"数据集 '{name}' 已加载: {df.shape[0]} 行 x {df.shape[1]} 列"

    def set_metadata(self, name: str, key: str, value: Any) -> None:
        if name not in self._metadata:
            self._metadata[name] = {}
        self._metadata[name][key] = value

    def get_metadata(self, name: str, key: str = "") -> Any:
        meta = self._metadata.get(name, {})
        if key:
            return meta.get(key)
        return meta

    # ── 持久化 ────────────────────────────────────────────

    def save_meta(
        self,
        session_id: str,
        dataset_names: Optional[Iterable[str]] = None,
        *, namespace_authorized: bool = False, permitted_names: Optional[Iterable[str]] = None,
    ) -> None:
        """Save workspace metadata to session directory for later restore."""
        from data_agent.session.history import _session_dir
        sdir = _session_dir(session_id)
        meta_path = sdir / "workspace_meta.json"

        # Saving one execution scope must not erase snapshots of other
        # datasets already persisted by this same session.
        from .workspace_metadata import decode_workspace_metadata, encode_workspace_metadata
        previous_state = None
        previous_meta = {}
        if meta_path.exists():
            previous_meta, previous_state = decode_workspace_metadata(json.loads(meta_path.read_text(encoding="utf-8")))
        datasets_meta = copy.deepcopy(previous_meta) if dataset_names is not None or not self._lineage_known else {}
        names = tuple(self._datasets if dataset_names is None else dataset_names)
        def current_info(name):
            df = self._datasets[name]
            return {
                "shape": list(df.shape),
                "columns": list(df.columns),
                "data_identity": copy.deepcopy(
                    self._metadata.get(name, {}).get("data_identity", {})
                ),
                "source_path": self._metadata.get(name, {}).get("_source_path", ""),
                "source_fmt": self._metadata.get(name, {}).get("_source_fmt", ""),
                "context": self._metadata.get(name, {}).get("context", ""),
                "upload_binding": {key:self._metadata.get(name,{}).get(key,"")
                    for key in ("_upload_id","_original_filename","_source_sha256")},
                **({"column_algebra":copy.deepcopy(self._metadata[name]["_column_algebra"])}
                   if "_column_algebra" in self._metadata.get(name,{}) else {}),
                "version_archive": {key:self._metadata.get(name,{}).get(key,"")
                    for key in ("archived_from","archived_version_id")},
            }
        for name in names:
            if name in self._datasets:
                datasets_meta[name] = current_info(name)

        from data_agent.utils.atomic_files import write_text_atomic
        # Real RAM fields are saved at the existing atomic commit, after mutation.
        known=((dataset_names is None or namespace_authorized) and self._lineage_known
               and set(names)==set(self._datasets) and set(datasets_meta)==set(self._datasets)
               and all(info.get('data_identity',{})==self.get_data_identity(name)
                       for name,info in datasets_meta.items()))
        if not known and self._lineage_known and previous_state is not None and previous_state['lineage_known']:
            # Fresh same-asset equivalence, not a cached proof or a new ledger:
            # every unselected RAM field must equal its old persisted value.
            # Only changes/edges currently readable through the original host
            # scope may extend that complete namespace; otherwise keep unknown.
            permitted=set(names if permitted_names is None else permitted_names)
            old_ids=previous_state['data_identities']
            changed_objects={n for n in set(previous_meta)|set(self._datasets)
                if n not in previous_meta or n not in self._datasets
                or previous_meta[n]!=current_info(n)}
            changed_edges={n for n in set(previous_state['lineage'])|set(self._derived_lineage)
                if previous_state['lineage'].get(n)!=self._derived_lineage.get(n)}
            def edge_allowed(name):
                if name not in permitted:return False
                for edge in (previous_state['lineage'].get(name),self._derived_lineage.get(name)):
                    if edge is not None and not set(edge.get('sources',[edge.get('source')])).issubset(permitted):return False
                return True
            log=previous_state['transform_log']
            added=self._transform_log[len(log):]
            known=(set(datasets_meta)==set(self._datasets)
                and changed_objects.issubset(permitted) and changed_objects.issubset(set(names))
                and all(datasets_meta[n]==current_info(n) for n in self._datasets)
                and all(self._frame_fingerprint(frame)==self.get_data_identity(n).get('fingerprint')
                        for n,frame in self._datasets.items())
                and all(edge_allowed(n) for n in changed_edges)
                and self._transform_log[:len(log)]==log
                and all(entry.get('from') in permitted and entry.get('to') in permitted for entry in added)
                and all(n in permitted or old_ids.get(n)==self.get_data_identity(n) for n in self._datasets))
        if known:
            document=encode_workspace_metadata(datasets_meta,self._derived_lineage,self._transform_log,lineage_known=True)
        elif previous_state is not None:
            # Keep the actual old asset values/order/identities, explicitly not
            # current. A partial scope must not persist new hidden RAM history.
            document=encode_workspace_metadata(datasets_meta,previous_state['lineage'],previous_state['transform_log'],
                lineage_known=False,data_identities=previous_state['data_identities'])
        else:
            document=encode_workspace_metadata(datasets_meta,None,None,lineage_known=False)
        serialized = json.dumps(document, ensure_ascii=False, indent=2)
        write_text_atomic(meta_path, serialized)
        if meta_path.read_bytes() != serialized.encode('utf-8'):
            raise OSError('Workspace metadata readback differs from the saved snapshot')
        logger.info("Workspace meta saved", extra={"extra_data": {"session_id": session_id, "datasets": list(datasets_meta)}})

    def persist_dataset(self, session_id: str, name: str) -> str | None:
        """Save DataFrame backup for restore.

        Parquet is preferred when an engine is installed. Pickle is a local
        fallback so session restore still works in lightweight environments.
        """
        _validate_persistence_alias(name, self._datasets)
        df = self._datasets.get(name)
        if df is None:
            return None
        from data_agent.session.history import _session_dir
        data_dir = _session_dir(session_id) / "data"
        data_dir.mkdir(exist_ok=True)
        path = data_dir / f"{name}.parquet"
        payload = BytesIO()
        try:
            df.to_parquet(payload, index=None)
        except (ImportError, ValueError, TypeError, OverflowError, NotImplementedError):
            # Valid original mixed object columns need not be representable by
            # Arrow. Preserve their exact values/dtypes using the existing
            # local snapshot format; filesystem/atomic-write errors propagate.
            path = data_dir / f"{name}.pkl"
            payload = BytesIO()
            df.to_pickle(payload)
        from data_agent.utils.atomic_files import write_bytes_atomic
        original = payload.getvalue()
        write_bytes_atomic(path, original)
        if path.read_bytes() != original:
            raise OSError('Dataset readback differs from the saved snapshot')
        logger.info("Dataset persisted", extra={"extra_data": {"session_id": session_id, "dataset": name, "path": str(path)}})
        return str(path)

    def restore_persisted_snapshot(self, session_id: str, name: str) -> bool:
        """Host rehydration: exact owned disk snapshot, never replace live data."""
        if name in self._datasets:
            return False
        snapshot = _read_persisted_snapshot(session_id, name)
        if snapshot is None:
            return False
        info, frame = snapshot
        with self._namespace_transaction():
            result = self.add(name, frame)
            self._lineage_known = False  # A partial snapshot is not a whole namespace.
            if result.startswith("Error:"):
                raise ValueError(result)
            self.set_metadata(name, "data_identity", copy.deepcopy(info["data_identity"]))
            for key, value in (("context", info.get("context", "")),
                               ("_source_path", info.get("source_path", "")),
                               ("_source_fmt", info.get("source_fmt", ""))):
                self.set_metadata(name, key, value)
            if "column_algebra" in info:
                self.set_metadata(name,"_column_algebra",copy.deepcopy(info["column_algebra"]))
            for group in ("upload_binding", "version_archive"):
                for key, value in (info.get(group) or {}).items():
                    if key in {"_upload_id", "_original_filename", "_source_sha256", "archived_from", "archived_version_id"}:
                        self.set_metadata(name, key, value)
        return True

    def restore_persisted_namespace_metadata(self, session_id: str) -> bool:
        """Restore same-owner graph/log only after actual original snapshots."""
        from data_agent.session.history import _session_dir
        from .workspace_metadata import decode_workspace_metadata
        self._lineage_known=False
        try:
            datasets,state=decode_workspace_metadata(json.loads(
                (_session_dir(session_id)/'workspace_meta.json').read_text('utf8')))
            if state is None or not state['lineage_known'] or set(datasets)!=set(self._datasets):return False
            for name,info in datasets.items():
                identity=info.get('data_identity',{})
                if (not identity or identity!=self.get_data_identity(name)
                        or self._frame_fingerprint(self._datasets[name])!=identity.get('fingerprint')):return False
        except (OSError,ValueError,TypeError,KeyError):return False
        self._derived_lineage=copy.deepcopy(state['lineage'])
        self._transform_log=copy.deepcopy(state['transform_log'])
        self._lineage_known=True
        return True

    def get(self, name: str) -> Optional[pd.DataFrame]:
        df = self._datasets.get(name)
        return df.copy(deep=True) if df is not None else None

    def get_data_identity(self, name: str) -> dict[str, Any]:
        """Return the persisted, value-safe identity for a dataset version."""
        identity = self.get_metadata(name, "data_identity")
        return copy.deepcopy(identity) if isinstance(identity, dict) else {}

    def next_analysis_name(self, source: str, label: str = "analysis") -> str:
        """Reserve a distinct logical name for a copy-on-write analysis version."""
        stem = f"{source}__{label}"
        candidate = stem
        index = 2
        while candidate in self._datasets:
            candidate = f"{stem}_{index}"
            index += 1
        return candidate

    def derive(self, source: str, name: str, df: pd.DataFrame, expression: str = "", *, column_algebra: dict | None = None) -> str:
        """从源数据派生新数据集。"""
        source_identity = self.get_data_identity(source)
        if not source_identity:
            return f"Error: source dataset '{source}' has no registered data identity"
        if name in self._datasets:
            return f"Error: derived dataset '{name}' already exists; choose a new analysis dataset name"
        self._datasets[name] = df.copy()
        self._derived_lineage[name] = {
            "source": source,
            "expression": expression,
        }
        self._set_identity(
            name,
            self._datasets[name],
            role="analysis",
            parent_version_ids=[str(source_identity["version_id"])],
            source_fingerprint=str(source_identity["fingerprint"]),
            expression=expression,
            source_origins=source_identity.get("source_origins"),
            ancestor_version_ids=source_identity.get("ancestor_version_ids"),
        )
        if column_algebra is None:
            inherited=self.get_metadata(source,"_column_algebra")
            if inherited is not None:
                column_algebra={key:value for key,value in inherited.items() if key in df.columns}
        if column_algebra is not None:
            self.set_metadata(name, "_column_algebra", copy.deepcopy(column_algebra))
        self._log_transform(source, "derive", name, {"expression": expression})
        return f"派生数据集 '{name}' 已创建: {df.shape[0]} 行 x {df.shape[1]} 列"

    def derive_multi(self, sources: list[str], name: str, df: pd.DataFrame, expression: str = "") -> str:
        """Create one analysis version with explicit multi-parent lineage."""
        try:
            _validate_persistence_alias(name, self._datasets)
        except ValueError as exc:
            return "Error: " + str(exc)
        parents = [self.get_data_identity(source) for source in sources]
        if not sources or len(parents) != len(sources) or any(not item for item in parents):
            return "Error: every multi-source parent must have a registered data identity"
        if name in self._datasets:
            return f"Error: derived dataset '{name}' already exists; choose a new analysis dataset name"
        self._datasets[name] = df.copy()
        parent_ids = [str(item["version_id"]) for item in parents]
        self._derived_lineage[name] = {"sources": list(sources), "expression": expression}
        origins = {json.dumps(origin,sort_keys=True):origin for parent in parents for origin in parent.get("source_origins",[{"kind":"unregistered"}])}
        self._set_identity(name, self._datasets[name], role="analysis", parent_version_ids=parent_ids,
                           source_fingerprint="multi:" + ",".join(str(item["fingerprint"]) for item in parents), expression=expression,
                           source_origins=[origins[key] for key in sorted(origins)],
                           ancestor_version_ids=[ancestor for parent in parents for ancestor in parent.get("ancestor_version_ids",[])])
        for source in sources:
            self._log_transform(source, "derive_multi", name, {"expression": expression, "sources": list(sources)})
        return f"多父派生数据集 '{name}' 已创建: {df.shape[0]} 行 x {df.shape[1]} 列"

    def log_transform(self, source: str, operation: str, target: str, detail: str = "") -> None:
        """记录变换操作到血缘日志。供 transform_data 等工具调用。"""
        self._log_transform(source, operation, target, {"detail": detail} if detail else {})

    def _log_transform(self, source: str, operation: str, target: str, extra: dict = None) -> None:
        entry = {
            "from": source,
            "op": operation,
            "to": target,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
        }
        if extra:
            entry.update(extra)
        self._transform_log.append(entry)

    def get_transform_log(self) -> list[dict[str, Any]]:
        """返回变换血缘日志。"""
        if not self._lineage_known:
            raise ValueError("workspace_lineage_unavailable: recorded namespace lineage was not fully restored")
        return list(self._transform_log)

    def list_datasets(self) -> dict[str, dict]:
        result = {}
        for name, df in self._datasets.items():
            lineage = self._derived_lineage.get(name, {})
            meta = self._metadata.get(name, {})
            result[name] = {
                "rows": df.shape[0],
                "columns": df.shape[1],
                "column_names": list(df.columns),
                "derived_from": lineage.get("source"),
                "data_identity": self.get_data_identity(name),
            }
            if meta:
                result[name]["metadata"] = meta
        return result

    def remove(self, name: str) -> str:
        if name in self._datasets:
            del self._datasets[name]
            self._derived_lineage.pop(name, None)
            self._metadata.pop(name, None)
            return f"数据集 '{name}' 已删除"
        return f"数据集 '{name}' 不存在"

    def relabel_dataset(self, source: str, target: str) -> str:
        """Move a host-loaded snapshot without recomputing its identity."""
        if source not in self._datasets or target in self._datasets:
            return "Error: relabel source missing or target already exists"
        try: validate_dataset_alias(target)
        except ValueError: return "Error: invalid dataset alias"
        self._datasets[target]=self._datasets.pop(source)
        self._metadata[target]=self._metadata.pop(source,{})
        if source in self._derived_lineage:self._derived_lineage[target]=self._derived_lineage.pop(source)
        self._log_transform(source,"relabel_dataset",target,{"retained_version_id":self.get_data_identity(target).get("version_id","")})
        return target

    @contextmanager
    def _namespace_transaction(self):
        """Single owner for ingestion namespace rollback; frames are copy-on-write."""
        before = (dict(self._datasets), copy.deepcopy(self._metadata),
                  copy.deepcopy(self._derived_lineage), copy.deepcopy(self._transform_log), self._lineage_known)
        try:
            yield
        except BaseException:
            self._datasets, self._metadata, self._derived_lineage, self._transform_log, self._lineage_known = before
            raise

    def commit_ingestion(self, commit, state=None):
        """One ingestion owner for memory, participating files and trust state."""
        from data_agent.utils.atomic_files import rollback_atomic_writes
        before_state = copy.deepcopy(state.__dict__) if state is not None else None
        try:
            with self._namespace_transaction(), rollback_atomic_writes():
                return commit()
        except BaseException:
            if state is not None:
                state.__dict__.clear()
                state.__dict__.update(before_state)
            raise

    def install_loaded_data(self, name, raw_df, analysis_df, source_origin, expression, replace_existing=False):
        """Commit raw parent, active analysis and optional history together."""
        validate_dataset_alias(name)
        exists = name in self._datasets
        if replace_existing and not exists:
            raise ValueError(f"数据集 '{name}' 不存在；reload_data 只更新已有数据集。")
        if exists and not replace_existing:
            raise ValueError(f"数据集 '{name}' 已存在；请指定新的数据集名称以避免覆盖已有分析版本。")
        with self._namespace_transaction():
            archived = self.archive_version(name) if exists else ""
            if archived.startswith("Error:"): raise ValueError(archived)
            raw_name = self.next_analysis_name(name, "raw")
            raw_message = self.add(raw_name, raw_df, source_origin=source_origin)
            if raw_message.startswith("Error:"): raise ValueError(raw_message)
            derived_message = self.derive(raw_name, name, analysis_df, expression=expression)
            if derived_message.startswith("Error:"): raise ValueError(derived_message)
        return {"raw_dataset": raw_name, "archived_dataset": archived,
                "raw_message": raw_message, "derived_message": derived_message,
                "source_writes": {key: copy.deepcopy(self.get_data_identity(key))
                                  for key in (name, raw_name, archived) if key}}

    def archive_version(self, name: str, label: str = "history") -> str:
        """Move an active dataset to an immutable, addressable history name.

        This is intentionally a rename of the stored snapshot rather than a
        copy followed by deletion: its dataframe, data identity and lineage
        stay intact.  A caller can then create a new active version using the
        original name, while receipts bound to the prior fingerprint remain
        auditable and can be invalidated by the freshness gate.
        """
        if name not in self._datasets:
            return f"Error: dataset '{name}' does not exist"
        archived_name = self.next_analysis_name(name, label)
        identity = copy.deepcopy(self.get_data_identity(name))
        self._datasets[archived_name] = self._datasets.pop(name)
        metadata = self._metadata.pop(name, {})
        self._metadata[archived_name] = metadata
        lineage = self._derived_lineage.pop(name, None)
        if lineage is not None:
            self._derived_lineage[archived_name] = lineage
        self.set_metadata(archived_name, "archived_from", name)
        self.set_metadata(archived_name, "archived_version_id", identity.get("version_id", ""))
        self._log_transform(
            name,
            "archive_version",
            archived_name,
            {"retained_version_id": identity.get("version_id", "")},
        )
        return archived_name


def _create_workspace_registry(
    current_context_getter,
    ensure_context_scope,
    is_context_workspace_token,
    operate_context_workspace,
):
    """Return opaque bindings and policy-enforcing operations over closure-local stores."""

    class BindingToken:
        __slots__ = ("__weakref__",)

    stores = weakref.WeakKeyDictionary()
    owners = weakref.WeakKeyDictionary()
    default_bindings = weakref.WeakKeyDictionary()
    from contextvars import ContextVar
    input_transaction=ContextVar('data_agent_input_transaction',default=None)

    def native_input(owner):
        from data_agent.agent.publication.turns import current_turn_owner
        from data_agent.agent.operation_contracts import INPUT_OPERATIONS
        from data_agent.tools.data_io import _validate_native_input_commit
        loop,frame=current_turn_owner()
        admission=getattr(loop,'_native_admission_state',None)
        binding=admission[2] if admission and len(admission)==3 and admission[0] is frame else None
        if owner is not loop.context or not binding or binding.get('method') not in INPUT_OPERATIONS:
            raise PermissionError('file_ingestion_requires_native_input_dispatch')
        _validate_native_input_commit(binding['method'],binding['method_parameters'])
        return binding

    mutating_operations = frozenset({
        "add",
        "derive",
        "derive_multi",
        "archive_version",
        "relabel_dataset",
        "install_loaded_data",
        "commit_ingestion",
        "remove",
        "set_metadata",
        "log_transform",
        "save_meta",
        "persist",
        "set_project",
        "clear_project",
    })

    def bind(owner, storage):
        token = BindingToken()
        stores[token] = storage if isinstance(storage, Workspace) else Workspace()
        if owner is not None:
            owners[token] = weakref.ref(owner)
        return token

    def bind_default(proxy):
        default_bindings[proxy] = bind(None, None)

    def operate_default(proxy, operation, *args):
        token = default_bindings.get(proxy)
        if token is None:
            raise RuntimeError("Default workspace binding is no longer available")
        return operate(token, operation, *args)

    def resolve(token):
        storage = stores.get(token)
        if storage is None:
            raise RuntimeError("Workspace binding is no longer available")
        owner_ref = owners.get(token)
        owner = owner_ref() if owner_ref is not None else None
        from data_agent.agent.execution_scope import WorkspaceScopeSnapshot

        scope = WorkspaceScopeSnapshot() if owner is None else owner.workspace_scope
        if owner is not None and scope is None:
            scope = ensure_context_scope(owner)
        return storage, owner, scope

    def readable(scope,name,storage):
        if scope.phase != 'execution':return False
        if name in scope.allowed_datasets:return True
        current=input_transaction.get()
        return bool(current is not None and current['storage'] is storage
            and name in current['identities']
            and storage.get_data_identity(name)==current['identities'][name])

    def visible_datasets(storage, scope):
        if scope.phase in {"error"}:
            return {}
        visible = storage.list_datasets()
        result = {
            name: copy.deepcopy(info)
            for name, info in visible.items()
            if readable(scope,name,storage)
        }
        for info in result.values():
            if info.get("derived_from") not in scope.allowed_datasets:
                info["derived_from"] = None
        return result

    def visible_history(storage, scope):
        if scope.phase != "execution":
            return []
        log = storage.get_transform_log()
        allowed = {name for name in storage._datasets if readable(scope,name,storage)}
        return copy.deepcopy([
            entry for entry in log
            if entry.get("from") in allowed and entry.get("to") in allowed
        ])

    def catalog_snapshot(storage, owner, scope):
        from dataclasses import asdict
        from data_agent.agent.publication.contracts import digest, encode
        raw=asdict(scope)
        raw["session_id"]=owner.session_id if owner is not None else scope.session_id
        raw["allowed_datasets"]=sorted(raw["allowed_datasets"])
        from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
        captured=WorkspaceScopeSnapshot(**raw)
        visible=visible_datasets(storage,captured)
        result=_catalog_result(visible,visible_history(storage,captured))
        return {"binding":{"session_id":raw["session_id"],"scope":raw,"scope_fingerprint":captured.fingerprint,"snapshot_sha256":digest(encode(result))},
                "result":result,"data_identities":{n:storage.get_data_identity(n) for n in visible}}

    def write_error(scope, name, derived=False):
        if scope.phase != "execution":
            return f"Error: {scope.phase}_cannot_mutate_raw_data"
        if scope.phase == "execution" and name not in scope.allowed_datasets:
            return "Error: derived_scope_not_registered" if derived else "Error: dataset_outside_current_task_scope"
        return ""

    def operate(token, operation, *args):
        active_owner = current_context_getter()
        if (
            active_owner is not None
            and not is_context_workspace_token(active_owner, token)
        ):
            return operate_context_workspace(active_owner, operation, *args)
        if operation in {"publication_chart_sources", "publication_source_identities"}:
            # Physical metadata does not resolve or advance a task read window.
            storage = stores.get(token)
            if storage is None:
                raise RuntimeError("Workspace binding is no longer available")
            if operation == "publication_chart_sources":
                return {name: (storage.get_data_identity(name), len(frame))
                        for name, frame in storage._datasets.items()}
            return {name: storage.get_data_identity(name) for name in sorted(storage._datasets)}
        storage, owner, scope = resolve(token)
        if operation in {"set_project", "clear_project"} and scope.phase == "execution":
            return "Error: execution_cannot_change_project_identity"
        if (
            operation in mutating_operations
            and scope.phase != "execution"
            and operation not in {"set_project", "clear_project"}
        ):
            return f"Error: {scope.phase}_cannot_mutate_raw_data"
        if operation == "restore_persisted_snapshot":
            # Control plane only: source session comes from the bound owner,
            # no caller-supplied frame, identity, path or session is accepted.
            return owner is not None and storage.restore_persisted_snapshot(owner.session_id, args[0])
        if operation == "restore_persisted_namespace_metadata":
            return owner is not None and storage.restore_persisted_namespace_metadata(owner.session_id)
        if operation == "scope":
            return scope
        if operation == "get":
            name = args[0]
            if not readable(scope, name, storage):
                return None
            frame = storage.get(name)
            return frame.copy(deep=True) if frame is not None else None
        if operation == "exists":
            name = args[0]
            return readable(scope, name, storage) and name in storage._datasets
        if operation == "list":
            return visible_datasets(storage, scope)
        if operation == "metadata":
            name, key = args
            if not readable(scope, name, storage) or scope.phase in {"error"}:
                return None if key else {}
            meta = copy.deepcopy(storage.get_metadata(name))
            return meta.get(key) if key else meta
        if operation == "data_identity":
            name = args[0]
            if not readable(scope, name, storage):
                return {}
            return storage.get_data_identity(name)
        if operation == "publication_measurement":
            # Rebuild only a host decision against current source bytes/schema.
            # Synthesis raw-read restrictions still apply to every model API.
            from data_agent.agent.confirmation.declared_measurements import build_measurement_mapping_candidate
            return build_measurement_mapping_candidate(workspace=storage, **args[0])
        if operation == "bound_upload_inventory":
            # Ingestion control plane: names and original-object eligibility
            # survive a finished task's narrower scope. No frames, columns or
            # values become readable to model tools.
            return {name: bool(meta.get("_source_path") and not meta.get("archived_from")
                               and storage.get_data_identity(name).get("role") != "raw")
                    for name in storage._datasets
                    for meta in [storage.get_metadata(name)]}
        if operation == "native_input_schema":
            # Host admission metadata survives a completed task's raw-read ban.
            # It exposes neither values nor execution permission to model tools.
            frame = storage.get(args[0])
            return None if frame is None else {str(c):str(frame[c].dtype) for c in frame.columns}
        if operation in {'publication_export_scope','publication_records_within'}:
            name,identity=args[:2]
            if not identity or storage.get_data_identity(name)!=identity:return None
            frame=storage.get(name)
            if frame is None or storage._frame_fingerprint(frame)!=identity.get('fingerprint'):return None
            if operation=='publication_export_scope':
                from data_agent.tools.data_io import export_output_scope
                return export_output_scope(frame)
            try:return _publication_record_check(storage,owner,args[3],args[2])(name,identity)
            except (AssertionError,ValueError,TypeError,KeyError,OverflowError,AttributeError,OSError):return None
        if operation == 'publication_python_records_within':
            name,identity,view,row_scope,scope_bounds,originals=args
            if not identity or storage.get_data_identity(name)!=identity:return None
            frame=storage.get(name)
            if frame is None or storage._frame_fingerprint(frame)!=identity.get('fingerprint'):return None
            from data_agent.tools.sandbox import python_input_mask
            from data_agent.agent.publication.source_scope import frame_row_scope_contains,row_scope_contains
            projection={key:view[key] for key in ('fields','row_scopes')}
            selected=python_input_mask(frame,projection)
            if type(view.get('rows')) is not int or int(selected.sum())!=view['rows']:return None
            # Relative limits keep the source clock used by the original grant;
            # selecting fewer rows cannot move that clock to a different day.
            if not scope_bounds:
                import numpy as np
                try:return _publication_record_check(storage,owner,originals,row_scope)(name,identity,np.flatnonzero(selected.to_numpy()))
                except (AssertionError,ValueError,TypeError,KeyError,OverflowError,AttributeError,OSError):return None
            column=row_scope.get('filters',{}).get('date_column')
            if column not in frame:return None
            dates=pd.to_datetime(frame[column],errors='coerce').dropna()
            reference=None if dates.empty else dates.max().normalize()
            if scope_bounds:
                if not row_scope_contains(row_scope,row_scope,reference_date=reference):return None
                # Publishing frozen grant endpoints is a different member
                # from publishing values from its actual observed subset.
                return all(row_scope_contains(row_scope,{'start_date':start,'end_date':end,
                    'filters':{'date_column':scope['date_column']}},reference_date=reference)
                    for scope in view['row_scopes'] for start,end in scope['ranges'])
        if operation == "publication_catalog_result":
            # Replay the captured visibility policy; no model raw-read grant.
            binding=args[0]
            if binding is None:
                return catalog_snapshot(storage,owner,scope)
            from data_agent.agent.publication.source_scope import validate_catalog_binding
            captured=validate_catalog_binding(binding,owner.session_id if owner is not None else "")
            return catalog_snapshot(storage,owner,captured)
        if operation == "publication_identity":
            return storage.get_data_identity(args[0])
        if operation == "publication_conversion_audit":
            source_name, target_name, requests = args
            source, target = storage.get(source_name), storage.get(target_name)
            if source is None or target is None or not source.index.equals(target.index) or list(source.columns)!=list(target.columns):return None
            from data_agent.tools.data_clean import _conversion_audit
            audits=[]
            for request in requests:
                column, kind, error = request
                if column not in source.columns:return None
                if error and not source[column].equals(target[column]):return None
                audits.append(_conversion_audit(source[column],target[column],target_type=kind,error=error))
            return audits
        if operation == "publication_diagnostic_result":
            tool,arguments=args;frame=storage.get(arguments["name"])
            if frame is None:return None
            from data_agent.tools.data_understand import _quick_profile_result,_readiness_result,_preview_result,_quality_result
            if tool=="interpret_dataset":
                from data_agent.tools.data_understand import _interpret_result
                peers={}
                for name in arguments.get("_bound_reads",[]):
                    if name==arguments["name"]:continue
                    other=storage.get(name)
                    if other is None:return None
                    peers[name]=other
                try:return _interpret_result(frame,arguments["name"],peers)
                except (ValueError,TypeError,OverflowError):return None
            if tool=="suggest_column_types":
                from data_agent.tools.data_clean import _type_suggestions_result
                try:return _type_suggestions_result(frame,arguments["name"])
                except (ValueError,TypeError,OverflowError):return None
            if tool=="detect_data_quality":
                try:return _quality_result(frame,arguments["name"])
                except (ValueError,TypeError,OverflowError):return None
            if tool=="preview_data":
                try:return _preview_result(frame,arguments["name"],arguments.get("n",10))
                except (ValueError,TypeError,OverflowError):return None
            try:return _quick_profile_result(frame,arguments["name"],arguments.get("compact",False)) if tool=="quick_profile" else _readiness_result(frame,arguments["name"],arguments.get("intent",""))
            except (ValueError,TypeError,OverflowError):return None
        if operation == "publication_source_unit_observation":
            name,expected,metric,column,tool,result=args
            if storage.get_data_identity(name)!=expected:
                return {"reason":"源单位的原对象身份不能核定。","units":[],"valid_rows":0}
            from data_agent.agent.publication.source_units import source_unit_observation
            return source_unit_observation(storage.get(name),metric,column,tool,result)
        if operation == "publication_comparison_input_binding":
            name, expected = args
            if storage.get_data_identity(name) != expected:
                return None
            # A hash of host-owned method metadata, never raw data exposure.
            # The existing frame identity separately binds every input value.
            payload = storage.get_metadata(name, "_column_algebra")
            return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                             allow_nan=False).encode("utf-8")).hexdigest()
        if operation == "publication_period_comparison_result":
            arguments=args[0];frame=storage.get(arguments["name"])
            if frame is None:return None
            from data_agent.tools.eda import _period_comparison_result
            try:return _period_comparison_result(frame,arguments,storage.get_metadata(arguments["name"],"_column_algebra"))
            except (ValueError,TypeError,OverflowError):return None
        if operation in {"publication_forecast_observations","publication_forecast_records_within"}:
            arguments,identity=args[:2];frame=storage.get(arguments["name"])
            if (frame is None or not isinstance(identity,dict) or storage.get_data_identity(arguments['name'])!=identity
                    or storage._frame_fingerprint(frame)!=identity.get('fingerprint')):
                return None if operation=='publication_forecast_observations' else [None]*len(args[3])
            from data_agent.tools.forecasting import _forecast_observations,forecast_publication_times
            try:
                actual=_forecast_observations(frame,arguments)
                if operation=='publication_forecast_observations':return actual
                from data_agent.agent.publication.source_scope import frame_row_scope_contains,row_scope_intervals
                from data_agent.tools.forecasting import _forecast_selection
                import numpy as np
                scope,paths,originals,output_column=args[2:];result=[]
                within=_publication_record_check(storage,owner,originals,scope)
                actual['forecast_dates']=actual['future_dates']
                column=actual['parameters']['date_col']
                dates,_,valid=_forecast_selection(frame,arguments['target_col'],column)
                global_keys={'source_rows','excluded_rows','missing_date','invalid_date','missing_value','non_numeric_value','nonfinite_value'}
                for path in paths:
                    if path==['observation'] or path[:1]==['observation'] and len(path)==2 and path[1] in global_keys:
                        result.append(within(arguments['name'],identity));continue
                    times=forecast_publication_times(actual,path)
                    if path==['parameters']:result.append(within(arguments['name'],identity,np.array([],dtype=int)))
                    elif not times:result.append(None)
                    elif path[:1]==['forecast']:
                        # Forecast dates are real output coordinates, not
                        # training rows. Only the already-bound source date
                        # role may map an output alias to the original column.
                        expected_column=scope.get('filters',{}).get('date_column')
                        if output_column is None and originals=={arguments['name']:identity} and column==expected_column:output_column=column
                        if not expected_column or output_column!=expected_column:result.append(None);continue
                        values=[]
                        for source,original in originals.items():
                            parent=storage.get(source)
                            reference=None
                            if row_scope_intervals(scope) is None:
                                if expected_column not in parent:values.append(None);continue
                                clock=pd.to_datetime(parent[expected_column],errors='coerce')
                                if not len(clock) or not clock.notna().all():values.append(None);continue
                                reference=clock.max().normalize()
                            values.append(frame_row_scope_contains(pd.DataFrame({expected_column:pd.to_datetime(times)}),scope,reference_date=reference))
                        result.append(all(value is True for value in values))
                    else:
                        selected=valid & dates.isin(pd.to_datetime(times))
                        result.append(within(arguments['name'],identity,np.flatnonzero(selected.to_numpy())) if selected.any() else None)
                return result
            except (AssertionError,ValueError,TypeError,KeyError,OverflowError,AttributeError,OSError):
                return None if operation=='publication_forecast_observations' else [None]*len(args[3])
        if operation == 'publication_synthesis_records_within':
            arguments,identities,source,scope,paths,originals=args
            unknown=[None]*len(paths)
            from data_agent.tools.multifile import _synthesis_parameters,_synthesis_dates,_synthesis_valid
            try:
                names,metrics=_synthesis_parameters(arguments)
                if source not in names:return unknown
                frames={};dates={};valid={};zones=set()
                for name in names:
                    frame=storage.get(name);identity=identities.get(name)
                    if (frame is None or not identity or storage.get_data_identity(name)!=identity
                            or storage._frame_fingerprint(frame)!=identity.get('fingerprint')):return unknown
                    frames[name]=frame
                    dates[name],zone=_synthesis_dates(name,frame,arguments['date_col'],metrics[name]);zones.add(zone)
                    _,valid[name],audit=_synthesis_valid(frame,dates[name],arguments['date_col'],metrics[name])
                    if not audit['effective_rows']:return unknown
                if len(zones)!=1:return unknown
                parent=frames[source]
                import numpy as np
                within=_publication_record_check(storage,owner,originals,scope)
                result=[]
                for path in paths:
                    root=path[0] if path else None
                    if path==['parameters']:
                        result.append(within(source,identities[source],np.array([],dtype=int)));continue
                    if root=='aligned_data' and len(path)>1:
                        days=sorted({day for name in names for day in dates[name].loc[valid[name]].dt.normalize()})
                        if (len(path)!=3 or type(path[1]) is not int or not 0<=path[1]<len(days)
                                or path[2]!=source):result.append(None);continue
                        mask=valid[source] & dates[source].dt.normalize().eq(days[path[1]])
                        if not mask.any():result.append(None);continue
                        positions=np.flatnonzero(mask.to_numpy())
                    elif root in {'aligned_data','aligned_rows','missing_aligned_dates'}:
                        positions=np.flatnonzero(valid[source].to_numpy())
                    elif root in {'coverage','observation'}:
                        if len(path)==1:positions=np.arange(len(parent),dtype=int)
                        elif len(path)==3 and path[1]==source:
                            key=path[2]
                            if key in {'metric','timezone','reason_counts_may_overlap'}:result.append(within(source,identities[source],np.array([],dtype=int)));continue
                            positions=(np.flatnonzero(valid[source].to_numpy()) if key in {'effective_rows','start','end','distinct_dates'} else np.arange(len(parent),dtype=int))
                        else:result.append(None);continue
                    else:result.append(None);continue
                    # Check original contributing timestamps in the explicitly
                    # selected permission column, never normalized day labels.
                    result.append(within(source,identities[source],positions))
                return result
            except (AssertionError,ValueError,TypeError,KeyError,OverflowError,AttributeError,OSError):return unknown
        if operation == "publication_time_synthesis_result":
            from data_agent.tools.multifile import _synthesis_parameters, _time_synthesis_result
            arguments=args[0]
            try:
                names,_=_synthesis_parameters(arguments)
                aligned,result=_time_synthesis_result({n:storage.get(n) for n in names},
                    {n:storage.get_data_identity(n) for n in names},arguments)
                target=arguments.get("save_as")
                if target:
                    child=storage.get(target)
                    if child is None or not child.equals(aligned):return None
                    result.update(dataset=target,derived_dataset=target,derived_identity=storage.get_data_identity(target))
                return result
            except (ValueError,TypeError,OverflowError):return None
        if operation == "publication_time_series_result":
            arguments=args[0];frame=storage.get(arguments["name"])
            if frame is None:return None
            from data_agent.tools.eda import _time_series_result
            try:return _time_series_result(frame,arguments)
            except (ValueError,TypeError,OverflowError):return None
        if operation == "publication_factor_result":
            arguments=args[0];frame=storage.get(arguments["name"])
            if frame is None:return None
            from data_agent.tools.factor_analysis import _attribution_result
            try:return _attribution_result(frame,arguments,storage.get_data_identity(arguments["name"]))
            except (ValueError,TypeError):return None
        if operation == "publication_curve_observations":
            arguments=args[0];frame=storage.get(arguments["name"])
            if frame is None:return None
            from data_agent.tools.curve_fitting import _curve_points, _weight_sensitivity, _curve_parameters, _curve_limitations
            try:
                points,mode=_curve_points(frame, **{key:arguments[key] for key in ("series_columns","x_col","y_col","zero_values","weight_col","mature_through_col","compare_weights") if key in arguments})
                parameters=_curve_parameters(mode,arguments)
                observed=[min(p['x'] for p in points),max(p['x'] for p in points)] if points else None
                return dict(points=points,parameters=parameters,observed_x_range=observed,
                    limitations=_curve_limitations(parameters,observed,scenario_points=arguments.get('scenario_points') if len(points)>=5 else None),
                    sensitivity=_weight_sensitivity(points) if arguments.get('compare_weights') else None)
            except (ValueError,TypeError,OverflowError):return None
        if operation == "publication_contribution_result":
            arguments=args[0];frame=storage.get(arguments["name"])
            if frame is None:return None
            from data_agent.tools.eda import _contribution_result
            try:return _contribution_result(frame,arguments)
            except (ValueError,TypeError):return None
        if operation == "persisted_identity_matches":
            if owner is None:return False
            name,identity,archived_from=args;snapshot=_read_persisted_snapshot(owner.session_id,name)
            return bool(snapshot is not None and snapshot[0].get("data_identity")==identity
                and snapshot[1].equals(storage.get(name))
                and (archived_from is None or snapshot[0].get('version_archive') == {
                    'archived_from': archived_from, 'archived_version_id': identity['version_id']}))
        if operation == "publication_filter_scope":
            # Storage-private verification returns only bounded provenance.
            # It neither exposes frames nor changes the model's raw-read scope.
            source_name, child_name, arguments, source_identity, child_identity = args
            if owner is None or source_name == child_name or arguments.get('name') != source_name:
                return None
            from data_agent.tools.data_transform import literal_date_filter_scope
            parsed = literal_date_filter_scope(arguments)
            if parsed is None:
                return None
            if (storage.get_data_identity(source_name) != source_identity
                    or storage.get_data_identity(child_name) != child_identity
                    or child_identity.get('parent_version_ids') != [source_identity.get('version_id')]
                    or child_identity.get('source_fingerprint') != source_identity.get('fingerprint')
                    or child_identity.get('source_origins') != source_identity.get('source_origins')):
                return None
            source, child = storage.get(source_name), storage.get(child_name)
            if source is None or child is None or parsed['date_column'] not in source.columns:
                return None
            try:
                for name, frame, identity in ((source_name, source, source_identity), (child_name, child, child_identity)):
                    persisted = _read_persisted_snapshot(owner.session_id, name)
                    if persisted is None or persisted[0].get('data_identity') != identity:
                        return None
                    pd.testing.assert_frame_equal(persisted[1], frame, check_dtype=True,
                        check_index_type=True, check_column_type=True, check_names=True, check_exact=True)
                dates = source[parsed['date_column']]
                if (not pd.api.types.is_datetime64_any_dtype(dates.dtype)
                        or isinstance(dates.dtype, pd.DatetimeTZDtype) or dates.isna().any()
                        or not dates.dt.normalize().equals(dates)):
                    return None
                # Re-run the actual unchanged predicate, not a min/max or count
                # approximation. Index, ordering, columns, dtypes and every
                # value must equal the actual persisted child.
                expected = source.query(parsed['condition'])
                pd.testing.assert_frame_equal(expected, child, check_dtype=True,
                    check_index_type=True, check_column_type=True, check_names=True, check_exact=True)
                origins = source_identity.get('source_origins', [])
                files = [origin for origin in origins if origin.get('kind') in {'uploaded_file', 'file_input'}]
                if files:
                    from data_agent.tools.data_io import _resolve_source
                    original = _resolve_source(storage.get_metadata(source_name, '_source_path') or '')
                    source_id = 'sha256:' + hashlib.sha256(str(original.resolve()).encode('utf-8')).hexdigest()
                    actual_sha = 'sha256:' + hashlib.sha256(original.read_bytes()).hexdigest()
                    if len(files) != 1 or files[0].get('source_id') != source_id or files[0].get('file_sha256') != actual_sha:
                        return None
                parameters = parsed['parameters']
                return {'schema': 'native_filter_scope.v1', 'session_id': owner.session_id,
                        'source_dataset': source_name, 'source_data_identity': copy.deepcopy(source_identity),
                        'child_dataset': child_name, 'child_data_identity': copy.deepcopy(child_identity),
                        'condition': parsed['condition'],
                        'condition_sha256': 'sha256:' + hashlib.sha256(parsed['condition'].encode('utf-8')).hexdigest(),
                        'date_column': parsed['date_column'], 'lower': parameters['start_date'],
                        'upper': parameters['end_date'], 'inclusive_lower': True, 'inclusive_upper': True,
                        'parameters': copy.deepcopy(parameters)}
            except (AssertionError, ValueError, TypeError, KeyError, OSError, PermissionError):
                return None
        if operation == "register_dataset_contract":
            if owner is None or scope.phase != "execution":return False
            receipt_id=args[0];receipt=next((r for r in owner.analysis_state.tool_receipts if r.get("id")==receipt_id),{})
            from data_agent.agent.publication.source_archives import verified_dataset_contract_producer
            effect=verified_dataset_contract_producer(owner,None,receipt_id)
            target=effect["object"]["name"] if effect else None
            snapshot=_read_persisted_snapshot(owner.session_id,target) if effect else None
            if (snapshot is None or snapshot[0].get("data_identity")!=effect["object"]["identity"]
                    or not snapshot[1].equals(storage.get(target))):return False
            from data_agent.tools.data_io import (_record_trust_workflow, _record_dataset_contract,
                _record_data_understanding_bundle, _save_trust_state)
            from data_agent.utils.data_features import scan_data_quality
            if effect['action'] == 'interpret_dataset':
                from data_agent.agent.publication.source_archives import hydrate_refs
                from data_agent.agent.publication.facts import load_receipt_result
                _, actual, payload, _ = load_receipt_result(session_id=owner.session_id, receipt_id=receipt_id)
                previous = [view for view in hydrate_refs(owner.analysis_state.dataset_contracts, trust_records=True)
                    if view.get('dataset') == target and view.get('trust_resolution', {}).get('status') == 'current']
                if len(previous) != 1: return False
                contract = previous[0]
                quality = dict(contract['quality'], quality_score=contract['quality'].get('score'))
                def record_interpretation():
                    _, _, updated = _record_dataset_contract(session_id=owner.session_id,
                        state=owner.analysis_state, dataset=target, df=snapshot[1], quality=quality,
                        interpretation_data=payload, cleaning_log_ids=contract['cleaning_log_ids'],
                        preview_digest_id=contract['preview_digest_id'], detail_path=actual['detail_ref']['path'],
                        producer_receipt_id=receipt_id)
                    _record_data_understanding_bundle(state=owner.analysis_state, session_id=owner.session_id,
                        dataset=target, df=snapshot[1], contract=updated, quality=quality)
                    _save_trust_state(owner.analysis_state, owner.session_id)
                    return True
                return storage.commit_ingestion(record_interpretation, owner.analysis_state)
            def register_child():
                _record_trust_workflow(session_id=owner.session_id,state=owner.analysis_state,
                    dataset=target,df=snapshot[1],applied=[],needs_confirm=[],
                    quality=scan_data_quality(snapshot[1]),interpretation_data={},
                    detail_path=receipt["detail_ref"]["path"],producer_receipt_id=receipt_id)
                return True
            return storage.commit_ingestion(register_child,owner.analysis_state)
        if operation == "publication_top_n_result":
            arguments=args[0];frame=storage.get(arguments["name"])
            if frame is None:return None
            from data_agent.tools.eda import _top_n_selection
            try:top,result=_top_n_selection(frame,arguments)
            except (ValueError,TypeError):return None
            target=arguments.get("save_as")
            if target:
                child=storage.get(target)
                if child is None or not child.equals(top):return None
                result.update(dataset=target,source_dataset=arguments["name"])
            return result
        if operation == "publication_group_aggregate_result":
            arguments = args[0]
            frame = storage.get(arguments["name"])
            if frame is None or arguments.get("operation") != "group_aggregate":
                return None
            from data_agent.tools.data_transform import _group_aggregate_result, _transform_parameters
            try:
                _, measurements = _group_aggregate_result(frame, _transform_parameters(arguments))
                return {"source_rows": len(frame), "measurements": measurements}
            except (ValueError, TypeError, KeyError):
                return None
        if operation == "publication_segmentation_result":
            arguments=args[0];frame=storage.get(arguments["name"])
            if frame is None:return None
            from data_agent.tools.eda import _segmentation_result
            try:return _segmentation_result(frame,arguments)
            except (ValueError,TypeError):return None
        if operation == "publication_cohort_result":
            arguments=args[0];frame=storage.get(arguments["name"])
            if frame is None:return None
            from data_agent.tools.eda import _cohort_result
            try:return _cohort_result(frame,arguments)
            except (ValueError,TypeError):return None
        if operation == "publication_funnel_result":
            arguments=args[0];frame=storage.get(arguments["name"])
            if frame is None:return None
            from data_agent.tools.eda import _funnel_result
            try:return _funnel_result(frame,arguments)
            except (ValueError,TypeError,OverflowError):return None
        if operation == "publication_chart_count_matches":
            name,identity,arguments,metadata=args
            if storage.get_data_identity(name)!=identity:return False
            from data_agent.tools.visualization import _count_chart_matches
            return _count_chart_matches(storage.get(name),arguments,metadata)
        if operation == "publication_distribution_audit":
            name,columns=args;frame=storage.get(name)
            if frame is None:return None
            from data_agent.tools.eda import _distribution_columns,_distribution_observations,_distribution_quantiles
            import numpy as np
            try:selected=_distribution_columns(frame,columns)
            except ValueError:return None
            audits={}
            for column in selected:
                values,observation=_distribution_observations(frame[column])
                audits[column]={"observation":observation,"constant_sample":bool(len(values) and np.all(values==values[0])),"quantiles":_distribution_quantiles(values)}
            return audits
        if operation == 'publication_curve_records_within':
            arguments,identity,row_scope,paths,originals=args
            name=arguments['name'];unknown=[None for _ in paths]
            from data_agent.tools.curve_fitting import _curve_publication_row_groups,curve_publication_positions
            try:
                within=_publication_record_check(storage,owner,originals,row_scope)
                frame=storage.get(name);groups=_curve_publication_row_groups(frame,arguments)
                result=[]
                for path in paths:
                    positions=curve_publication_positions(frame,arguments,path,groups=groups)
                    if positions is None or not len(positions) and path!=['parameters']:result.append(None)
                    else:result.append(within(name,identity,positions))
                return result
            except (AssertionError,ValueError,TypeError,KeyError,OverflowError,AttributeError,OSError):return unknown
        if operation == "publication_observed_date_scope":
            name,identity=args
            frame=storage.get(name)
            if (frame is None or storage.get_data_identity(name)!=identity
                    or storage._frame_fingerprint(frame)!=identity.get('fingerprint')):return None
            from data_agent.tools.data_understand import _observed_date_scope
            return _observed_date_scope(frame)
        if operation == "publication_resample_audit":
            name,parameters=args;frame=storage.get(name)
            date_col=parameters.get('date_col','')
            if frame is None or date_col not in frame.columns:return None
            from data_agent.tools.data_transform import _resample_input
            return _resample_input(frame,parameters)[1]
        if operation == "publication_cleaning_state":
            name, columns, deduplicate = args
            frame = storage.get(name)
            if frame is None: return None
            original_rows = len(frame)
            if deduplicate: frame = frame.drop_duplicates()
            selected = columns or list(frame.columns)
            if any(c not in frame.columns for c in selected): return None
            return {"original_rows":original_rows, "rows": len(frame),
                "rows_without_selected_missing":int(frame[selected].notna().all(axis=1).sum()), "columns": [
                {"column": c, "missing": int(frame[c].isna().sum()),
                 "numeric_fill":bool(pd.api.types.is_numeric_dtype(frame[c]) and not pd.api.types.is_bool_dtype(frame[c]))}
                for c in selected]}
        if operation == "publication_exists":
            # Host-only existence check for an exact canonical target.
            # No names, identities, columns or raw values are returned.
            return args[0] in storage._datasets
        if operation == "publication_frame_matches":
            name, expected = args
            frame = storage._datasets.get(name)
            return (frame is not None and storage.get_data_identity(name) == expected
                    and storage._frame_fingerprint(frame) == expected["fingerprint"])
        if operation == "receipt_identity_matches":
            # Equality grants no raw access. A durable input must still match
            # its owned bytes, including while a hot agent holds older RAM.
            name, expected = args
            if (not isinstance(expected,dict) or not expected.get('version_id')
                    or not expected.get('fingerprint') or storage.get_data_identity(name)!=expected):
                return False
            if owner is not None:
                from data_agent.config import get_config
                meta=get_config().sessions_resolved/owner.session_id/'workspace_meta.json'
                try:
                    persisted_names=json.loads(meta.read_bytes()).get('datasets',{}) if meta.exists() else {}
                    if name in persisted_names:
                        snapshot=_read_persisted_snapshot(owner.session_id,name)
                        return bool(snapshot is not None and snapshot[0].get('data_identity')==expected
                            and snapshot[1].equals(storage.get(name)))
                except (ValueError,OSError,TypeError):
                    return False
            return True
        if operation == "next_analysis_name":
            source, label = args
            if not readable(scope, source, storage):
                return ""
            return storage.next_analysis_name(source, label)
        if operation == "add":
            name, frame, origin = args
            return write_error(scope, name) or storage.add(name, frame, source_origin=origin)
        if operation in {"derive","derive_multi"}:
            if operation=="derive":source_arg,name,frame,expression,column_algebra=args
            else:source_arg,name,frame,expression=args;column_algebra=None
            sources=[source_arg] if operation=="derive" else source_arg
            if scope.phase != "execution":return f"Error: {scope.phase}_cannot_mutate_raw_data"
            if not sources or any(not readable(scope,n,storage) for n in sources):return "Error: dataset_outside_current_task_scope"
            if name in storage._datasets and not readable(scope,name,storage):return "Error: dataset_outside_current_task_scope"
            if owner is not None and owner.session_id:
                def commit_derived():
                    message=(storage.derive(sources[0],name,frame,expression,column_algebra=column_algebra) if operation=="derive"
                             else storage.derive_multi(sources,name,frame,expression))
                    if message.startswith("Error:"):return message
                    storage.persist_dataset(owner.session_id,name)
                    # This transaction just wrote and persisted exactly this
                    # child from readable parents. Its metadata may extend the
                    # known namespace without granting a later model read.
                    storage.save_meta(owner.session_id,[name], permitted_names=tuple(
                        {name}|{n for n in storage._datasets if readable(scope,n,storage)}))
                    snapshot=_read_persisted_snapshot(owner.session_id,name)
                    if (snapshot is None or not snapshot[1].equals(storage.get(name))
                            or snapshot[0].get("data_identity")!=storage.get_data_identity(name)):
                        raise ValueError("派生对象的实际快照、元数据或身份读回不一致。")
                    return message
                return storage.commit_ingestion(commit_derived,getattr(owner,"analysis_state",None))
            return storage.derive(sources[0],name,frame,expression,column_algebra=column_algebra) if operation=="derive" else storage.derive_multi(sources,name,frame,expression)
        if operation == "remove":
            name = args[0]
            return write_error(scope, name) or storage.remove(name)
        if operation == 'commit_ingestion':
            if scope.phase!='execution':raise ValueError('file_ingestion_requires_ingestion_scope')
            binding=native_input(owner)
            marker=input_transaction.set({'storage':storage,'binding':binding,'identities':{}})
            try:return storage.commit_ingestion(args[0],getattr(owner,'analysis_state',None))
            finally:input_transaction.reset(marker)
        if operation == 'install_loaded_data':
            current=input_transaction.get()
            if current is None or current['storage'] is not storage:
                raise ValueError('file_ingestion_requires_ingestion_scope')
            binding=native_input(owner)
            if current['binding']!=binding or args[0]!=binding['method_parameters'].get('name','main'):
                raise PermissionError('input_dispatch_target_changed')
            result=storage.install_loaded_data(*args)
            if current is not None and current['storage'] is storage:
                current['identities'].update(copy.deepcopy(result['source_writes']))
            return result
        if operation == "relabel_dataset":
            source,target=args
            return write_error(scope,source) or write_error(scope,target,True) or storage.relabel_dataset(source,target)
        if operation == "archive_version":
            name, label = args
            if not readable(scope, name, storage):
                return "Error: dataset_outside_current_task_scope"
            return write_error(scope, name) or storage.archive_version(name, label)
        if operation == "set_metadata":
            name, key, value = args
            return ("Error: dataset_outside_current_task_scope" if not readable(scope,name,storage) else storage.set_metadata(name, key, copy.deepcopy(value)))
        if operation == "log_transform":
            source, transform, target, detail = args
            return ("Error: dataset_outside_current_task_scope" if not readable(scope,source,storage) or not readable(scope,target,storage) else storage.log_transform(source, transform, target, detail))
        if operation == "transform_log":
            return visible_history(storage, scope)
        if operation == "save_meta":
            names = tuple(name for name in storage._datasets if readable(scope,name,storage))
            if scope.phase in {"error"}:
                names = ()
            return storage.save_meta(args[0], names, namespace_authorized=(
                scope.phase == "execution"
                and (names is None or set(names) == set(storage._datasets))),
                permitted_names=names if scope.phase == "execution" else ())
        if operation == "persist":
            session_id, name = args
            return storage.persist_dataset(session_id, name) if readable(scope, name, storage) else None
        if operation == "set_project":
            result = storage.set_project(args[0])
            if owner is not None and not result.startswith("Error:"):
                owner.project_name = args[0]
                owner.refresh_workspace_scope()
            return result
        if operation == "clear_project":
            result = storage.clear_project()
            if owner is not None:
                owner.project_name = None
                owner.refresh_workspace_scope()
            return result
        if operation == "datasets_view":
            visible = operate(token, "list")
            return {name: operate(token, "get", name) for name in visible}
        if operation == "metadata_view":
            visible = operate(token, "list")
            return {name: operate(token, "metadata", name, "") for name in visible}
        if operation == "active_project":
            return storage.active_project
        raise ValueError(f"Unsupported workspace operation: {operation}")

    return bind, operate, bind_default, operate_default


(
    _bind_workspace_store,
    _workspace_operation,
    _bind_default_workspace,
    _default_workspace_operation,
) = _create_workspace_registry(
    get_current_context,
    _ensure_context_workspace_scope,
    _is_context_workspace_token,
    _operate_context_workspace,
)
del _create_workspace_registry


def _create_workspace_token_facades(workspace_operation):
    def get_operation(token, name):
        return workspace_operation(token, "get", name)

    def add_operation(token, name, frame):
        return workspace_operation(token, "add", name, frame)

    return get_operation, add_operation


_workspace_get_operation, _workspace_add_operation = _create_workspace_token_facades(
    _workspace_operation,
)
del _create_workspace_token_facades


def _create_workspace_proxy_operation(
    current_context_getter,
    default_workspace_operation,
    context_workspace_operation,
):
    """Capture trusted dispatch facades outside the mutable module namespace."""

    def operate(proxy, operation, *args):
        context_ref = object.__getattribute__(proxy, "_WorkspaceProxy__context_ref")
        ctx = context_ref() if context_ref is not None else current_context_getter()
        if context_ref is not None and ctx is None:
            raise RuntimeError("Agent context workspace binding is no longer available")
        if ctx is None:
            return default_workspace_operation(proxy, operation, *args)
        return context_workspace_operation(ctx, operation, *args)

    return operate


class WorkspaceProxy:
    """Context-local, scope-enforcing public workspace facade."""

    def __init__(self, context=None):
        self.__context_ref = weakref.ref(context) if context is not None else None
        if context is None:
            _bind_default_workspace(self)

    __operate = _create_workspace_proxy_operation(
        get_current_context,
        _default_workspace_operation,
        _operate_context_workspace,
    )

    def _scope(self):
        return self.__operate("scope")

    def _readable(self, name: str) -> bool:
        scope = self._scope()
        if scope.phase == "execution":
            return name in scope.allowed_datasets
        return False

    def _write_error(self, name: str, *, derived: bool = False) -> str:
        scope = self._scope()
        if scope.phase != "execution":
            return f"Error: {scope.phase}_cannot_mutate_raw_data"
        if scope.phase == "execution" and name not in scope.allowed_datasets:
            return "Error: derived_scope_not_registered" if derived else "Error: dataset_outside_current_task_scope"
        return ""

    def get(self, name: str) -> Optional[pd.DataFrame]:
        return self.__operate("get", name)

    def exists(self, name: str) -> bool:
        return self.__operate("exists", name)

    def list_datasets(self) -> dict[str, dict]:
        return self.__operate("list")

    def get_metadata(self, name: str, key: str = "") -> Any:
        return self.__operate("metadata", name, key)

    def get_data_identity(self, name: str) -> dict[str, Any]:
        return self.__operate("data_identity", name)

    def _publication_measurement_candidate(self, **parameters):
        """Host-only current confirmation proof; never returns a raw frame."""
        return self.__operate("publication_measurement", parameters)

    def _bound_upload_inventory(self) -> dict[str, bool]:
        """Host upload transaction names; never exposes model-readable data."""
        return self.__operate("bound_upload_inventory")

    def _native_input_schema(self, name: str) -> dict | None:
        return self.__operate('native_input_schema', name)

    def _restore_persisted_namespace_metadata(self) -> bool:
        return self.__operate("restore_persisted_namespace_metadata")

    def _restore_persisted_snapshot(self, name: str) -> bool:
        """Host recovery; materialization does not change tool read permissions."""
        return self.__operate("restore_persisted_snapshot", name)

    def _publication_data_identity(self, name: str) -> dict:
        """Host control-plane metadata for declared goals; no raw data access."""
        return self.__operate("publication_identity", name)

    def _publication_source_identities(self) -> dict[str, dict]:
        """Storage-owned request identity inventory; never grants tool reads."""
        return self.__operate("publication_source_identities")

    def _publication_chart_sources(self) -> dict[str, tuple[dict, int]]:
        """Host chart default selection can compare scoped identities and sizes."""
        return self.__operate("publication_chart_sources")

    def _publication_group_aggregate_result(self, arguments):
        """Host replay of producer-declared whole-source aggregates."""
        return self.__operate("publication_group_aggregate_result", arguments)

    def _publication_conversion_audit(self, source, target, requests):
        """Host-only type effects; no frames or raw values leave storage."""
        return self.__operate("publication_conversion_audit", source, target, requests)

    def _publication_export_scope(self,name,identity):
        """Host metadata for the complete original export; grants no raw reads."""
        return self.__operate('publication_export_scope',name,identity)

    def _publication_records_within(self,name,identity,row_scope,*,originals=None):
        """Check a complete table's actual dated rows without returning values."""
        return self.__operate('publication_records_within',name,identity,row_scope,originals or {name:identity})

    def _publication_python_records_within(self,name,identity,view,row_scope,*,scope_bounds=False,originals=None):
        """Check actual frozen child-input rows; never execute the program again."""
        return self.__operate('publication_python_records_within',name,identity,view,row_scope,scope_bounds,originals or {name:identity})

    def _publication_catalog_result(self, binding=None):
        """Host metadata proof for exactly the existing receipt-bound objects."""
        return self.__operate("publication_catalog_result", binding)

    def _publication_diagnostic_result(self,tool,arguments):
        return self.__operate("publication_diagnostic_result",tool,arguments)

    def _publication_source_unit_observation(self,name,identity,metric,column,tool,result):
        """Host-only bounded source units;does not grant any model frame access."""
        return self.__operate("publication_source_unit_observation",name,identity,metric,column,tool,result)

    def _publication_comparison_input_binding(self, name, identity):
        return self.__operate("publication_comparison_input_binding", name, identity)

    def _publication_period_comparison_result(self, arguments):
        """Storage-owned period sums and original ratios, without frame exposure."""
        return self.__operate("publication_period_comparison_result", arguments)

    def _publication_forecast_observations(self, arguments, identity):
        """Original source observations and split; never refit an old forecast."""
        return self.__operate("publication_forecast_observations", arguments, identity)

    def _publication_forecast_records_within(self, arguments, identity, row_scope, result_paths, *, originals=None, output_column=None):
        """Batched exact forecast members; no fitted model or private row list."""
        return self.__operate('publication_forecast_records_within',arguments,identity,row_scope,result_paths,originals or {arguments['name']:identity},output_column)

    def _publication_time_synthesis_result(self, arguments):
        """Host-only original multi-parent daily result; no model raw-read grant."""
        return self.__operate("publication_time_synthesis_result", arguments)

    def _publication_synthesis_records_within(self, arguments, identities, source, row_scope, result_paths, *, originals=None):
        """Original per-source contributions/diagnostics; only booleans leave."""
        return self.__operate('publication_synthesis_records_within',arguments,identities,source,row_scope,result_paths,originals or {source:identities[source]})

    def _publication_time_series_result(self, arguments):
        """Storage-owned original time-series arithmetic, without frame exposure."""
        return self.__operate("publication_time_series_result", arguments)

    def _publication_factor_result(self, arguments):
        """Storage-owned original OLS association, without raw frame exposure."""
        return self.__operate("publication_factor_result", arguments)

    def _publication_curve_observations(self, arguments):
        """Storage-owned exact curve observations/configuration; no raw frame grant."""
        return self.__operate("publication_curve_observations", arguments)

    def _publication_contribution_result(self, arguments):
        """Storage-owned original decomposition; no raw frame exposure."""
        return self.__operate("publication_contribution_result", arguments)

    def _publication_persisted_identity_matches(self, name, identity, *, archived_from=None):
        """Host verifies an exact owned durable snapshot; no raw frame leaves storage."""
        return self.__operate("persisted_identity_matches", name, identity, archived_from)

    def _publication_filter_scope(self, source, child, arguments, source_identity, child_identity):
        """Host-only full native filter proof; no raw-frame or tool grant."""
        return self.__operate("publication_filter_scope", source, child, arguments, source_identity, child_identity)

    def _register_dataset_contract(self, receipt_id):
        """Host binds source metadata through its exact successful producer receipt."""
        return self.__operate("register_dataset_contract", receipt_id)

    def _publication_top_n_result(self, arguments):
        """Host verifies selected records and actual child without exposing a frame."""
        return self.__operate("publication_top_n_result", arguments)

    def _publication_segmentation_result(self, arguments):
        """Storage-owned cluster measurements; no frame or raw observations leave storage."""
        return self.__operate("publication_segmentation_result", arguments)

    def _publication_cohort_result(self, arguments):
        """Storage-owned monthly measurements; no frame or raw events leave storage."""
        return self.__operate("publication_cohort_result", arguments)

    def _publication_funnel_result(self, arguments):
        """Storage-owned funnel measurements; no frame or raw events leave storage."""
        return self.__operate("publication_funnel_result", arguments)

    def _publication_chart_count_matches(self,name,identity,arguments,metadata):
        """Host-only original record-count equality;no frame or read grant."""
        return self.__operate("publication_chart_count_matches",name,identity,arguments,metadata)

    def _publication_distribution_audit(self, name, columns):
        """Host-only finite observation counts; no frame or cell values."""
        return self.__operate("publication_distribution_audit", name, columns)

    def _publication_curve_records_within(self, arguments, identity, row_scope, result_paths, *, originals=None):
        """Batched exact member rows; private masks never leave the source owner."""
        return self.__operate('publication_curve_records_within',arguments,identity,row_scope,result_paths,originals or {arguments['name']:identity})

    def _publication_observed_date_scope(self, name, identity):
        """Exact typed date observations; never an execution window or a grant."""
        return self.__operate('publication_observed_date_scope', name, identity)

    def _publication_resample_audit(self, name, parameters):
        """Host-only date exclusions and applied method; no frame/cell values."""
        return self.__operate("publication_resample_audit", name, parameters)

    def _publication_cleaning_state(self, name, columns=(), deduplicate=False):
        """Host-only operation counts; never returns a frame or cell values."""
        return self.__operate("publication_cleaning_state", name, columns, deduplicate)

    def _publication_dataset_exists(self, name: str) -> bool:
        """Host publication checks presence without widening model reads."""
        return self.__operate("publication_exists", name)

    def _publication_frame_matches(self, name, identity):
        """Recheck original frame bytes without reading or deriving a product."""
        return self.__operate("publication_frame_matches", name, identity)

    def _receipt_identity_matches(self, name: str, expected: dict[str, Any]) -> bool:
        """Check a host receipt against storage without exposing raw data."""
        return self.__operate("receipt_identity_matches", name, expected)

    def next_analysis_name(self, source: str, label: str = "analysis") -> str:
        return self.__operate("next_analysis_name", source, label)


    def add(self, name: str, df: pd.DataFrame, *, source_origin: dict[str, Any] | None = None) -> str:
        return self.__operate("add", name, df, source_origin)

    def derive(self, source: str, name: str, df: pd.DataFrame, expression: str = "", *, column_algebra: dict | None = None) -> str:
        return self.__operate("derive", source, name, df, expression, column_algebra)

    def derive_multi(self, sources: list[str], name: str, df: pd.DataFrame, expression: str = "") -> str:
        return self.__operate("derive_multi", sources, name, df, expression)

    def remove(self, name: str) -> str:
        return self.__operate("remove", name)

    def commit_ingestion(self, commit):
        return self.__operate("commit_ingestion", commit)

    def install_loaded_data(self, name, raw_df, analysis_df, source_origin, expression, replace_existing=False):
        return self.__operate("install_loaded_data", name, raw_df, analysis_df, source_origin, expression, replace_existing)


    def relabel_dataset(self, source: str, target: str) -> str:
        return self.__operate("relabel_dataset",source,target)

    def archive_version(self, name: str, label: str = "history") -> str:
        return self.__operate("archive_version", name, label)

    def set_metadata(self, name: str, key: str, value: Any) -> Any:
        return self.__operate("set_metadata", name, key, value)

    def log_transform(self, source: str, operation: str, target: str, detail: str = "") -> Any:
        return self.__operate("log_transform", source, operation, target, detail)

    def get_transform_log(self) -> list[dict[str, Any]]:
        return self.__operate("transform_log")

    # Persistence operates on internal storage and does not return raw data.
    def save_meta(self, session_id: str) -> None:
        return self.__operate("save_meta", session_id)

    def persist_dataset(self, session_id: str, name: str) -> str | None:
        return self.__operate("persist", session_id, name)

    def set_project(self, name: str) -> str:
        return self.__operate("set_project", name)

    def clear_project(self) -> str:
        return self.__operate("clear_project")

    def __getattr__(self, name):
        raise AttributeError(f"WorkspaceProxy does not expose '{name}'")

    @property
    def _datasets(self):
        return self.__operate("datasets_view")

    @property
    def _metadata(self):
        return self.__operate("metadata_view")

    @property
    def active_project(self) -> Optional[str]:
        return self.__operate("active_project")


# 全局 facade；无 AgentContext 时使用默认工作空间，保持旧测试和 CLI 兼容。
del _create_workspace_proxy_operation
_install_context_workspace_binding(
    _bind_workspace_store,
    WorkspaceProxy,
    _workspace_operation,
)
import data_agent.agent.context as _context_module
delattr(_context_module, "_install_context_workspace_binding")
del _context_module, _install_context_workspace_binding
workspace = WorkspaceProxy()



def _read_persisted_snapshot(session_id, name, *, sessions_root=None):
    """One disk snapshot reader for restoration and post-restart identity checks."""
    from data_agent.config import get_config
    try:
        validate_dataset_alias(name)
        validate_dataset_alias(session_id)
        from data_agent.migration import read_session_migration_status
        if read_session_migration_status(session_id).get("mode") == "read_only_missing_original":
            return None
        sessions = Path(sessions_root).resolve() if sessions_root is not None else get_config().sessions_resolved.resolve()
        root = (sessions / session_id).resolve()
        data = (root / "data").resolve()
        meta_path = (root / "workspace_meta.json").resolve()
        if not root.is_relative_to(sessions) or not data.is_relative_to(root) or not meta_path.is_relative_to(root):
            return None
        from .workspace_metadata import workspace_metadata_datasets
        meta = workspace_metadata_datasets(json.loads(meta_path.read_text(encoding="utf-8")))
        info = meta.get(name)
        if not isinstance(info, dict) or not isinstance(info.get("data_identity"), dict) or not info["data_identity"]:
            return None
        for suffix,read in (('.parquet',pd.read_parquet),('.pkl',pd.read_pickle)):
            path=(data/(name+suffix)).resolve()
            if not path.is_relative_to(data):return None
            if not path.exists():continue
            try:frame=read(path)
            except (ImportError,OSError,ValueError,TypeError):continue
            if Workspace._frame_fingerprint(frame)==info['data_identity'].get('fingerprint'):
                return info,frame
        return None
    except (OSError, ValueError, TypeError, KeyError):
        return None


def persisted_receipt_identity_matches(session_id, name, identity, *, sessions_root=None):
    """Read-only identity equality for a Workbench request after server restart."""
    snapshot = _read_persisted_snapshot(session_id, name, sessions_root=sessions_root)
    return bool(snapshot is not None and identity and snapshot[0]["data_identity"] == identity)
