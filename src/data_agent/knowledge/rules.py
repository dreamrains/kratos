"""只读规则材料（project_rules.md）；不由 Agent 写入或晋升。"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from data_agent.config import get_config


def statistical_conventions(layers):
    """Finite read-only configuration from the actual ordered rule layers.

    An explicitly malformed override removes this numeric convention; it
    never revives a lower layer or silently substitutes the default.
    Free rules remain in the original prompt, outside this finite key reader.
    """
    from copy import deepcopy
    from decimal import Decimal, InvalidOperation
    conventions={}
    for layer in layers:
        offset=0
        for line in layer['text'].splitlines(keepends=True):
            literal=line.rstrip('\r\n');entry=literal.strip()
            key,separator,value=entry[2:].partition(':') if entry.startswith('- ') else ('','','')
            if separator and key.strip()=='significance_alpha':
                conventions.pop('project_alpha',None)
                try:
                    alpha=Decimal(value.strip())
                    if alpha.is_finite() and 0<=alpha<=1:
                        conventions['project_alpha']={'kind':'project_rule','value':float(alpha),'unit':'alpha',
                            'source':deepcopy(layer),'source_span':{'start':offset,'end':offset+len(literal)},
                            'authority':'project_statistical_convention_only'}
                except InvalidOperation:pass
            offset+=len(line)
    return conventions


class ProjectRules:
    """管理 project_rules.md 项目规则文件，支持全局 + 对象 + 会话三层。"""

    def __init__(self, path: Optional[Path] = None):
        cfg = get_config()
        self.path = path or cfg.knowledge_dir / "project_rules.md"
        self._content: str = ""
        self._loaded: bool = False

    def load(self) -> str:
        """加载规则文件内容。"""
        if self.path.exists():
            content = self.path.read_bytes().decode("utf-8")
        else:
            content = self._default_rules()
        self._content = content
        self._loaded = True
        return self._content

    @property
    def content(self) -> str:
        if not self._loaded:
            self.load()
        return self._content

    # ── 三层合并 ──────────────────────────────────────────

    def get_rules_for_prompt(
        self,
        object_name: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> str:
        """返回注入系统提示词的规则，支持三层合并。"""
        return self.prompt_snapshot(object_name=object_name,session_id=session_id)['prompt']

    def prompt_snapshot(self, object_name=None, session_id=None):
        """Freeze exactly the layers used for this prompt, not a later reload."""
        from data_agent.agent.publication.contracts import digest,encode
        layers=[{'scope':'global','source':str(self.path),'text':self.content}]
        if object_name:
            value=self._load_object_rules(object_name)
            if value:layers.append({'scope':'object','source':str(self._object_knowledge_path(object_name)),'text':value})
        if session_id:
            value=self._load_session_rules(session_id)
            if value:layers.append({'scope':'session','source':str(self._session_knowledge_path(session_id)),'text':value})
        for layer in layers:layer['sha256']=digest(layer['text'])
        content='\n---\n'.join(p['text'] for p in layers if p['text'].strip())
        prompt=f'<project_rules>\n{content}\n</project_rules>' if content.strip() else '(无项目规则)'
        return {'prompt':prompt,'layers':layers,'sha256':digest(encode(layers))}

    # ── 会话层读写 ─────────────────────────────────────────

    def _session_knowledge_path(self, session_id: str) -> Path:
        from data_agent.session.history import session_knowledge_dir
        return session_knowledge_dir(session_id) / "project_rules.md"

    def _load_session_rules(self, session_id: str) -> str:
        path = self._session_knowledge_path(session_id)
        if path.exists():
            text = path.read_bytes().decode("utf-8").strip()
            if text:
                return text
        return ""

    # ── 对象层读写 ─────────────────────────────────────────

    def _object_knowledge_path(self, object_name: str) -> Path:
        cfg = get_config()
        return cfg.projects_dir / object_name / "knowledge" / "project_rules.md"

    def _load_object_rules(self, object_name: str) -> str:
        path = self._object_knowledge_path(object_name)
        if path.exists():
            text = path.read_bytes().decode("utf-8").strip()
            if text:
                return text
        return ""

    # ── 知识提升与迁移 ─────────────────────────────────────

    def _default_rules(self) -> str:
        return """# 项目规则

## 数据字典
<!-- 在此定义字段的业务含义、取值范围、单位、特殊值 -->

## 分析规范
- significance_alpha: 0.05
- 相关性方法偏好: pearson
- 输出风格: 结论 + 方法说明

## 业务逻辑规则
<!-- 在此定义业务约束，如"订单状态为 REFUND 的行必须排除" -->

## 安全规则
<!-- 在此定义需脱敏的列名或模式 -->
"""


# ── 模块级单例 ────────────────────────────────────────────

_project_rules: Optional[ProjectRules] = None


def get_project_rules() -> ProjectRules:
    global _project_rules
    if _project_rules is None or _project_rules.path != get_config().knowledge_dir / 'project_rules.md':
        _project_rules = ProjectRules()
    return _project_rules
