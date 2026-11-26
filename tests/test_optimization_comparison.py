"""Retained original inputs and cost observations; current owner components.

对比维度：
1. 上下文膨胀：load_data 产生的上下文字符数（P3前后）
2. 工具输出压缩：_compact_tool_output 截断效果
3. micro_compact 智能预览质量（P3-5c）
4. 用户要求提取与持久化（P1-1）
5. 用户要求在 system prompt 中的注入（P1-2）
6. compact_history 保留用户要求（P1-3）
7. workspace 数据丢失场景（旧会话的 bug）

测试方法：
- 使用真实数据文件进行工具级测试（不依赖 LLM API）
- 历史字符估算仅作观测，不授整链性能资格或新SLO
- 当前组件使用真实请求／C14／派发；同原问完整分析另有验证
- 自动profile／通用task已按批准范围退出，原件和原指标不删
"""

from __future__ import annotations
from tests.support.publication_runtime import _NativeProductModel

import json
import time
from pathlib import Path

import pandas as pd
import pytest

from tests.support.publication_inputs import load_original_text as _load_original, load_original_input, persist_original_data, read_original_frame
from tests.support.publication_runtime import native_operation_request, native_method_call, native_tool_receipt, native_method_result


from tests.support.real_data_manifest import (
    REFERENCE_DATA_DIR,
    reference_data_path,
)


# === 真实数据文件路径 ===
TEST_DATA_DIR = REFERENCE_DATA_DIR


# 旧会话使用的文件
CARD_PAYMENT = reference_data_path("savings_card_user_payments")
VOUCHER_DETAIL = reference_data_path("savings_card_vouchers")
BEFORE_AFTER = reference_data_path("savings_card_before_after")
CARD_ORDER = reference_data_path("savings_card_orders")

# 备用测试数据
ECARD_FLOW = reference_data_path("savings_card_user_payments")
ECARD_ORDER = reference_data_path("savings_card_orders")

# 旧会话中用户的完整提示词
ORIGINAL_PROMPT = (
    "请加载并预览以下数据文件：\n\n"
    "1. `省钱卡0201到0510购卡用户付费数据.xlsx`\n"
    "2. `省钱卡代金券明细订单.xlsx`\n"
    "3. `省钱卡购卡前后订单.xlsx`\n"
    "4. `省钱卡订单.xlsx`\n\n"
    "### 分析背景\n\n"
    "- 这是一个游戏平台的省钱卡功能的用户付费及相关数据，省钱卡的功能为购卡以后，每天有一笔订单付费后可以获得返利。\n\n"
    "### 分析目标\n\n"
    "- 通过数据分析省钱卡功能对用户付费行为的影响。\n\n"
    "## 分析说明\n\n"
    "### 一、需要分析的指标\n\n"
    "1. 省钱卡的最终收益\n"
    "2. 省钱卡复购率\n"
    "3. 省钱卡购买偏好\n"
    "4. 付费频次\n"
    "5. 付费ARPU\n"
    "6. 人均付费金额\n"
    "7. 日均付费金额\n"
    "8. 单次付费金额\n"
    "9. 付费金额区间分布\n\n"
    "### 二、我想要了解的分析内容\n\n"
    "1. 确认连续付费的行为是否因省钱卡刺激而有提升\n"
    "2. 除了我提供的分析指标与内容，说明基于目标还有哪些方向、维度值得关注与分析\n\n"
    "### 三、分析要求\n\n"
    "1. 需要详细说明关键指标、结论的计算方式方法与流程，以便我验证与对其他人说明\n"
    "2. 除了我提供的需要分析的内容与指标外，你还可以自己补充其他觉得需要补充的内容，帮助这次分析更加专业且具有帮助"
)

# 旧会话指标（用于对比）
OLD_SESSION_METRICS = {
    "total_messages": 104,
    "total_context_chars": 101_488,
    "total_tool_messages": 60,
    "tool_avg_size_chars": 200,
    "data_loss_events": 4,  # msg 40-43
    "chart_errors": 2,  # msg 96-97
}


# ============================================================
# 一、上下文膨胀对比（P3-5a: load_data 阶段化输出）
# ============================================================

