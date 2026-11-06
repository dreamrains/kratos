"""用户交互工具：ask_user_question。参考 Claude Code 的 AskUserQuestion 设计。

支持模式：
- 单问题模式：question + options
- 多问题模式：questions JSON 数组（1-4 个问题，顺序提问）
"""

from __future__ import annotations

import json
from typing import Optional

from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from data_agent.tools.registry import registry

console = Console()

# ── 交互式工具禁用超时（等待用户输入可能很长）───────────────
registry.set_timeout("ask_user_question", 0)


# ── 输入函数 ──────────────────────────────────────────────

def _robust_input(prompt_text: str = "", default: str = "") -> str:
    """获取用户输入，确保文字可见。prompt_toolkit 优先，fallback 到 input()。

    Args:
        prompt_text: 提示符文本
        default: 空输入时的默认返回值

    Returns:
        用户输入的文本（已 strip），空输入返回 default。
    """
    # 尝试 prompt_toolkit（文字着色、更好的终端兼容性）
    try:
        from prompt_toolkit import prompt as pt_prompt
        from prompt_toolkit.formatted_text import FormattedText
        from prompt_toolkit.styles import Style

        style = Style.from_dict({
            "": "#00ffff bold",
            "prompt": "#00ffff bold",
        })

        result = pt_prompt(
            FormattedText([("class:prompt", prompt_text)]),
            style=style,
            multiline=False,
        )
        return result.strip() or default
    except Exception:
        pass

    # fallback: 内置 input()
    try:
        import sys
        if sys.platform == "win32":
            import os
            os.system("")  # Windows: 启用 ANSI 转义序列
        result = input(prompt_text)
        return result.strip() or default
    except (EOFError, KeyboardInterrupt):
        raise


# ── Web 模式检测 ─────────────────────────────────────────

def _check_web_mode() -> bool:
    """检测是否处于 Web/suspension 模式。"""
    try:
        from data_agent.agent.loop import get_interaction_mode
        return get_interaction_mode() == "web"
    except ImportError:
        return False


# ── 单问题交互 ───────────────────────────────────────────

def _display_question(
    question_text: str,
    options: list[dict],
    preview: str = "",
    question_num: Optional[int] = None,
    total_questions: Optional[int] = None,
) -> None:
    """渲染一个问题的可视化展示。"""
    # 问题标题
    prefix = ""
    if question_num is not None and total_questions is not None and total_questions > 1:
        prefix = f"[{question_num}/{total_questions}] "

    header = Text()
    header.append("? ", style="bold yellow")
    header.append(f"{prefix}{question_text}", style="bold")
    console.print(Panel(header, border_style="yellow", padding=(0, 1)))

    # 预览内容
    if preview:
        console.print()
        console.print(Panel(preview, title="Preview", border_style="dim", padding=(0, 1)))

    # 选项列表
    if options:
        console.print()
        for i, opt in enumerate(options):
            label = opt.get("label", str(opt)) if isinstance(opt, dict) else str(opt)
            desc = opt.get("description", "") if isinstance(opt, dict) else ""

            line = Text()
            line.append(f"  {i + 1}. ", style="bold cyan")
            line.append(label, style="bold green")
            if desc:
                line.append(f"  — {desc}", style="dim")
            console.print(line)


def _get_input_hint(options: list[dict], multi_select: bool) -> str:
    """根据选项和模式返回输入提示文本。"""
    if multi_select and options:
        return "输入编号（逗号分隔），或直接输入回答。Enter 跳过"
    elif options:
        return "输入编号选择，或直接输入回答。Enter 跳过"
    else:
        return "请输入您的回答。Enter 跳过"


