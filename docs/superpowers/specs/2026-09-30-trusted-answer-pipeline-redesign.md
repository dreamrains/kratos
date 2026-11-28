# 可信交付重设计：历史引用入口

更新：2026-11-28。原设计的完整字节已保存在[本次改前原件](../../../artifacts/frozen-contract-doc-update-20261128/before-documents/docs/superpowers/specs/2026-09-30-trusted-answer-pipeline-redesign.md)，其中旧C14、数量证明、业务义务与B／repair合同不再作为当前实施要求。此路径只保导航，不维护第二套现行架构。

现行职责与冻结作者协议统一见[核心设计](2026-11-18-n2c-core-delivery-improvement-design.md)、[上下文设计](2026-11-11-context-and-multiturn-design.md)与[完整用户链](2026-11-16-full-user-chain-repair-design.md)。业务目标见[产品PRD](../../product/data-agent-product-requirements.md)、[发布PRD](../../product/trusted-answer-publication-requirements.md)、[上下文PRD](../../product/2026-11-11-context-and-multiturn-requirements.md)及VP／IC／CP原需求。当前任务、原96行替换依据、状态和下一出口只归[唯一计划](../plans/2026-11-04-requirements-convergence-plan.md)，独立判据与180／77保证变化见[统一验收](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md)。

用户采纳的能力／保证缩减与实现缺陷必须分开；旧结果原件仍为数据，不恢复退休作者、旧协议、业务事务回滚或整篇复审。当前只更新文档，不代表新协议已实现或原问验收完成。