class TestContextBloating:
    """对比 P3 前后 load_data 产生的上下文大小。"""

    @pytest.fixture
    def clean_ctx(self,tmp_path):
        from data_agent import config
        from data_agent.config import AgentConfig
        from data_agent.agent.loop import AgentLoop
        from data_agent.agent.context import use_agent_context
        from data_agent.tools import discover_tools
        old_cfg=config._config
        config._config=AgentConfig(PROJECT_DIR=tmp_path/'project',SESSIONS_DIR=tmp_path/'sessions')
        try:
            discover_tools()
            loop=AgentLoop(client=object(), auxiliary_llm_client=_NativeProductModel('',None,None,{},[],authorization_permissions=('create_chart', 'describe_dataset', 'interpret_dataset', 'load_data', 'quick_profile', 'record_evidence_record', 'transform_data')),session_id='opt_test')
            with use_agent_context(loop.context):
                yield loop
        finally:
            config._config=old_cfg

    def test_load_data_output_size_reduction(self,clean_ctx,tmp_path):
        """Observe the original flow file; identity proofs are not a new size gate."""
        if not all(path.is_file() for path in (ECARD_FLOW,)):
            pytest.skip('缺必要原件：'+', '.join(path.name for path in (ECARD_FLOW,) if not path.is_file())+'；不计通过')
        loop=clean_ctx;raw=_load_original(loop,str(ECARD_FLOW),name='flow_test');payload=json.loads(raw)
        assert payload['status']=='loaded' and payload['data_identity']
        assert '[profile]' not in raw and '[insights]' not in raw
        assert [r['tool_name'] for r in loop.context.analysis_state.tool_receipts]==['load_data']
        (tmp_path/'load-output-cost.json').write_text(json.dumps({'scope':'guarded component return only; not SDK or natural-model acceptance',
            'actual_chars':len(raw),'legacy_reference_chars':5000,'observed_below_legacy_reference':len(raw)<5000,
            'full_result_ref':loop.context.analysis_state.tool_receipts[-1]['detail_ref']},ensure_ascii=False),encoding='utf-8')

    def test_load_data_summary_contains_key_info(self, clean_ctx):
        """阶段化摘要应保留关键信息：行数、列数、字段名。"""
        loop = clean_ctx
        if not all(path.is_file() for path in (ECARD_ORDER,)):
            pytest.skip('缺必要原件：'+', '.join(path.name for path in (ECARD_ORDER,) if not path.is_file())+'；不计通过')


        result = _load_original(loop, str(ECARD_ORDER), name="order_test")

        # 应包含基本信息
        assert "省钱卡订单" in result or "已加载" in result
        assert "行" in result or "rows" in result.lower()

    def test_load_data_detail_file_persisted(self, tmp_path, clean_ctx,monkeypatch):
        """Observe actual full-result writes, then follow the real receipt reference."""
        if not all(path.is_file() for path in (ECARD_FLOW,)):
            pytest.skip('缺必要原件：'+', '.join(path.name for path in (ECARD_FLOW,) if not path.is_file())+'；不计通过')
        loop=clean_ctx
        import hashlib
        from data_agent.tools import _utils as owner
        from data_agent.config import get_config
        original=owner.persist_detail;writes=[]
        def observe(session_id,key,data):
            path=original(session_id,key,data)
            writes.append({'path':path.resolve(),'raw':path.read_bytes(),'data':json.loads(json.dumps(data,ensure_ascii=False,default=str))})
            return path
        monkeypatch.setattr(owner,'persist_detail',observe)
        rid,result=load_original_input(loop,ECARD_FLOW,'persist_test')
        assert rid and result['status']=='loaded'
        receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
        reference=receipt['detail_ref'];path=get_config().sessions_resolved/loop.session_id/reference['path']
        raw=path.read_bytes();actual=json.loads(raw)
        observed=[w for w in writes if w['path']==path.resolve()]
        assert len(observed)==1 and observed[0]['raw']==raw and observed[0]['data']==actual==result
        assert reference['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
        assert actual['source_writes']['persist_test']==actual['data_identity']
        assert len(read_original_frame(loop,'persist_test'))>0
        assert '[detail_file]' not in result['message'] and '[profile]' not in result['message']

    def test_load_4_datasets_context_growth(self, clean_ctx, tmp_path):
        """Keep four real loads and complete proofs; observe cost without a hard SLO."""
        loop = clean_ctx
        if not all(path.is_file() for path in (BEFORE_AFTER,CARD_ORDER,CARD_PAYMENT,VOUCHER_DETAIL,)):
            pytest.skip('缺必要原件：'+', '.join(path.name for path in (BEFORE_AFTER,CARD_ORDER,CARD_PAYMENT,VOUCHER_DETAIL,) if not path.is_file())+'；不计通过')

        import hashlib


        datasets = [
            (str(CARD_PAYMENT), "购卡用户付费数据"),
            (str(VOUCHER_DETAIL), "代金券明细订单"),
            (str(BEFORE_AFTER), "购卡前后订单"),
            (str(CARD_ORDER), "省钱卡订单"),
        ]

        total_output_chars = 0
        original_outputs = []
        for path, name in datasets:
            wall, cpu = time.perf_counter(), time.process_time()
            result = _load_original(loop, path, name=name)
            elapsed, cpu_elapsed = time.perf_counter()-wall, time.process_time()-cpu
            assert "Error" not in result, f"加载 {name} 失败: {result[:200]}"
            total_output_chars += len(result)
            payload = json.loads(result)
            assert payload['status'] == 'loaded' and payload['dataset'] == name
            assert payload['data_identity'] == clean_ctx.context.workspace._publication_data_identity(name)
            assert payload['raw_identity'] == clean_ctx.context.workspace._publication_data_identity(payload['raw_dataset'])
            assert payload['data_identity']['parent_version_ids'] == [payload['raw_identity']['version_id']]
            assert payload['source_writes'][name] == payload['data_identity']
            assert payload['source_writes'][payload['raw_dataset']] == payload['raw_identity']
            frame = read_original_frame(loop,name)
            assert frame is not None
            message = payload.get('message', '')
            assert isinstance(message, str)
            proof = {key: value for key, value in payload.items() if key != 'message'}
            input_raw = Path(path).read_bytes()
            input_sha = 'sha256:' + hashlib.sha256(input_raw).hexdigest()
            source_id = 'sha256:' + hashlib.sha256(str(Path(path).resolve()).encode()).hexdigest()
            assert any(origin.get('file_sha256') == input_sha and origin.get('source_id') == source_id
                       for origin in payload['raw_identity']['source_origins'])
            output_raw = result.encode('utf-8')
            original_outputs.append({'name': name, 'input_path': str(Path(path).resolve()),
                'input_bytes': len(input_raw), 'input_sha256': input_sha,
                'raw_result': result, 'raw_chars': len(result), 'raw_bytes': len(output_raw),
                'raw_sha256': 'sha256:' + hashlib.sha256(output_raw).hexdigest(),
                'native_payload': payload, 'actual_shape': list(frame.shape),
                'message': message, 'message_chars': len(message), 'proof_envelope': proof,
                'proof_envelope_chars': len(result)-len(message),
                'proof_envelope_serialized_chars': len(json.dumps(proof, ensure_ascii=False)),
                'wall_seconds': elapsed, 'cpu_seconds': cpu_elapsed})
        assert len(original_outputs) == 4
        assert total_output_chars == sum(row['raw_chars'] for row in original_outputs)
        observation = {'schema': 'test_cost_observation.v1',
            'scope': 'guarded request/C14/load/receipt component; not Provider-context, natural acceptance or a new SLO',
            'policy': 'C24 performance is observed and does not block acceptance or any phase; original call/time budgets remain',
            'legacy_raw_character_reference': 10000,
            'observed_below_legacy_reference': total_output_chars < 10000,
            'total_raw_chars': total_output_chars,
            'total_message_chars': sum(row['message_chars'] for row in original_outputs),
            'total_proof_envelope_chars': sum(row['proof_envelope_chars'] for row in original_outputs),
            'outputs': original_outputs}
        (tmp_path/'load4-original-context-observations.json').write_text(
            json.dumps(observation, ensure_ascii=False, indent=2), encoding='utf-8')

    def test_load_data_output_not_json_bomb(self,clean_ctx):
        """Load keeps exact identity without inlining an unrequested full profile."""
        if not all(path.is_file() for path in (ECARD_FLOW,)):
            pytest.skip('缺必要原件：'+', '.join(path.name for path in (ECARD_FLOW,) if not path.is_file())+'；不计通过')
        loop=clean_ctx;payload=json.loads(_load_original(loop,str(ECARD_FLOW),name='json_test'))
        assert payload['status']=='loaded' and payload['data_identity'] and payload['raw_identity']
        assert not {'data_profile','insights','cross_dataset_hints','domain_detected'}.intersection(payload)
        assert not any(r['tool_name'] in {'quick_profile','interpret_dataset'} for r in loop.context.analysis_state.tool_receipts)


# ============================================================
# 二、工具输出压缩（P3-5b: _compact_tool_output）
# ============================================================

class TestToolOutputCompaction:
    """测试 _compact_tool_output 的截断和持久化行为。"""

    @pytest.fixture
    def loop_with_ctx(self,tmp_path):
        from data_agent import config
        from data_agent.config import AgentConfig
        from data_agent.agent.loop import AgentLoop
        from data_agent.agent.context import use_agent_context
        from data_agent.tools import discover_tools
        old_cfg=config._config
        config._config=AgentConfig(PROJECT_DIR=tmp_path/'project',SESSIONS_DIR=tmp_path/'sessions')
        try:
            discover_tools()
            loop=AgentLoop(client=object(), auxiliary_llm_client=_NativeProductModel('',None,None,{},[],authorization_permissions=('create_chart', 'describe_dataset', 'interpret_dataset', 'load_data', 'quick_profile', 'record_evidence_record', 'transform_data')),session_id='compact_test')
            with use_agent_context(loop.context):
                yield loop, loop.context
        finally:
            config._config=old_cfg

    def test_short_output_unchanged(self, loop_with_ctx):
        """短工具输出不被截断。"""
        from data_agent.tools.registry import ToolResult
        from data_agent.llm.client import ToolCall

        loop, ctx = loop_with_ctx
        tool_result = ToolResult(summary="简单结果")
        tc = ToolCall(id="tc_short", name="test", arguments={})

        output = loop._compact_tool_output(tool_result, tc)
        assert "简单结果" in output

    def test_long_output_truncated_with_reference(self, loop_with_ctx, monkeypatch):
        """长输出必须截断并精确引用完整原文的真实持久化文件。"""
        import hashlib
        import re
        from data_agent.agent import compact
        from data_agent.config import get_config
        from data_agent.tools.registry import ToolResult
        from data_agent.llm.client import ToolCall

        loop, ctx = loop_with_ctx
        long_text = "详细分析结果\n" + "\n".join(f"行{i}: 数值={i*100}" for i in range(500))
        tool_result = ToolResult(summary=long_text)
        tc = ToolCall(id="tc_long", name="test", arguments={})
        original_persist_output = compact._persist_tool_output
        writes = []

        def observe_persist_output(session_id, tool_call_id, content):
            path = original_persist_output(session_id, tool_call_id, content)
            if path is not None:
                raw = path.read_bytes()
                writes.append({"session_id": session_id, "tool_call_id": tool_call_id,
                               "content": content, "path": path.resolve(),
                               "sha256": hashlib.sha256(raw).hexdigest()})
            return path

        monkeypatch.setattr(compact, "_persist_tool_output", observe_persist_output)
        output = loop._compact_tool_output(tool_result, tc)

        # 应被截断
        assert len(output) <= 4000, f"输出应被截断，实际 {len(output)} 字符"
        # 应包含详情文件引用
        assert "detail" in output.lower() or "truncated" in output.lower(), (
            "长输出截断后应包含详情引用"
        )
        refs = re.findall(r"Full summary: ([^\]\r\n]+)\]", output)
        assert len(writes) == 1, "必须观察到本次长摘要唯一真实写入"
        assert writes[0]["session_id"] == loop.session_id == "compact_test"
        assert writes[0]["tool_call_id"] == tc.id == "tc_long"
        assert writes[0]["content"] == long_text
        assert refs == ["tool_outputs/" + writes[0]["path"].name], "完整摘要返回引用必须绑定本次真实原件"
        summary_path = get_config().sessions_resolved / loop.session_id / refs[0]
        assert summary_path.is_file(), "返回引用的完整摘要原件必须存在"
        assert summary_path.resolve() == writes[0]["path"]
        raw = summary_path.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == writes[0]["sha256"]
        assert summary_path.read_text(encoding="utf-8") == long_text, "必须完整保存全部500行原始摘要"

    def test_tool_result_with_data_persisted(self, loop_with_ctx, monkeypatch):
        """真实结构详情必须存在，返回引用、完整内容和写入原字节一致。"""
        import hashlib
        import re
        from data_agent.agent import loop as loop_module
        from data_agent.config import get_config
        from data_agent.tools.registry import ToolResult
        from data_agent.llm.client import ToolCall

        loop, ctx = loop_with_ctx
        expected_data = {"metrics": {"arpu": 56.3, "retention": 0.72}}
        tool_result = ToolResult(summary="分析完成", data=expected_data)
        tc = ToolCall(id="tc_data", name="test", arguments={})
        original_persist_detail = loop_module.persist_detail
        writes = []

        def observe_persist_detail(session_id, detail_key, data):
            expected = json.loads(json.dumps(data, ensure_ascii=False))
            path = original_persist_detail(session_id, detail_key, data)
            raw = path.read_bytes()
            writes.append({"session_id": session_id, "detail_key": detail_key,
                           "path": path.resolve(), "data": expected,
                           "sha256": hashlib.sha256(raw).hexdigest()})
            return path

        monkeypatch.setattr(loop_module, "persist_detail", observe_persist_detail)
        output = loop._compact_tool_output(tool_result, tc)
        refs = re.findall(r"\[detail: ([^\]\r\n]+)\]", output)
        assert len(writes) == 1, "必须观察到本次结构详情唯一真实写入"
        assert writes[0]["session_id"] == loop.session_id == "compact_test"
        assert writes[0]["data"] == expected_data
        assert refs == ["tool_outputs/" + writes[0]["path"].name], "返回引用必须绑定本次真实详情原件"
        detail_path = get_config().sessions_resolved / loop.session_id / refs[0]
        assert detail_path.is_file(), "返回引用的真实结构详情文件必须存在"
        assert detail_path.resolve() == writes[0]["path"]
        raw = detail_path.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == writes[0]["sha256"]
        assert json.loads(raw) == expected_data, "结构详情必须保留完整原始metrics和值"

    def test_compaction_threshold_boundary(self, loop_with_ctx):
        """测试截断阈值的边界情况。"""
        from data_agent.tools.registry import ToolResult
        from data_agent.llm.client import ToolCall
        from data_agent.agent.loop import TOOL_SUMMARY_THRESHOLD

        loop, ctx = loop_with_ctx

        # 恰好在阈值以下
        just_under = ToolResult(summary="x" * (TOOL_SUMMARY_THRESHOLD - 1))
        tc1 = ToolCall(id="tc_under", name="test", arguments={})
        output1 = loop._compact_tool_output(just_under, tc1)
        assert "truncated" not in output1.lower()

        # 恰好在阈值以上
        just_over = ToolResult(summary="x" * (TOOL_SUMMARY_THRESHOLD + 1))
        tc2 = ToolCall(id="tc_over", name="test", arguments={})
        output2 = loop._compact_tool_output(just_over, tc2)
        assert "truncated" in output2.lower() or len(output2) <= TOOL_SUMMARY_THRESHOLD + 500


# ============================================================
# 三、micro_compact 智能预览（P3-5c）
# ============================================================

class TestMicroCompactQuality:
    """测试 micro_compact 的智能预览质量。"""

    def test_structured_tag_extraction(self):
        """从结构化标签中提取有意义的预览。"""
        from data_agent.agent.compact import _extract_compact_preview

        content = (
            "[data_profile]\n"
            "  shape: 13757 rows x 9 cols\n"
            "  columns: order_id, user_id, product_id\n"
            "  issues: 732 duplicate rows\n"
            "[/data_profile]\n\n"
            "[insights]\n"
            "  - 日均付费金额从8092元下降到5611元\n"
            "  - 连续付费≥3天的用户占比增加9.7%\n"
            "[/insights]\n\n"
            "[quality]\n"
            "  completeness: 99.2%\n"
            "[/quality]"
        )

        preview = _extract_compact_preview(content, max_chars=400)

        # 预览应包含关键信息
        assert "data_profile" in preview or "shape" in preview or "rows" in preview
        assert len(preview) <= 420  # 允许微小超出
        assert len(preview) > 50  # 不应过于简短

    def test_conclusion_keyword_extraction(self):
        """从非结构化文本中提取结论性内容。"""
        from data_agent.agent.compact import _extract_compact_preview

        content = (
            "数据分析结果\n"
            "==================\n"
            "1. 日均付费金额为8092元，较上期下降30%\n"
            "2. 连续付费天数有所增加\n"
            "3. 单次付费金额基本持平\n"
            "4. 发现小额订单(<6元)占比显著增加\n"
            "5. 用户留存率在Day7后开始下降\n"
            "6. 复购率为11.1%，7个用户有复购行为\n"
        )

        preview = _extract_compact_preview(content, max_chars=400)

        # 预览应包含结论关键词
        assert any(kw in preview for kw in ["下降", "增加", "持平", "复购"])

    def test_fallback_for_plain_text(self):
        """无结构化标签和结论关键词时，使用首尾行策略。"""
        from data_agent.agent.compact import _extract_compact_preview

        content = "\n".join(f"Line {i}: some data here" for i in range(20))

        preview = _extract_compact_preview(content, max_chars=400)

        # 应包含首尾内容
        assert "Line 0" in preview
        assert "..." in preview or "Line 19" in preview

    def test_preview_quality_vs_old_truncation(self):
        """智能预览质量应优于旧式 content[:200] 截断。"""
        from data_agent.agent.compact import _extract_compact_preview

        # 模拟一个真实的分析工具输出
        content = (
            "=== 省钱卡功能分析 ===\n\n"
            "[指标1] 省钱卡最终收益\n"
            "  销售收入: 2502元\n"
            "  代金券补贴: -4254元\n"
            "  净收益: -1752元\n\n"
            "[指标2] 复购率\n"
            "  复购用户: 7人(11.1%)\n\n"
            "[insights]\n"
            "  结论: 省钱卡改变付费结构而非总量\n"
            "  关键发现: 连续付费≥3天用户占比+9.7%\n"
            "[/insights]\n\n"
            "[recommendations]\n"
            "  1. 控成本: 每日券面值从3降至2元\n"
            "  2. 促升级: 周卡→月卡升级优惠\n"
            "[/recommendations]"
        )

        # 旧方式截断
        old_truncation = content[:200]

        # 新方式智能预览
        smart_preview = _extract_compact_preview(content, max_chars=400)

        # 智能预览应包含更多有意义的信息
        smart_keywords = sum(1 for kw in ["收益", "复购", "insights", "conclusion", "发现", "结论"]
                            if kw in smart_preview.lower())
        old_keywords = sum(1 for kw in ["收益", "复购", "insights", "conclusion", "发现", "结论"]
                          if kw in old_truncation.lower())

        # 智能预览至少应保留关键词数量的一半以上
        # 注意：旧截断因为是前200字符，可能恰好包含关键词
        assert smart_keywords >= old_keywords // 2, (
            f"智能预览({smart_keywords}个关键词)应至少保留旧截断({old_keywords}个关键词)的一半以上"
        )
        # 更重要的是智能预览有结构化标签
        assert "[指标" in smart_preview or "insights" in smart_preview or "发现" in smart_preview, \
            "智能预览应包含结构化内容"