def _process_answer(answer: str, options: list[dict], multi_select: bool) -> dict:
    """处理用户回答，返回结构化结果。"""
    # 跳过
    if not answer or answer.lower() in ("skip", "跳过"):
        return {"answer": "skipped", "selected_option": None, "is_free_input": False}

    # 取消
    if answer.lower() in ("cancel", "cancelled", "取消", "q", "quit"):
        return {"answer": "cancelled", "selected_option": None, "is_free_input": False}

    # 多选模式
    if multi_select and options:
        parts = [p.strip() for p in answer.split(",")]
        selected_indices = []
        free_answers = []
        answer_values = []
        display_answers = []

        for part in parts:
            if part.isdigit():
                idx = int(part) - 1
                if 0 <= idx < len(options):
                    selected_indices.append(idx)
                    option = options[idx]
                    label = option.get("label", str(option)) if isinstance(option, dict) else str(option)
                    answer_values.append(str(option.get("value") or label) if isinstance(option, dict) else label)
                    display_answers.append(label)
                else:
                    free_answers.append(part)
                    answer_values.append(part)
                    display_answers.append(part)
            else:
                free_answers.append(part)
                answer_values.append(part)
                display_answers.append(part)

        if selected_indices:
            selected_labels = []
            selected_items = []
            for idx in selected_indices:
                sel = options[idx]
                label = sel.get("label", str(sel)) if isinstance(sel, dict) else str(sel)
                selected_labels.append(label)
                selected_items.append(sel)
                console.print(f"  [green]✓ {label}[/green]")

            return {
                "answer": ", ".join(display_answers),
                "answer_values": answer_values,
                "selected_options": selected_items,
                "is_free_input": bool(free_answers),
                "multi_select": True,
            }

        if free_answers:
            joined = ", ".join(free_answers)
            console.print(f"  [green]→ {joined}[/green]")
            return {
                "answer": joined,
                "selected_option": None,
                "is_free_input": True,
                "multi_select": True,
            }

    # 单选模式：数字匹配选项
    if options and answer.isdigit():
        idx = int(answer) - 1
        if 0 <= idx < len(options):
            selected = options[idx]
            label = selected.get("label", str(selected)) if isinstance(selected, dict) else str(selected)
            console.print(f"  [green]✓ {label}[/green]")
            return {
                "answer": label,
                "selected_option": selected,
                "is_free_input": False,
            }

    # 自由输入
    console.print(f"  [green]→ {answer}[/green]")
    return {
        "answer": answer,
        "selected_option": None,
        "is_free_input": True,
    }


def _ask_single(
    question_text: str,
    options: list[dict],
    multi_select: bool = False,
    preview: str = "",
    question_num: Optional[int] = None,
    total_questions: Optional[int] = None,
) -> dict:
    """交互式提问单个问题并获取回答。

    Returns:
        dict with keys: answer, selected_option/selected_options, is_free_input, multi_select
    """
    console.print()
    _display_question(question_text, options, preview, question_num, total_questions)

    # 输入提示区
    hint = _get_input_hint(options, multi_select)
    console.print()
    console.print(Panel(
        f"[dim]{hint}[/dim]",
        border_style="dim cyan",
        padding=(0, 1),
    ))

    # 获取输入
    try:
        answer = _robust_input("  >> ")
    except (EOFError, KeyboardInterrupt):
        console.print("  [dim]已取消[/dim]")
        return {"answer": "cancelled", "selected_option": None, "is_free_input": False}

    return _process_answer(answer, options, multi_select)


# ── 多问题交互 ───────────────────────────────────────────

def _ask_multiple(questions: list[dict]) -> dict:
    """依次提出多个问题，收集所有回答。

    Args:
        questions: [{"question": "...", "options": [...], "multi_select": false, "preview": ""}]

    Returns:
        {"answers": [...], "count": N}
    """
    total = len(questions)
    answers = []

    # 总览
    console.print()
    overview = Text()
    overview.append(f"📋 共 {total} 个问题需要确认", style="bold cyan")
    console.print(Panel(overview, border_style="cyan", padding=(0, 1)))

    for i, q in enumerate(questions):
        q_text = q.get("question", "")
        q_options = q.get("options", [])
        q_multi = q.get("multi_select", False)
        q_preview = q.get("preview", "")

        result = _ask_single(
            question_text=q_text,
            options=q_options,
            multi_select=q_multi,
            preview=q_preview,
            question_num=i + 1,
            total_questions=total,
        )
        answers.append({
            "question_id": q.get("question_id", ""),
            "question": q_text,
            **result,
        })

    # 汇总
    console.print()
    summary_parts = []
    for i, ans in enumerate(answers):
        summary_parts.append(f"  Q{i + 1}: {ans.get('answer', 'skipped')}")
    summary_text = "\n".join(summary_parts)
    console.print(Panel(
        f"[bold]提交的回答：[/]\n{summary_text}",
        border_style="green",
        padding=(0, 1),
    ))

    return {
        "answers": answers,
        "count": total,
    }


