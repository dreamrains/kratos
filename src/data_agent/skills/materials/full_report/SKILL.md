---
name: full_report
description: "完整分析报告模板 — 7 阶段全自动分析流程"
version: "1.0"
trigger_keywords: "报告,完整分析,全面分析,出报告,全量分析"
tools_required:
  - describe_dataset
  - detect_data_quality
  - assess_readiness
  - clean_data
  - analyze_time_series
  - correlation_analysis
  - distribution_analysis
  - attribution_analysis
  - segmentation_analysis
  - record_evidence_record
  - create_chart
---

# 完整分析报告模板

## 分析阶段

### 阶段 1：数据探索与质量评估
- describe_dataset：理解表结构、字段类型、数据量
- detect_data_quality：缺失值、异常值、重复记录检测
- assess_readiness：数据就绪度综合评估，识别阻塞和警告项
- 如果 assess_readiness 发现 Block 级问题，必须用 ask_user_question 向用户确认后再继续

### 阶段 2：趋势与分布分析
- analyze_time_series：关键指标的趋势、季节性、突变点
- correlation_analysis：指标间相关性，标记高相关对
- distribution_analysis：数值列的分布特征（偏度、峰度、分位数）

### 阶段 3：驱动分析与分群
- attribution_analysis：识别目标变量的关键驱动因素
- segmentation_analysis：基于特征的用户/数据分群

### 阶段 4：报告生成
- 工具自动保留完整结果与回执；研究注解可关联真实证据，但不授权事实。
- create_chart：为核心结论生成配套图表，支撑报告的图表需设置 purpose="evidence" 或 purpose="insight"
- 沿同一主循环提交正式回答，按用户要求提供完整报告或简洁摘要，绑定实际结果、证据和已验证图表。

## 注意事项
- 按原问所需组织分析；普通计算不创建任务图或强制登记。
- 如果某工具报错，尝试用替代方法或 ask_user_question 请求指导
- 分析过程中发现的洞察需要遵循多假设竞争规则
- 核心指标、核心结论必须尽量包含专业统计学说明，例如 sample_size、calculation_method、significance、correlation、confidence_interval