# ============================================================
# 四、用户要求提取与持久化（P1）
# ============================================================

class TestUserRequirementsPreservation:
    """测试用户分析要求的提取、注入和保留。"""

    def test_extract_requirements_from_original_prompt(self):
        """从原始提示词中提取用户要求。"""
        # 模拟 P1-1 的提取逻辑
        requirements_text = ORIGINAL_PROMPT

        # 用户要求的关键要素
        expected_requirements = [
            "详细说明关键指标、结论的计算方式方法与流程",
            "以便我验证与对其他人说明",
            "补充其他觉得需要补充的内容",
            "专业且具有帮助",
            "确认连续付费的行为是否因省钱卡刺激而有提升",
        ]

        for req in expected_requirements:
            assert req in requirements_text, f"用户要求 '{req}' 应存在于原始输入中"

    def test_user_requirements_in_context(self):
        """AgentContext 的 user_quality_requirements 字段应可用。"""
        from data_agent.agent.context import AgentContext

        ctx = AgentContext(session_id="test")
        assert hasattr(ctx, "user_quality_requirements")
        assert ctx.user_quality_requirements == ""

        ctx.user_quality_requirements = "需要详细说明计算方式方法与流程"
        assert ctx.user_quality_requirements == "需要详细说明计算方式方法与流程"

    def test_requirements_injected_into_system_prompt(self):
        """build_system_prompt 应注入用户要求。"""
        from data_agent.agent.prompts import build_system_prompt

        prompt_with = build_system_prompt(
            tool_list="",
            user_requirements="需要详细说明计算方式方法与流程",
            user_input="分析省钱卡效果",
            session_context="rows: 100",
        )
        prompt_without = build_system_prompt(
            tool_list="",
            user_requirements="",
            user_input="分析省钱卡效果",
            session_context="rows: 100",
        )

        # 有要求时 prompt 应更长
        assert len(prompt_with) > len(prompt_without), (
            f"有用户要求时 prompt({len(prompt_with)})应长于无要求({len(prompt_without)})"
        )
        assert "计算方式方法与流程" in prompt_with or "user_requirements" in prompt_with

    def test_compact_history_preserves_requirements(self,tmp_path):
        """The summarizer receives the full original; exact archived bytes survive."""
        from data_agent import config
        from data_agent.config import AgentConfig
        from data_agent.agent.compact import compact_history,CompactState
        from data_agent.llm.client import Response
        from data_agent.session.history import read_canonical_prefix
        class Author:
            def __init__(self):self.requests=[]
            def chat(self,messages,system='',**kwargs):
                self.requests.append({'messages':messages,'system':system})
                return Response(text='保留用户原指标、方法及完整原件引用；尚未完成计算。')
        old=config._config;config._config=AgentConfig(PROJECT_DIR=tmp_path/'project',SESSIONS_DIR=tmp_path/'sessions')
        try:
            messages=[]
            for i in range(16):
                messages.extend([{'role':'user','request_id':f'original_{i}','content':ORIGINAL_PROMPT if i==0 else f'继续第{i}轮，保留原要求。'},
                    {'role':'assistant','content':'有来源的方法说明，尚未授权执行。'*40}])
            author=Author();state=CompactState();result=compact_history('requirements',author,messages,state,token_threshold=0)
            assert state.has_compacted and author.requests
            sent=json.loads(author.requests[0]['messages'][0]['content'])
            assert sent['messages'][0]['content']==ORIGINAL_PROMPT
            assert 'current goals, corrections, pending obligations' in author.requests[0]['system']
            archived=read_canonical_prefix('requirements',result[0]['canonical_transcript'],result[0])
            assert archived[0]==messages[0] and archived[0]['content']==ORIGINAL_PROMPT
            assert archived+result[1:]==messages
        finally:config._config=old