# ── 工具注册 ─────────────────────────────────────────────

from data_agent.agent.publication.requirements import necessary_scope_schema, scope_amendment_schema
from data_agent.agent.confirmation.runtime import measurement_mapping_schema

@registry.register(
    name="ask_user_question",
    description=(
        "在分析关键节点向用户提问，获取确认或选择。"
        "必须使用的场景：(1) 影响分析准确度的歧义（指标名、时间范围、数据含义）"
        "(2) LLM 无法判断正确性（数据异常是业务正常还是错误、分析结果与预期不符）"
        "(3) 无法理解的内容（业务术语、特殊字段含义、非标准数据格式）。"
        "支持单问题（question + options）和多问题（questions JSON 数组）两种模式。"
        "\n\n单问题模式：question='分析方向？', options=[{\"label\": \"A. 趋势\", \"description\": \"...\"}, ...]"
        "\n多问题模式（需同时确认多个参数时使用）："
        "questions='[{\"question\": \"时间范围？\", \"options\": [{\"label\": \"全部\", \"description\": \"...\"}, {\"label\": \"近30天\", \"description\": \"...\"}]}, "
        "{\"question\": \"关注指标？\", \"options\": [{\"label\": \"收入\", \"description\": \"...\"}, {\"label\": \"留存\", \"description\": \"...\"}], \"multi_select\": true}]'"
    ),
    parameters={
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": "要问的问题（单问题模式使用）",
            },
            "options": {
                "type": "array",
                "description": "预置选项列表，2-4 个。单问题模式使用。",
                "items": {
                    "type": "object",
                    "properties": {
                        "label": {"type": "string", "description": "选项标签"},
                        "description": {"type": "string", "description": "选项说明"},
                        "value": {"type": "string", "description": "稳定选项值；若指定，需与用户可见说明一致，回答后按此值记录"},
                    },
                    "required": ["label"],
                },
            },
            "multi_select": {
                "type": "boolean",
                "description": "是否允许多选（默认 false）。单问题模式使用。",
            },
            "preview": {
                "type": "string",
                "description": "选项的补充预览内容（可选），帮助用户对比选项差异",
            },
            "questions": {
                "type": "string",
                "description": (
                    "多问题模式：有效 JSON 数组，1—4 个问题；非法或超限时明确拒绝，不截断或退回单问题。"
                    '格式: [{"question": "...", "options": [{"label": "...", "description": "..."}], '
                    '"multi_select": false}]'
                    "。每题可提供 confirmation_type；宿主逐题裁决与复用，只在同一张卡展示未决题。"
                    "。提供 questions 时忽略 question/options/multi_select 参数。"
                ),
            },
            "confirmation_type": {
                "type": "string",
                "description": "结构化确认类型：scope_confirmation/data_requirement_confirmation/method_confirmation/data_quality_confirmation/follow_up_choice",
            },
            "blocking_reason": {
                "type": "string",
                "description": "为什么需要用户确认；用于 CLI/Web 展示和分析状态记录。",
            },
            "state_updates": {
                "type": "string",
                "description": "用户回答后要合并到 AnalysisSessionState 的 JSON 对象。",
            },
            "related_task_id": {
                "type": "integer",
                "description": "关联的 task id，可选。",
            },
            "related_spec_id": {
                "type": "string",
                "description": "关联的 AnalysisSpec id，可选。",
            },
            "reuse_decision_id": {
                "type": "string",
                "description": "同一业务决定换显示文案时，引用当前历史中原确认ID；原多题卡须引用该题question_id。宿主核验当前对象、版本、原权限及原问题/选项；仍只复用原题原回答，不能变更其含义。不能核定时继续询问，勿猜ID。",
            },
            "measurement_mapping": {
                "anyOf": [measurement_mapping_schema(), {"type":"string"}],
                "description": (
                    "仅当用户的业务指标与当前数据列或尺度关系确有歧义且影响回答时使用。"
                    "直接给结构对象，不必在参数内重新编码JSON文本；原JSON文本输入仍经同一严格宿主入口。exact_span 为用户原文逐字片段，dataset 为当前数据集，"
                    "column 为数值列；序列另给 x_column、x_start、x_end。"
                    "source_message_ref 可指定规范原消息 ID；省略时只绑定当前原用户消息，不搜索相似历史。"
                    "账面净收益口径另给 cost_scopes（1–4 组，每组1–2个真实数值成本列）；宿主生成明确减法公式选项。"
                    "宿主校验原文、列、范围及版本并生成业务选项；模型不得代替用户回答。"
                ),
            },
            "necessary_scope": {
                "anyOf":[necessary_scope_schema(),scope_amendment_schema(),{"type":"string"}],
                "description":("仅在确需证明提前问题与原请求必要范围的关系、且没有有效确认时提供的JSON提议。"
                    "保留原文已明确的全部结果和窗口。用户给出的条件行动规则可以按其原条件交付；未观测的未来条件不是本轮应先计算的结果。"
                    "results为完整必要结果，每项含本次request_source提供的source_ref、用户可读meaning、原BusinessSpec scope；"
                    "直接给结构对象，不必在参数内重新编码JSON文本；原JSON文本输入仍经同一严格宿主入口。results[i].scope、choices[i].results[j].scope、replaces.scope，以及具名修改的before与after[i].scope都必须是JSON对象，不能是自然语言字符串。"
                    "scope只用原字段datasets、metrics、quantity、parameters，并非四项全必填；datasets/metrics给出时为非空且不重复的名称字符串数组，最多16项。"
                    "quantity可省略，给出时须同时给datasets，值限原枚举value/rows/count/sum/mean/std/min/max/25%/50%/75%/missing_count/missing_pct/unique_values/top_values/difference/relative_change/ratio_of_sums/calendar_days。"
                    "parameters为原业务参数JSON对象，不是口径散文或工具参数；仅按原需求和现有schema使用period_a/period_b/start_date/end_date/filters/window_days/x_start/x_end/comparison_formulas/source_unit_columns/formula_unit_columns及其原约束。"
                    "不含quantity的最小对象形状示意为{\"datasets\":[\"<本次真实数据集名>\"]}；这是结构占位示意，不可照填占位值、删减原必要结果/限制或视为已获权限。"
                    "explicit_limit_refs为原明确限制的source_ref列表。不得填工具、步骤、产品或已确认标志。"
                    "若原业务范围确有多个待选值，可改给choices列表；每项含稳定value、用户可读label以及该选择的完整results/explicit_limit_refs，用户在同一原卡选择并确认该完整范围。"
                    "原请求允许多选时可在该提议中给multi_select=true，所选项合起来构成完整范围；修订、未选项及任意文字不授权。"
                    "原未完整确认的旧原问仅具名修改时，可给独立JSON：schema=necessary_scope_amendment.v1，amendments每项含本次original_request_slots的original_ref、本次source_ref、typed before及after数组（meaning/scope），并给explicit_limit_refs。仅修改同来源/度量/数量的范围，不确认旧整段原问；原真实已确认项仍用原confirmation_id更替。"
                    "宿主核原文/原业务/权限版本，以原确认卡请用户确认一次；提议本身不授权，不默认每请求确认。"),
            },
            "upload_object_binding": {
                "type": "string",
                "description": (
                    "仅在本轮真实附件的替换对象有歧义时提供JSON提议。"
                    "source_ref须为本次request_source公开引用；relations为数组，每项仅含"
                    "本轮current_uploads中的upload_id、relation='replace'和候选旧对象名candidates数组。"
                    "宿主核真实票据、对象和权限后生成一次对象卡，只记录用户真实选择；"
                    "不代替load/reload/replace许可、公式确认或必要范围。"
                    "不填SHA、版本、已选标志或状态动作，不与其他问答参数混用；明确同对象关系沿原事务，无须另问。"
                ),
            },
        },
        "required": [],
    },
)
def ask_user_question(
    question: str = "",
    options: list | str = "",
    multi_select: bool = False,
    preview: str = "",
    questions: str = "",
    confirmation_type: str = "",
    blocking_reason: str = "",
    state_updates: str = "",
    related_task_id: int = 0,
    related_spec_id: str = "",
    measurement_mapping: dict | str = "",
    reuse_decision_id: str = "",
    necessary_scope: dict | str = "",
    upload_object_binding: str = "",
) -> str:
    """向用户展示问题并获取回答。支持单问题和多问题模式。"""

    from data_agent.agent.loop import UserConfirmationRequired
    from data_agent.agent.publication.contracts import ContractError

    if upload_object_binding and any((question, options, multi_select, preview, questions,
            confirmation_type, blocking_reason, state_updates, related_task_id, related_spec_id,
            measurement_mapping, reuse_decision_id, necessary_scope)):
        raise ContractError('upload_object_binding', '附件对象提议须独立提供，由宿主构造原卡与选项。',
            path=['upload_object_binding'], fault_scope='call', recoverability='correct_proposal')

    # ── 多问题模式 ──
    if questions:
        try:
            parsed_questions = json.loads(questions)
        except (TypeError, json.JSONDecodeError):
            raise ContractError('invalid_tool_arguments','questions 必须是有效 JSON 数组，包含 1—4 个问题。',
                path=['questions'],fault_scope='call',recoverability='correct_proposal') from None

        if not isinstance(parsed_questions, list) or not 1 <= len(parsed_questions) <= 4:
            raise ContractError('invalid_tool_arguments','questions 必须是有效 JSON 数组，包含 1—4 个问题。',
                path=['questions'],fault_scope='call',recoverability='correct_proposal')
        for index, item in enumerate(parsed_questions):
            if (not isinstance(item, dict)
                    or not isinstance(item.get("question"), str)
                    or not item["question"].strip()):
                raise ContractError('invalid_tool_arguments',f'questions[{index}].question 必须是非空文本。',
                    path=['questions',index,'question'],fault_scope='call',recoverability='correct_proposal')

        # 先完整核验本批，保留原顺序与选项，再进入原确认流程。
        combined_q = "; ".join(q["question"] for q in parsed_questions)
        raise UserConfirmationRequired(
            question=combined_q,
            options=[],
            context=json.dumps(parsed_questions, ensure_ascii=False),
            confirmation_type=confirmation_type,
            blocking_reason=blocking_reason,
            state_updates=state_updates,
            related_task_id=related_task_id,
            related_spec_id=related_spec_id,
            measurement_mapping=measurement_mapping,
            reuse_decision_id=reuse_decision_id,
            necessary_scope=necessary_scope,
            upload_object_binding=upload_object_binding,
        )

    # ── 解析单问题选项 ──
    parsed_options = []
    if options:
        if isinstance(options, list):
            parsed_options = [
                opt if isinstance(opt, dict) else {"label": str(opt), "description": ""}
                for opt in options
            ]
        else:
            try:
                parsed_options = json.loads(options)
            except json.JSONDecodeError:
                parsed_options = [{"label": opt.strip(), "description": ""} for opt in options.split(",")]

    # 统一使用 suspension 模式（CLI 和 Web）
    raise UserConfirmationRequired(
        question=question,
        options=parsed_options,
        context="",
        multi_select=multi_select,
        confirmation_type=confirmation_type,
        blocking_reason=blocking_reason,
        state_updates=state_updates,
        related_task_id=related_task_id,
        related_spec_id=related_spec_id,
        measurement_mapping=measurement_mapping,
        reuse_decision_id=reuse_decision_id,
        necessary_scope=necessary_scope,
        upload_object_binding=upload_object_binding,
    )