# ============================================================
# 五、Workspace 数据丢失场景（旧会话 Bug 修复验证）
# ============================================================

class TestWorkspaceDataLoss:
    """旧会话中 msg 40-43 出现数据集丢失。验证 workspace 生命周期。"""

    @pytest.fixture
    def session_env(self,tmp_path):
        from data_agent import config
        from data_agent.config import AgentConfig
        from data_agent.agent.loop import AgentLoop
        from data_agent.agent.context import use_agent_context
        from data_agent.tools import discover_tools
        old_cfg=config._config
        config._config=AgentConfig(PROJECT_DIR=tmp_path/'project',SESSIONS_DIR=tmp_path/'sessions')
        try:
            discover_tools()
            loop=AgentLoop(client=object(), auxiliary_llm_client=_NativeProductModel('',None,None,{},[],authorization_permissions=('create_chart', 'describe_dataset', 'interpret_dataset', 'load_data', 'quick_profile', 'record_evidence_record', 'transform_data')),session_id='workspace_test')
            with use_agent_context(loop.context):
                yield loop, tmp_path
        finally:
            config._config=old_cfg

    def test_workspace_survives_save_restore(self,session_env):
        """The original three rows restore exactly without granting model reads."""
        loop,_=session_env
        df=pd.DataFrame({'user_id':[1,2,3],'amount':[100,200,300]})
        persist_original_data(loop,'test_data',df)
        identity=loop.context.workspace._publication_data_identity('test_data')
        from data_agent.agent.loop import AgentLoop
        from data_agent.agent.context import use_agent_context
        restored=AgentLoop(client=object(),session_id=loop.session_id)
        with use_agent_context(restored.context):
            restored._restore_workspace()
            pd.testing.assert_frame_equal(read_original_frame(restored,'test_data'),df)
            assert restored.context.workspace._publication_data_identity('test_data')==identity
            assert restored.context.workspace.get('test_data') is None
            assert restored.context.workspace_scope.phase=='idle'

    def test_workspace_not_cleared_between_turns(self,session_env):
        """A new loop does not clear the owned namespace or inherit an old grant."""
        loop,_=session_env;df=pd.DataFrame({'a':[1,2,3]});persist_original_data(loop,'test_data',df)
        native_operation_request(loop,'读取 test_data 的记录数，保持来源不变。',['describe_dataset'])
        rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'test_data','record_count':True})
        assert rid and result['shape']['rows']==3
        from data_agent.agent.loop import AgentLoop
        from data_agent.agent.context import use_agent_context
        loop._reset_turn_tracking()
        next_loop=AgentLoop(client=object(),session_id=loop.session_id)
        with use_agent_context(next_loop.context):
            next_loop._restore_workspace()
            pd.testing.assert_frame_equal(read_original_frame(next_loop,'test_data'),df)
            assert next_loop.context.workspace.get('test_data') is None and next_loop.context.workspace_scope.phase=='idle'
        pd.testing.assert_frame_equal(read_original_frame(loop,'test_data'),df)


# ============================================================
# 七、旧会话问题复现与验证
# ============================================================

class TestOldSessionIssues:
    """复现旧会话中发现的具体问题，验证修复效果。"""

    @pytest.fixture
    def full_env(self,tmp_path):
        from data_agent import config
        from data_agent.config import AgentConfig
        from data_agent.agent.loop import AgentLoop
        from data_agent.agent.context import use_agent_context
        from data_agent.tools import discover_tools
        old_cfg=config._config
        config._config=AgentConfig(PROJECT_DIR=tmp_path/'project',SESSIONS_DIR=tmp_path/'sessions')
        try:
            discover_tools()
            loop=AgentLoop(client=object(), auxiliary_llm_client=_NativeProductModel('',None,None,{},[],authorization_permissions=('create_chart', 'describe_dataset', 'interpret_dataset', 'load_data', 'quick_profile', 'record_evidence_record', 'transform_data')),session_id='old_session_test')
            with use_agent_context(loop.context):
                yield loop, tmp_path
        finally:
            config._config=old_cfg

    def test_old_session_chart_purpose_error(self,full_env):
        """Keep 3980/2715; invalid enum, missing evidence, and a real exploratory file differ."""
        loop,_=full_env
        persist_original_data(loop,'chart_test',pd.DataFrame({'period':['购卡前','购卡后'],'amount':[3980,2715]}))
        native_operation_request(loop,'画 chart_test 购卡前后付费金额柱图，未有证据时不能冒充正式证据图。',['create_chart'])
        args={'chart_type':'bar','data':'chart_test','x_col':'period','y_col':'amount','title':'购卡前后付费金额对比'}
        invalid=native_method_result(loop,'create_chart',{**args,'purpose':'展示购卡前后付费金额的基本对比'}).data
        assert invalid['error_type']=='invalid_tool_arguments' and invalid['phase']=='admission'
        assert not loop.context.analysis_state.tool_receipts
        missing=native_method_result(loop,'create_chart',{**args,'purpose':'evidence'}).data
        assert missing['error'] and 'requires evidence_ids' in str(missing)
        assert not loop.context.analysis_state.tool_receipts
        actual=native_method_result(loop,'create_chart',{**args,'purpose':'exploratory'})
        assert not actual.is_error and actual.artifacts
        assert len(loop.context.analysis_state.tool_receipts)==1
        assert loop.context.analysis_state.tool_receipts[0]['tool_name']=='create_chart'
        assert read_original_frame(loop,'chart_test')['amount'].tolist()==[3980,2715]

    def test_old_session_transform_security_error(self,full_env):
        """Reach the original expression validator, with a real current source."""
        loop,_=full_env;original=pd.DataFrame({'user_id':[1,2,3],'amount':[100,200,300]})
        persist_original_data(loop,'transform_test',original)
        native_operation_request(loop,'筛选 transform_test.amount>100 为 filtered；不执行任意函数或lambda。',['transform_data'])
        result=json.loads(native_method_call(loop,'transform_data',name='transform_test',operation='filter',
            condition="df['amount'].apply(lambda x: x > 100)",save_as='filtered'))
        assert '条件不安全' in result['error'] and '不允许的操作' in result['error']
        assert not loop.context.analysis_state.tool_receipts and not loop.context.workspace._publication_data_identity('filtered')
        pd.testing.assert_frame_equal(read_original_frame(loop,'transform_test'),original)

    def test_context_size_comparison_simulation(self,full_env):
        """Retain the historical 9000-character estimate as an observed comparison."""
        if not all(path.is_file() for path in (ECARD_FLOW,)):
            pytest.skip('缺必要原件：'+', '.join(path.name for path in (ECARD_FLOW,) if not path.is_file())+'；不计通过')
        loop,tmp_path=full_env;raw=_load_original(loop,str(ECARD_FLOW),name='flow')
        payload=json.loads(raw);assert payload['status']=='loaded' and payload['data_identity']
        (tmp_path/'original-estimate-comparison.json').write_text(json.dumps({
            'scope':'current guarded component return versus historical estimate; not speedup or SDK acceptance',
            'actual_chars':len(raw),'historical_estimated_chars':9000,
            'observed_reduction_pct':(1-len(raw)/9000)*100},ensure_ascii=False),encoding='utf-8')


# ============================================================
# 八、全链路对比：旧会话指标 vs 当前系统
# ============================================================

class TestFullPipelineComparison:
    """使用真实数据跑完整加载链路，生成对比报告。"""

    @pytest.fixture
    def pipeline_env(self,tmp_path):
        from data_agent import config
        from data_agent.config import AgentConfig
        from data_agent.agent.loop import AgentLoop
        from data_agent.agent.context import use_agent_context
        from data_agent.tools import discover_tools
        old_cfg=config._config
        config._config=AgentConfig(PROJECT_DIR=tmp_path/'project',SESSIONS_DIR=tmp_path/'sessions')
        try:
            discover_tools()
            loop=AgentLoop(client=object(), auxiliary_llm_client=_NativeProductModel('',None,None,{},[],authorization_permissions=('create_chart', 'describe_dataset', 'interpret_dataset', 'load_data', 'quick_profile', 'record_evidence_record', 'transform_data')),session_id='pipeline_test')
            with use_agent_context(loop.context):
                yield loop, tmp_path
        finally:
            config._config=old_cfg
    def test_full_4_dataset_load(self,pipeline_env):
        """Four original files and their actual full receipts; no whole-analysis cost claim."""
        if not all(path.is_file() for path in (BEFORE_AFTER,CARD_ORDER,CARD_PAYMENT,VOUCHER_DETAIL,)):
            pytest.skip('缺必要原件：'+', '.join(path.name for path in (BEFORE_AFTER,CARD_ORDER,CARD_PAYMENT,VOUCHER_DETAIL,) if not path.is_file())+'；不计通过')
        loop,tmp_path=pipeline_env
        datasets=[(CARD_PAYMENT,'购卡用户付费数据'),(VOUCHER_DETAIL,'代金券明细订单'),
            (BEFORE_AFTER,'购卡前后订单'),(CARD_ORDER,'省钱卡订单')]
        results=[]
        for path,name in datasets:
            raw=_load_original(loop,str(path),name=name);payload=json.loads(raw)
            assert payload['status']=='loaded' and payload['dataset']==name
            frame=read_original_frame(loop,name)
            assert len(frame)>0 and payload['data_identity']==loop.context.workspace._publication_data_identity(name)
            receipt=loop.context.analysis_state.tool_receipts[-1]
            assert receipt['tool_name']=='load_data'
            assert '[profile]' not in raw and '[insights]' not in raw
            results.append({'dataset':name,'output_chars':len(raw),'shape':list(frame.shape),
                'data_identity':payload['data_identity'],'full_result_ref':receipt['detail_ref']})
        assert len(results)==4 and sum(r['tool_name']=='load_data' for r in loop.context.analysis_state.tool_receipts)==4
        observation={'scope':'four guarded component loads only; not same-original full analysis, SDK cost or natural acceptance',
            'original_prompt':ORIGINAL_PROMPT,'total_output_chars':sum(row['output_chars'] for row in results),
            'legacy_tool_avg_chars_reference':OLD_SESSION_METRICS['tool_avg_size_chars'],'outputs':results}
        (tmp_path/'four-original-loads.json').write_text(json.dumps(observation,ensure_ascii=False,indent=2),encoding='utf-8')

    def test_detail_files_created(self, pipeline_env,monkeypatch):
        """Observe actual full-result writes, then follow the real receipt reference."""
        if not all(path.is_file() for path in (CARD_PAYMENT,)):
            pytest.skip('缺必要原件：'+', '.join(path.name for path in (CARD_PAYMENT,) if not path.is_file())+'；不计通过')
        loop=pipeline_env[0]
        import hashlib
        from data_agent.tools import _utils as owner
        from data_agent.config import get_config
        original=owner.persist_detail;writes=[]
        def observe(session_id,key,data):
            path=original(session_id,key,data)
            writes.append({'path':path.resolve(),'raw':path.read_bytes(),'data':json.loads(json.dumps(data,ensure_ascii=False,default=str))})
            return path
        monkeypatch.setattr(owner,'persist_detail',observe)
        rid,result=load_original_input(loop,CARD_PAYMENT,'detail_test')
        assert rid and result['status']=='loaded'
        receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
        reference=receipt['detail_ref'];path=get_config().sessions_resolved/loop.session_id/reference['path']
        raw=path.read_bytes();actual=json.loads(raw)
        observed=[w for w in writes if w['path']==path.resolve()]
        assert len(observed)==1 and observed[0]['raw']==raw and observed[0]['data']==actual==result
        assert reference['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
        assert actual['source_writes']['detail_test']==actual['data_identity']
        assert len(read_original_frame(loop,'detail_test'))>0
        assert '[detail_file]' not in result['message'] and '[profile]' not in result['message']


# ============================================================
# 九、分析质量相关工具测试
# ============================================================

class TestAnalysisQualityTools:
    """测试与输出质量直接相关的工具和机制。"""

    @pytest.fixture
    def quality_env(self,tmp_path):
        from data_agent import config
        from data_agent.config import AgentConfig
        from data_agent.agent.loop import AgentLoop
        from data_agent.agent.context import use_agent_context
        from data_agent.tools import discover_tools
        old_cfg=config._config
        config._config=AgentConfig(PROJECT_DIR=tmp_path/'project',SESSIONS_DIR=tmp_path/'sessions')
        try:
            discover_tools()
            loop=AgentLoop(client=object(), auxiliary_llm_client=_NativeProductModel('',None,None,{},[],authorization_permissions=('create_chart', 'describe_dataset', 'interpret_dataset', 'load_data', 'quick_profile', 'record_evidence_record', 'transform_data')),session_id='quality_test')
            with use_agent_context(loop.context):
                yield loop, tmp_path
        finally:
            config._config=old_cfg

    def test_evidence_confidence_calibration(self,quality_env):
        """Keep high/15/35% as annotations beside an actual transformation receipt."""
        loop,_=quality_env
        persist_original_data(loop,'main',pd.DataFrame({'user_id':list(range(15)),'amount':[100,200,300]*5}))
        native_operation_request(loop,'选取 main.amount 原值并保存研究备注；未执行因果检验，不升级35%自报值。',
            ['transform_data','record_evidence_record'])
        rid,actual=native_tool_receipt(loop,'registry','transform_data',
            {'name':'main','operation':'select','columns':['amount'],'save_as':'amounts'})
        assert rid and actual['rows']==15
        evidence={'claim':'省钱卡使付费增加35%','dataset':'main','method':'购卡前后对比',
            'tool_calls':['transform_data'],'result_summary':'购卡后35%用户付费增加',
            'limitations':['无对照组','样本量小'],'confidence':'high','sample_size':15}
        result=json.loads(native_method_call(loop,'record_evidence_record',json.dumps(evidence)))
        assert result['type']=='evidence_record'
        saved=loop.context.analysis_state.evidence_records[-1]
        assert saved['claim']==evidence['claim'] and saved['confidence']=='high'
        assert saved['result_summary']==evidence['result_summary'] and saved['limitations']==evidence['limitations']
        assert saved['reported_statistical_details']['sample_size']==15 and saved['sample_size']==15
        assert saved['tool_receipt_ids']==[rid] and not saved['statistical_inference']
        assert 'confidence_auto_downgraded' not in saved and not loop.context.analysis_state.accepted_answers

    def test_evidence_must_have_limitations(self,quality_env):
        """Empty model limitations do not authorize a 30% claim or select a receipt."""
        loop,_=quality_env;persist_original_data(loop,'main',pd.DataFrame({'amount':[100,200,300]}))
        native_operation_request(loop,'描述 main 并核研究备注，不把模型自报30%当作真实结果。',
            ['describe_dataset','record_evidence_record'])
        rid,actual=native_tool_receipt(loop,'registry','describe_dataset',{'name':'main','record_count':True})
        assert rid and actual['shape']['rows']==3 and actual['limitations']
        evidence={'claim':'付费增加了','dataset':'main','method':'对比分析','tool_calls':[],
            'result_summary':'增加了30%','limitations':[],'confidence':'medium'}
        rejected=json.loads(native_method_call(loop,'record_evidence_record',json.dumps(evidence)))
        assert rejected['error_type']=='missing_tool_receipt' and not loop.context.analysis_state.evidence_records
        parsed=json.loads(native_method_call(loop,'record_evidence_record',json.dumps({**evidence,'tool_calls':['describe_dataset']})))
        assert parsed['type']=='evidence_record'
        saved=loop.context.analysis_state.evidence_records[-1]
        assert saved['limitations']==[] and saved['result_summary']=='增加了30%'
        assert saved['metrics']['describe_dataset']['limitations']==actual['limitations']
        assert saved['sample_size']==3 and saved['tool_receipt_ids']==[rid]
        assert not loop.context.analysis_state.accepted_answers


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
