/* Data Agent Web GUI — Alpine.js chat application */

function chatApp() {
    return {
        sidebarCollapsed: false,
        sessions: [],
        sessionSearch: '',
        get sessionTitle() {
            if (!this.currentSessionId || this.currentSessionId === '_pending_') return '';
            const s = this.sessions.find(s => s.session_id === this.currentSessionId);
            return s ? (s.summary || s.session_id) : this.currentSessionId;
        },
        currentSessionId: null,
        _sessionViewGeneration: 0,
        sessionReadOnly: false,
        inputText: '',
        isUploading: false,
        uploadedFiles: [],
        connectionError: '',
        replyNavigationError: '',

        // Projects
        projects: [],
        activeProjectName: '',
        showNewProjectForm: false,
        newProjectName: '',
        expandedProjects: {},

        // Model
        modelName: '',
        availableModels: [],

        // Popover
        activePopover: null,

        // Config modal
        configModal: { show: false, model_id: '', api_base: '', api_key: '', has_key: false, saving: false },
        capabilityModal: {
            show: false,
            skills: [],
            mcpServers: [],
            newSkillName: '',
            newSkillSource: '',
            newMcpName: '',
            newMcpTransport: 'stdio',
            newMcpCommand: '',
            newMcpUrl: '',
            loading: false,
        },
        managementCenter: {
            show: false,
            section: 'skills',
            loading: false,
            knowledge: [],
            memory: [],
            evidence: [],
            evidenceQuery: '',
            globalQuery: '',
            globalResults: { knowledge: [], memory: [], evidence: [] },
            memorySources: null,
            domains: [],
        },
        managementDrawer: {
            show: false,
            kind: '',
            title: '',
            form: {},
        },

        // Artifacts modal
        artifactsModal: { show: false, sessionId: '', items: [] },
        sessionArtifacts: [],
        lastWorkbenchResult: null,

        // Workbench capabilities and analysis state
        capabilities: null,
        analysisState: null,
        trustInspectorCollapsed: false,
        workbenchDrawerOpen: false,
        sessionSidePanelTab: 'current',
        trustHelpOpen: '',
        expandedListCounts: {},
        trustView: null,
        trustLoading: false,
        trustError: '',
        _trustRequestGeneration: 0,
        expandedFullAnswer: false,

        // Bind-to-project modal
        _bindModal: { show: false, sessionId: '' },

        // Tasks
        tasks: [],
        tasksExpanded: false,
        expandedTasks: {},
        _taskDebounceTimer: null,
        _taskPollInterval: null,
        _taskPollMs: null,

        // Rewind modal (for toolbar button)
        rewindModal: { show: false, rounds: [], selectedRound: null, loading: false },

        // Compact dialog
        compactDialog: { show: false, focus: '', loading: false },

        // Toast notifications
        _toastTimer: null,
        toastMessage: '',

        // Thinking animation
        _thinkingStates: ['思考中...', '分析数据...', '生成洞察...', '处理结果...', '整理分析...', '调用工具中...'],
        _thinkingStateIndex: 0,
        _thinkingTimer: null,

        // ── Per-session state ──────────────────────
        // Stores: { turns, isLoading, tokenPct, isCompact, activeSteps, _interrupted }
        _sessionStates: {},

        // Direct reactive properties — synced on session switch
        turns: [],
        isLoading: false,
        tokenPct: 0,
        tokenSupported: false,
        isCompact: false,

        _emptySessionState() {
            return {
                turns: [],
                isLoading: false,
                tokenPct: 0,
                tokenSupported: false,
                isCompact: false,
                activeSteps: [],
                _interrupted: false,
                runGeneration: 0,
                _localStreamActive: false,
                _localRunId: null,
                _historyRunKey: null,
                _historyRevision: null,
                _snapshotGeneration: 0,
                readOnly: false,
                _interruptPending: false,
            };
        },

        _getSessionState(sid) {
            if (!this._sessionStates[sid]) {
                this._sessionStates[sid] = this._emptySessionState();
            }
            return this._sessionStates[sid];
        },

        // Save current reactive properties into per-session state
        _saveCurrentState() {
            const sid = this.currentSessionId;
            if (!sid) return;
            const s = this._getSessionState(sid);
            s.turns = this.turns;
            s.isLoading = this.isLoading;
            s.tokenPct = this.tokenPct;
            s.tokenSupported = this.tokenSupported;
            s.isCompact = this.isCompact;
            s.readOnly = this.sessionReadOnly;
        },

        // Restore reactive properties from per-session state
        _restoreState(sid) {
            const s = this._getSessionState(sid);
            this.turns = s.turns;
            this.isLoading = s.isLoading;
            this.tokenPct = s.tokenPct;
            this.tokenSupported = s.tokenSupported;
            this.isCompact = s.isCompact;
            this.sessionReadOnly = s.readOnly === true;
        },

        _syncSessionUrl(sessionId) {
            const url = new URL(window.location.href);
            if (url.searchParams.get('session_id') !== sessionId) {
                url.searchParams.delete('reply_id');
                this.replyNavigationError = '';
            }
            if (sessionId && sessionId !== '_pending_') {
                url.searchParams.set('session_id', sessionId);
            } else {
                url.searchParams.delete('session_id');
            }
            if (url.href !== window.location.href) {
                window.history.replaceState({}, '', url);
            }
        },

        _confirmationFromPayload(payload) {
            if (!payload) return null;
            return {
                confirmation_id: payload.confirmation_id,
                suspension_id: payload.confirmation_id,
                version: payload.version || 1,
                status: payload.status || 'suspended',
                question: payload.question || '',
                options: payload.options || [],
                context: payload.context || '',
                multi_select: !!payload.multi_select,
                allow_free_text: payload.allow_free_text !== false,
                confirmation_type: payload.confirmation_type || '',
                blocking_reason: payload.blocking_reason || '',
                related_task_id: payload.related_task_id || '',
                related_spec_id: payload.related_spec_id || '',
                skippable: payload.skippable !== false,
                _resuming: false,
                _error: '',
                _idempotencyKey: '',
                _state: this._initConfirmationState(),
            };
        },

        _restoreActiveConfirmation(state, payload) {
            const confirmation = payload?._state ? payload : this._confirmationFromPayload(payload);
            if (!confirmation) return;
            let turn = state.turns[state.turns.length - 1];
            if (!turn || turn.role !== 'assistant') {
                turn = {
                    role: 'assistant',
                    content: '',
                    roundIndex: this._countUserTurns(state.turns),
                    toolCalls: [],
                    artifacts: [],
                    confirmation: null,
                    isThinking: false,
                    isResponding: false,
                    thinkingText: '',
                    _copied: false,
                };
                state.turns.push(turn);
            }
            turn.isThinking = false;
            turn.isResponding = false;
            turn.confirmation = confirmation;
        },

        _restoreHistoricalConfirmations(state, payloads, previous) {
            for (const payload of payloads || []) {
                const originalIndex = state.turns.findIndex(turn => turn.requestId === payload.request_id);
                if (originalIndex < 0) continue;
                const original = state.turns[originalIndex];
                const prior = previous.get(payload.confirmation_id);
                const confirmation = prior?.version === payload.version
                    ? prior : this._confirmationFromPayload(payload);
                state.turns.splice(originalIndex + 1, 0, {
                    role: 'assistant', content: '', roundIndex: original.roundIndex,
                    toolCalls: [], artifacts: [], confirmation, isThinking: false, isResponding: false,
                });
            }
        },

        _initialized: false,

        async init() {
            if (this._initialized) return;
            this._initialized = true;
            await Promise.all([
                this.loadSessions(),
                this.loadProjects(),
                this.loadCapabilities(),
                this.loadModelInfo(),
                this.loadTasks(),
            ]);
            const requestedSessionId = new URLSearchParams(window.location.search).get('session_id');
            if (requestedSessionId) {
                // A recent-list entry is not an existence or permission proof.
                // Resolve the exact target through the normal backend reader.
                const loaded = await this.switchSession(requestedSessionId);
                if (loaded !== false) await this._scrollToRequestedReply(requestedSessionId);
                else if (new URLSearchParams(window.location.search).has('reply_id')) {
                    this.replyNavigationError = '原答会话不存在或当前不可访问，请核对原答链接';
                }
            }
            document.addEventListener('click', (e) => {
                if (this.activePopover && !e.target.closest('[data-popover]')) {
                    this.activePopover = null;
                }
            });
            this._setupRenderObserver();
            this._updateTaskPollInterval();
            // Refresh on tab focus
            document.addEventListener('visibilitychange', () => {
                if (!document.hidden && this.currentSessionId) {
                    this.loadTasks();
                    this.loadSessionArtifacts();
                    const sid = this.currentSessionId;
                    const state = this._getSessionState(sid);
                    // A focus refresh also sees history-only changes (such as
                    // compaction) that do not create a new execution turn.
                    void this._loadObservedSession(sid, state, state._serverRun || null)
                        .catch(() => {}).finally(() => this._watchRunState(sid, state));
                }
            });
        },

        get filteredSessions() {
            if (!this.sessionSearch) return this.sessions;
            const q = this.sessionSearch.toLowerCase();
            return this.sessions.filter(s =>
                (s.summary || '').toLowerCase().includes(q) ||
                s.session_id.toLowerCase().includes(q)
            );
        },

        get projectGroups() {
            const groups = {};
            for (const s of this.filteredSessions) {
                const key = s.project_name || '';
                if (!groups[key]) groups[key] = [];
                groups[key].push(s);
            }
            return groups;
        },

        get unboundSessions() {
            return this.filteredSessions.filter(s => !s.project_name);
        },

        get activeTasks() {
            if (!this.currentSessionId) return [];
            return this.tasks.filter(t => t.status !== 'deleted' && t.session_id === this.currentSessionId);
        },

        get taskProgress() {
            const active = this.activeTasks;
            const done = active.filter(t => t.status === 'completed').length;
            const status = this.currentSessionId ? this._getSessionState(this.currentSessionId).runStatus : 'idle';
            const terminal = {failed: '执行失败', cancelled: '已停止', unknown: '执行状态未确认'}[status];
            return `${terminal ? terminal + ' · ' : ''}执行步骤 ${done}/${active.length}`;
        },

        taskStatusLabel(task) {
            return {cancelled: '已停止', unknown: '执行状态未确认', failed: '执行失败'}[task.execution_terminal_status]
                || {completed: '执行完成', closed_by_publication: '本轮已收尾', failed: '执行失败', blocked: '等待依赖', pending: '待执行', in_progress: '执行中'}[task.status]
                || task.status;
        },

        get analysisSummary() {
            return (this.analysisState && this.analysisState.summary) || {
                goal: '',
                stage: 'discover',
                data_state: 'unknown',
                requirements: 0,
                has_spec: false,
                evidence_records: 0,
                insight_records: 0,
                pending_confirmations: 0,
                workflow_notes: 0,
                recommended_paths: 0,
            };
        },

        get popoverTargetId() {
            if (!this.activePopover) return '';
            if (this.activePopover.startsWith('s-')) return this.activePopover.slice(2);
            if (this.activePopover.startsWith('u-')) return this.activePopover.slice(2);
            if (this.activePopover.startsWith('proj-')) return this.activePopover.slice(5);
            return '';
        },

        // --- Model ---

        async loadCapabilities() {
            try {
                const res = await fetch('/api/capabilities');
                if (res.ok) this.capabilities = await res.json();
            } catch {}
        },

        async loadModelInfo() {
            try {
                const res = await fetch('/api/models');
                const data = await res.json();
                this.modelName = data.current || 'gpt-4o';
                this.availableModels = data.models || [this.modelName];
            } catch {
                this.modelName = 'gpt-4o';
                this.availableModels = [this.modelName];
            }
        },

        // --- Config ---

        async loadConfig() {
            try {
                const res = await fetch('/api/config');
                const data = await res.json();
                this.configModal = {
                    show: true,
                    model_id: data.model_id || '',
                    api_base: data.api_base || '',
                    api_key: '',
                    has_key: data.has_key,
                    key_masked: data.api_key_masked || '',
                    saving: false,
                };
            } catch {
                this.configModal.show = true;
                this.configModal.saving = false;
            }
        },

        async saveConfig() {
            this.configModal.saving = true;
            try {
                const body = {};
                if (this.configModal.model_id) body.model_id = this.configModal.model_id;
                if (this.configModal.api_base !== undefined) body.api_base = this.configModal.api_base;
                if (this.configModal.api_key) body.api_key = this.configModal.api_key;
                await fetch('/api/config', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body),
                });
                this.modelName = this.configModal.model_id || this.modelName;
                this.configModal.show = false;
            } catch (e) {
                alert('保存失败：' + e.message);
            }
            this.configModal.saving = false;
        },

        async loadCapabilityAdmin() {
            this.capabilityModal.show = true;
            this.capabilityModal.loading = true;
            try {
                const [skillsRes, mcpRes] = await Promise.all([
                    fetch('/api/skills'),
                    fetch('/api/mcp/servers'),
                ]);
                this.capabilityModal.skills = await skillsRes.json();
                this.capabilityModal.mcpServers = await mcpRes.json();
            } catch (e) {
                this.showToast('Capabilities load failed');
            }
            this.capabilityModal.loading = false;
        },

        async addSkill() {
            if (!this.capabilityModal.newSkillName || !this.capabilityModal.newSkillSource) return;
            await fetch('/api/skills', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    name: this.capabilityModal.newSkillName,
                    source: this.capabilityModal.newSkillSource,
                }),
            });
            this.capabilityModal.newSkillName = '';
            this.capabilityModal.newSkillSource = '';
            await this.loadCapabilityAdmin();
        },

        async setSkillEnabled(skill, enabled) {
            await fetch(`/api/skills/${encodeURIComponent(skill.name)}/${enabled ? 'enable' : 'disable'}`, { method: 'POST' });
            await this.loadCapabilityAdmin();
        },

        async deleteSkill(skill) {
            if (!confirm(`确定删除技能「${skill.name}」？`)) return;
            await fetch(`/api/skills/${encodeURIComponent(skill.name)}`, { method: 'DELETE' });
            await this.loadCapabilityAdmin();
            if (this.managementCenter.show) await this.loadManagementSection('skills');
        },

        async addMcpServer() {
            if (!this.capabilityModal.newMcpName) return;
            await fetch('/api/mcp/servers', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    name: this.capabilityModal.newMcpName,
                    transport: this.capabilityModal.newMcpTransport,
                    command: this.capabilityModal.newMcpCommand,
                    url: this.capabilityModal.newMcpUrl,
                    enabled: true,
                }),
            });
            this.capabilityModal.newMcpName = '';
            this.capabilityModal.newMcpCommand = '';
            this.capabilityModal.newMcpUrl = '';
            await this.loadCapabilityAdmin();
        },

        async setMcpEnabled(server, enabled) {
            await fetch(`/api/mcp/servers/${encodeURIComponent(server.name)}/${enabled ? 'enable' : 'disable'}`, { method: 'POST' });
            await this.loadCapabilityAdmin();
        },

        async deleteMcpServer(server) {
            if (!confirm(`确定删除 MCP 服务器「${server.name}」？`)) return;
            await fetch(`/api/mcp/servers/${encodeURIComponent(server.name)}`, { method: 'DELETE' });
            await this.loadCapabilityAdmin();
            if (this.managementCenter.show) await this.loadManagementSection('mcp');
        },

        managementTitle() {
            return {
                skills: '技能',
                mcp: 'MCP 服务器',
                knowledge: '知识',
                memory: '记忆',
                evidence: '会话搜索',
            }[this.managementCenter.section] || '管理';
        },

        managementSubtitle() {
            return {
                skills: '管理全局可复用能力',
                mcp: '连接外部工具和数据源',
                knowledge: '维护用户确认的正式知识',
                memory: '审查从会话中提取的候选记忆',
                evidence: '跨会话检索历史内容和证据',
            }[this.managementCenter.section] || '';
        },

        async openManagementCenter(section = 'skills') {
            this.managementCenter.show = true;
            await this.loadManagementSection(section);
        },

        async loadManagementSection(section) {
            this.closeManagementDrawer();
            this.managementCenter.section = section;
            this.managementCenter.loading = true;
            try {
                if (section === 'skills' || section === 'mcp') {
                    await this.loadCapabilityAdmin();
                    this.capabilityModal.show = false;
                } else if (section === 'knowledge') {
                    const res = await fetch('/api/management/knowledge');
                    this.managementCenter.knowledge = res.ok ? await res.json() : [];
                } else if (section === 'memory') {
                    const res = await fetch('/api/management/memory');
                    this.managementCenter.memory = res.ok ? await res.json() : [];
                    this.managementCenter.memorySources = null;
                } else if (section === 'evidence') {
                    await this.searchEvidence();
                }
            } catch (e) {
                this.showToast('加载失败');
            }
            this.managementCenter.loading = false;
        },

        closeManagementDrawer() {
            this.managementDrawer = { show: false, kind: '', title: '', form: {} };
        },

        openSkillDrawer() {
            this.managementDrawer = {
                show: true,
                kind: 'skill',
                title: '添加技能',
                form: { name: '', source: '' },
            };
        },

        async saveSkillItem() {
            const form = this.managementDrawer.form || {};
            if (!form.name || !form.source) return;
            const res = await fetch('/api/skills', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name: form.name, source: form.source }),
            });
            if (!res.ok) {
                this.showToast('技能添加失败');
                return;
            }
            this.closeManagementDrawer();
            await this.loadManagementSection('skills');
        },

        openMcpDrawer() {
            this.managementDrawer = {
                show: true,
                kind: 'mcp',
                title: '添加 MCP 服务器',
                form: { name: '', transport: 'stdio', command: '', url: '' },
            };
        },

        async saveMcpServer() {
            const form = this.managementDrawer.form || {};
            if (!form.name) return;
            const res = await fetch('/api/mcp/servers', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    name: form.name,
                    transport: form.transport || 'stdio',
                    command: form.command || '',
                    url: form.url || '',
                    enabled: true,
                }),
            });
            if (!res.ok) {
                this.showToast('服务器添加失败');
                return;
            }
            this.closeManagementDrawer();
            await this.loadManagementSection('mcp');
        },

        openKnowledgeDrawer(item = null) {
            this.managementDrawer = {
                show: true,
                kind: 'knowledge',
                title: item ? '编辑知识' : '新建知识',
                form: item ? { ...item } : { title: '', domain: 'general', summary: '', content: '' },
            };
        },

        async saveKnowledgeItem() {
            const form = this.managementDrawer.form || {};
            const payload = {
                title: form.title || '',
                domain: form.domain || 'general',
                summary: form.summary || '',
                content: form.content || '',
                tags: form.tags || [],
            };
            const url = form.id ? `/api/management/knowledge/${encodeURIComponent(form.id)}` : '/api/management/knowledge';
            const method = form.id ? 'PATCH' : 'POST';
            const res = await fetch(url, {
                method,
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            if (!res.ok) {
                this.showToast('知识保存失败');
                return;
            }
            this.closeManagementDrawer();
            await this.loadManagementSection('knowledge');
        },

        async deprecateKnowledge(item) {
            if (!confirm(`确定废弃知识「${item.title}」？`)) return;
            await fetch(`/api/management/knowledge/${encodeURIComponent(item.id)}/deprecate`, { method: 'POST' });
            await this.loadManagementSection('knowledge');
        },

        async restoreKnowledge(item) {
            await fetch(`/api/management/knowledge/${encodeURIComponent(item.id)}/restore`, { method: 'POST' });
            await this.loadManagementSection('knowledge');
        },

        async deleteKnowledge(item) {
            if (!confirm(`确定删除知识「${item.title}」？此操作不可撤销。`)) return;
            const res = await fetch(`/api/management/knowledge/${encodeURIComponent(item.id)}`, { method: 'DELETE' });
            if (!res.ok) {
                this.showToast('删除失败');
                return;
            }
            await this.loadManagementSection('knowledge');
        },

        openMemoryDrawer(item = null) {
            const sourceIds = item?.source_evidence_ids || [];
            this.managementDrawer = {
                show: true,
                kind: 'memory',
                title: item ? '编辑记忆' : '新建记忆',
                form: item ? {
                    ...item,
                    memory_type: item.type || item.memory_type || 'workflow_pattern',
                    reason: item.reason || '',
                    review_note: item.review_note || '',
                    needs_review: !!item.needs_review,
                    dedup_key: item.dedup_key || '',
                    source_evidence_ids_text: Array.isArray(sourceIds) ? sourceIds.join('\n') : String(sourceIds || ''),
                } : {
                    summary: '',
                    memory_type: 'workflow_pattern',
                    text: '',
                    reason: '',
                    review_note: '',
                    needs_review: false,
                    dedup_key: '',
                    source_evidence_ids_text: '',
                },
            };
        },

        _memorySourceEvidenceIds(form) {
            if (form.source_evidence_ids_text === undefined && Array.isArray(form.source_evidence_ids)) {
                return form.source_evidence_ids;
            }
            return String(form.source_evidence_ids_text || '')
                .split(/[\n,]/)
                .map(v => v.trim())
                .filter(Boolean);
        },

        _memoryReviewPayload(form) {
            return {
                reason: form.reason || '',
                source_evidence_ids: this._memorySourceEvidenceIds(form),
                needs_review: !!form.needs_review,
                review_note: form.review_note || '',
                dedup_key: form.dedup_key || '',
            };
        },

        async saveMemoryCandidate() {
            const form = this.managementDrawer.form || {};
            const res = await fetch('/api/management/memory', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    summary: form.summary || '',
                    memory_type: form.memory_type || 'workflow_pattern',
                    text: form.text || '',
                    ...this._memoryReviewPayload(form),
                }),
            });
            if (!res.ok) {
                this.showToast('记忆保存失败');
                return;
            }
            this.closeManagementDrawer();
            await this.loadManagementSection('memory');
        },

        async updateMemory() {
            const form = this.managementDrawer.form || {};
            const res = await fetch(`/api/management/memory/${encodeURIComponent(form.id)}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    summary: form.summary || '',
                    memory_type: form.memory_type || form.type || 'workflow_pattern',
                    text: form.text || '',
                    domain: form.domain || 'general',
                    tags: form.tags || [],
                    ...this._memoryReviewPayload(form),
                }),
            });
            if (!res.ok) {
                this.showToast('记忆更新失败');
                return;
            }
            this.closeManagementDrawer();
            await this.loadManagementSection('memory');
        },

        async confirmMemoryCandidate(item) {
            await fetch(`/api/management/memory/${encodeURIComponent(item.id)}/confirm`, { method: 'POST' });
            await this.loadManagementSection('memory');
        },

        async rejectMemoryCandidate(item) {
            await fetch(`/api/management/memory/${encodeURIComponent(item.id)}/reject`, { method: 'POST' });
            await this.loadManagementSection('memory');
        },

        async deprecateMemory(item) {
            await fetch(`/api/management/memory/${encodeURIComponent(item.id)}/deprecate`, { method: 'POST' });
            await this.loadManagementSection('memory');
        },

        async promoteMemory(item) {
            const title = item.summary || (item.text || '').slice(0, 40) || '晋升知识';
            const res = await fetch(`/api/management/memory/${encodeURIComponent(item.id)}/promote`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ title, summary: item.summary || '' }),
            });
            if (!res.ok) {
                this.showToast('提升为知识失败');
                return;
            }
            await this.loadManagementSection('memory');
        },

        async deleteMemory(item) {
            if (!confirm(`确定删除记忆「${item.summary || item.text || item.id}」？`)) return;
            const res = await fetch(`/api/management/memory/${encodeURIComponent(item.id)}`, { method: 'DELETE' });
            if (!res.ok) {
                this.showToast('只能删除候选或已拒绝的记忆');
                return;
            }
            await this.loadManagementSection('memory');
        },

        async extractMemoryCandidates() {
            const hasSavedSession = this.currentSessionId && this.currentSessionId !== '_pending_';
            if (!hasSavedSession) {
                this.showToast('请先打开一个会话');
                return;
            }
            const res = await fetch('/api/management/memory/extract', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ session_id: this.currentSessionId }),
            });
            if (!res.ok) {
                this.showToast('记忆提取失败');
                return;
            }
            const data = await res.json();
            this.showToast(`已创建 ${data.created || 0} 条候选记忆`);
            await this.loadManagementSection('memory');
        },

        async loadMemorySources(item) {
            this.managementCenter.memorySources = { memory_id: item.id, sources: [] };
            try {
                const res = await fetch(`/api/management/memory/${encodeURIComponent(item.id)}/sources`);
                if (!res.ok) {
                    this.showToast('来源证据加载失败');
                    return;
                }
                this.managementCenter.memorySources = await res.json();
                const count = (this.managementCenter.memorySources.sources || []).length;
                this.showToast(`来源证据 ${count} 条`);
            } catch (e) {
                this.managementCenter.memorySources = { memory_id: item.id, sources: [] };
                this.showToast('来源证据加载失败');
            }
        },

        async searchEvidence() {
            const q = encodeURIComponent(this.managementCenter.evidenceQuery || '');
            const res = await fetch(`/api/management/evidence/search?q=${q}`);
            this.managementCenter.evidence = res.ok ? await res.json() : [];
        },

        async indexEvidence() {
            if (!this.currentSessionId) {
                this.showToast('请先打开一个会话');
                return;
            }
            const res = await fetch('/api/management/evidence/index', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ session_id: this.currentSessionId }),
            });
            if (!res.ok) {
                this.showToast('证据索引失败');
                return;
            }
            await this.searchEvidence();
        },

        async globalManagementSearch() {
            const q = encodeURIComponent(this.managementCenter.globalQuery || '');
            const res = await fetch(`/api/management/search?q=${q}`);
            this.managementCenter.globalResults = res.ok ? await res.json() : { knowledge: [], memory: [], evidence: [] };
        },

        // --- Sessions ---

        async loadSessions() {
            try {
                const res = await fetch('/api/sessions');
                this.sessions = await res.json();
                this.connectionError = '';
            } catch (e) {
                this.connectionError = '加载会话失败';
            }
        },

        async compactContext() {
            if (!this.currentSessionId || this.isCompact) return;
            this.compactDialog = { show: true, focus: '', loading: false };
        },

        async doCompact() {
            this.compactDialog.loading = true;
            this.isCompact = true;
            const sessionId = this.currentSessionId;
            const state = this._getSessionState(sessionId);
            try {
                const body = { session_id: sessionId };
                if (this.compactDialog.focus.trim()) body.focus = this.compactDialog.focus.trim();
                const res = await fetch('/api/compact', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body),
                });
                const data = await res.json();
                if (res.ok) {
                    state.turns.push({
                        role: 'assistant',
                        content: data.message || '上下文已压缩。',
                        ts: Date.now(),
                    });
                } else {
                    state.turns.push({
                        role: 'assistant',
                        content: `压缩失败：${data.error || '未知错误'}`,
                        ts: Date.now(),
                    });
                }
            } catch (e) {
                state.turns.push({
                    role: 'assistant',
                    content: `压缩失败：${e.message}`,
                    ts: Date.now(),
                });
            }
            if (this.currentSessionId === sessionId) this.turns = [...state.turns];
            this.isCompact = false;
            this.compactDialog.show = false;
        },

        async rewindMessage(roundIndex) {
            if (!this.currentSessionId || this.currentSessionId === '_pending_') return;
            if (!confirm('回退到这条消息之前？该消息及之后的所有内容将被移除，消息内容将填入输入框供编辑重发。')) return;
            await this._doRewind(roundIndex);
        },

        async showRewindDialog() {
            if (!this.currentSessionId || this.currentSessionId === '_pending_') return;
            this.rewindModal = { show: true, rounds: [], selectedRound: null, loading: true };
            try {
                const res = await fetch(`/api/sessions/${this.currentSessionId}/rewind-info`);
                if (res.ok) {
                    const data = await res.json();
                    this.rewindModal.rounds = (data.rounds || []).map(r => ({
                        ...r,
                        user_preview: r.user_text || r.user_preview || '',
                        assistant_preview: r.assistant_summary || r.assistant_preview || '',
                    }));
                }
            } catch {}
            this.rewindModal.loading = false;
        },

        async doRewind() {
            if (!this.rewindModal.selectedRound) return;
            const roundNum = this.rewindModal.selectedRound;
            this.rewindModal.show = false;
            await this._doRewind(roundNum);
        },

        async _doRewind(roundIndex) {
            try {
                const res = await fetch(`/api/sessions/${this.currentSessionId}/rewind`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ round: roundIndex }),
                });
                const data = await res.json();
                if (res.ok) {
                    const sid = this.currentSessionId;
                    delete this._sessionStates[sid];
                    this.currentSessionId = null;
                    await this.switchSession(sid);
                    if (data.user_message) {
                        this.inputText = data.user_message;
                    }
                    this.showToast(`已回滚到 Round ${roundIndex}`);
                } else {
                    alert(data.error || '回退失败');
                }
            } catch (e) {
                alert('回退失败：' + e.message);
            }
        },

        showToast(message) {
            this.toastMessage = message;
            clearTimeout(this._toastTimer);
            this._toastTimer = setTimeout(() => { this.toastMessage = ''; }, 3000);
        },

        _startThinkingCycle(turn) {
            this._stopThinkingCycle();
            this._thinkingStateIndex = 0;
            this._thinkingTimer = setInterval(() => {
                this._thinkingStateIndex = (this._thinkingStateIndex + 1) % this._thinkingStates.length;
                turn.thinkingText = this._thinkingStates[this._thinkingStateIndex];
            }, 2000);
        },

        _stopThinkingCycle() {
            if (this._thinkingTimer) {
                clearInterval(this._thinkingTimer);
                this._thinkingTimer = null;
            }
        },

        async newSession() {
            if (this.isLoading && !confirm('任务正在运行，确认新建会话？')) return;
            this._saveCurrentState();
            this._stopRunObserver(this.currentSessionId);
            this._sessionViewGeneration += 1;
            this.currentSessionId = null;
            this.sessionReadOnly = false;
            this._trustRequestGeneration += 1;
            this.activeProjectName = '';
            this.analysisState = null;
            this.trustView = null;
            this.trustLoading = false;
            this.trustError = '';
            this.sessionArtifacts = [];
            this.lastWorkbenchResult = null;
            this.turns = [];
            this.isLoading = false;
            this.tokenPct = 0;
            this.isCompact = false;
            this._syncSessionUrl(null);
        },

        async switchSession(sessionId) {
            if (sessionId === this.currentSessionId) {
                this._syncSessionUrl(sessionId);
                this._watchRunState(sessionId, this._getSessionState(sessionId));
                return;
            }
            // Save current session state (allows background SSE to keep running)
            this._saveCurrentState();
            this._stopRunObserver(this.currentSessionId);
            const viewGeneration = ++this._sessionViewGeneration;
            this.currentSessionId = sessionId;
            this._trustRequestGeneration += 1;
            this.trustView = null;
            this.trustLoading = false;
            this.trustError = '';
            this._syncSessionUrl(sessionId);
            this._restoreState(sessionId);
            this.activeProjectName = '';
            this.lastWorkbenchResult = null;

            const state = this._getSessionState(sessionId);
            // Cached history is not current history. One public snapshot owns
            // both saved replies and confirmation recovery, unless local SSE
            // still owns this session's in-progress reply.
            const sess = this.sessions.find(s => s.session_id === sessionId);
            this.activeProjectName = sess?.project_name || '';
            if (!state._localStreamActive) {
                try { await this._loadObservedSession(sessionId, state); }
                catch {
                    if (this.currentSessionId === sessionId && this._sessionViewGeneration === viewGeneration)
                        this.connectionError = '加载会话失败';
                    return false;
                }
            }
            if (this.currentSessionId !== sessionId || this._sessionViewGeneration !== viewGeneration) return;
            this._watchRunState(sessionId, state);
            await Promise.all([
                this.loadAnalysisState(sessionId),
                this.loadTrustView(sessionId),
                this.loadSessionArtifacts(sessionId),
                this.loadTasks(),
            ]);
            this._scrollToBottom();
        },

        async deleteSession(sessionId) {
            if (!confirm('确认删除此会话？')) return;
            const res = await fetch(`/api/sessions/${sessionId}`, { method: 'DELETE' });
            // Immediately remove from local sessions array for instant UI update
            this.sessions = this.sessions.filter(s => s.session_id !== sessionId);
            this._stopRunObserver(sessionId);
            delete this._sessionStates[sessionId];
            if (this.currentSessionId === sessionId) {
                this.currentSessionId = null;
                this._trustRequestGeneration += 1;
                this.turns = [];
                this.isLoading = false;
                this.tokenPct = 0;
                this.trustView = null;
                this.trustLoading = false;
                this.trustError = '';
            }
            // Also refresh from server to ensure consistency
            await this.loadSessions();
        },

        // --- Objects ---

        async loadProjects() {
            try {
                const res = await fetch('/api/projects');
                this.projects = await res.json();
            } catch {}
        },

        async createProject() {
            const name = this.newProjectName.trim();
            if (!name) return;
            try {
                const res = await fetch('/api/projects', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ name }),
                });
                if (res.ok) {
                    this.newProjectName = '';
                    this.showNewProjectForm = false;
                    await this.loadProjects();
                } else {
                    const data = await res.json();
                    alert(data.error || 'Failed to create project');
                }
            } catch {}
        },

        async deleteProject(projectName) {
            if (!confirm(`确认删除项目 "${projectName}" 并解除所有会话绑定？`)) return;
            try {
                const res = await fetch(`/api/projects/${encodeURIComponent(projectName)}`, { method: 'DELETE' });
                if (res.ok) {
                    await this.loadProjects();
                    await this.loadSessions();
                } else {
                    const data = await res.json();
                    alert(data.error || 'Failed');
                }
            } catch {}
        },

        async renameProject(projectName) {
            const newName = prompt(`将 "${projectName}" 重命名为：`, projectName);
            if (!newName || newName === projectName) return;
            try {
                const res = await fetch(`/api/projects/${encodeURIComponent(projectName)}/rename`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ new_name: newName }),
                });
                if (res.ok) {
                    await this.loadProjects();
                    await this.loadSessions();
                } else {
                    const data = await res.json();
                    alert(data.error || 'Rename failed');
                }
            } catch (e) {
                alert('Rename failed: ' + e.message);
            }
            this.activePopover = null;
        },

        async bindSessionToProject(sessionId, projectName) {
            if (!projectName) {
                // Show project selection modal
                this._bindModal = { show: true, sessionId };
                this.activePopover = null;
                return;
            }
            try {
                const res = await fetch('/api/projects/bind', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ session_id: sessionId, name: projectName }),
                });
                const data = await res.json();
                if (res.ok) {
                    await this.loadSessions();
                    await this.loadProjects();
                    if (this.currentSessionId === sessionId) {
                        this.activeProjectName = projectName;
                    }
                } else {
                    alert(data.error || 'Bind failed');
                }
            } catch (e) {
                alert('Bind failed: ' + e.message);
            }
            this.activePopover = null;
        },

        async unbindSession(sessionId) {
            try {
                const res = await fetch('/api/projects/unbind', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ session_id: sessionId }),
                });
                const data = await res.json();
                if (res.ok) {
                    await this.loadSessions();
                    await this.loadProjects();
                    if (this.currentSessionId === sessionId) {
                        this.activeProjectName = '';
                    }
                } else {
                    alert(data.error || 'Unbind failed');
                }
            } catch (e) {
                alert('Unbind failed: ' + e.message);
            }
            this.activePopover = null;
        },

        toggleProject(projectName) {
            this.expandedProjects[projectName] = !this.expandedProjects[projectName];
        },

        isProjectExpanded(projectName) {
            return !!this.expandedProjects[projectName];
        },

        // --- Artifacts ---

        async showSessionArtifacts(sessionId) {
            this.activePopover = null;
            try {
                const res = await fetch(`/api/sessions/${sessionId}/artifacts-list`);
                const items = await res.json();
                this.artifactsModal = { show: true, sessionId, items };
            } catch {
                this.artifactsModal = { show: true, sessionId, items: [] };
            }
        },

        async loadSessionArtifacts(sessionId = this.currentSessionId) {
            if (!sessionId || sessionId === '_pending_') {
                this.sessionArtifacts = [];
                return;
            }
            if (sessionId !== this.currentSessionId) return;
            try {
                const res = await fetch(`/api/sessions/${sessionId}/artifacts-list`);
                const artifacts = res.ok ? await res.json() : [];
                if (sessionId === this.currentSessionId) {
                    this.sessionArtifacts = artifacts;
                    this.turns = [...this.turns];
                }
            } catch {
                if (sessionId === this.currentSessionId) this.sessionArtifacts = [];
            }
        },

        async deleteArtifactFromModal(index) {
            if (!confirm('确认删除此产出物？')) return;
            try {
                await fetch(`/api/sessions/${this.artifactsModal.sessionId}/artifacts/${index}`, { method: 'DELETE' });
                this.artifactsModal.items.splice(index, 1);
            } catch (e) {
                alert('Delete failed: ' + e.message);
            }
        },

        async exportSession(sessionId, format = 'html') {
            this.activePopover = null;
            await this.exportConversation(format, sessionId);
        },

        async loadAnalysisState(sessionId = this.currentSessionId) {
            if (!sessionId || sessionId === '_pending_') {
                this.analysisState = null;
                return;
            }
            if (sessionId !== this.currentSessionId) return;
            try {
                const res = await fetch(`/api/sessions/${sessionId}/analysis`);
                const analysisState = res.ok ? await res.json() : null;
                if (sessionId === this.currentSessionId) this.analysisState = analysisState;
            } catch {
                if (sessionId === this.currentSessionId) this.analysisState = null;
            }
        },

        async loadTrustView(sessionId = this.currentSessionId) {
            if (!sessionId || sessionId === '_pending_') {
                this._trustRequestGeneration += 1;
                this.trustView = null;
                this.trustLoading = false;
                this.trustError = '';
                return;
            }
            if (sessionId !== this.currentSessionId) return;
            const requestGeneration = ++this._trustRequestGeneration;
            this.trustLoading = true;
            this.trustError = '';
            try {
                const res = await fetch(`/api/sessions/${sessionId}/trust`);
                if (!res.ok) throw new Error('Trust inspector load failed');
                const data = await res.json();
                if (requestGeneration === this._trustRequestGeneration && sessionId === this.currentSessionId) {
                    this.trustView = data;
                    this.trustError = '';
                }
            } catch {
                if (requestGeneration === this._trustRequestGeneration && sessionId === this.currentSessionId) {
                    this.trustView = null;
                    this.trustError = 'Trust status unavailable';
                }
            } finally {
                if (requestGeneration === this._trustRequestGeneration && sessionId === this.currentSessionId) {
                    this.trustLoading = false;
                }
            }
        },

        inflightReply(turn) {
            const state = this._sessionStates[this.currentSessionId];
            const reply = this.trustView?.inflight_reply;
            if (!reply || !state || state.runStatus !== 'running' || state.runId !== reply.turn_id) return '';
            return state.turns.at(-1) === turn && !turn.replyId && !turn.content ? reply.content : '';
        },

        renderInflightReply(turn) {
            return this.renderMarkdown(this.inflightReply(turn), {
                acceptedChartArtifacts: this.trustView?.inflight_reply?.artifacts || [],
            });
        },

        async _refreshCompletedSession(sessionId) {
            if (!sessionId || sessionId === '_pending_') return false;
            const updates = [this.loadSessions()];
            if (sessionId === this.currentSessionId) {
                updates.push(this.loadTrustView(sessionId), this.loadAnalysisState(sessionId),
                    this.loadSessionArtifacts(sessionId), this.loadTasks());
            }
            await Promise.all(updates);
            return sessionId === this.currentSessionId;
        },

        openWorkbenchDrawer() {
            this.trustInspectorCollapsed = false;
            this.workbenchDrawerOpen = true;
            this.$nextTick(() => this.$refs.workbenchClose.focus());
        },

        closeWorkbenchDrawer(restoreFocus = true) {
            this.workbenchDrawerOpen = false;
            if (restoreFocus) this.$nextTick(() => this.$refs.workbenchOpener.focus());
        },

        trapWorkbenchFocus(event) {
            if (!this.workbenchDrawerOpen) return;
            const controls = Array.from(this.$refs.workbenchPanel.querySelectorAll(
                'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])'
            )).filter(el => el.getClientRects().length);
            const first = controls[0], last = controls[controls.length - 1];
            if (event.shiftKey && document.activeElement === first) {
                event.preventDefault();
                last.focus();
            } else if (!event.shiftKey && document.activeElement === last) {
                event.preventDefault();
                first.focus();
            }
        },

        verifiedConclusions() {
            return this.trustView?.workbench?.verified_conclusions || [];
        },

        verifiedTotal() {
            return Number(this.trustView?.workbench?.verified_total || 0);
        },

        pendingFindings() {
            const list = this.trustView?.workbench?.pending_findings;
            return Array.isArray(list) ? list : [];
        },

        canCollapseList(key, defaultLimit = 6) {
            const current = Number(this.expandedListCounts[key] || defaultLimit);
            return current > defaultLimit;
        },

        visibleListItems(key, items, defaultLimit = 6) {
            const list = Array.isArray(items) ? items : [];
            const visible = Number(this.expandedListCounts[key] || defaultLimit);
            return list.slice(0, Math.max(0, visible));
        },

        hiddenListCount(key, items, defaultLimit = 6) {
            const list = Array.isArray(items) ? items : [];
            return Math.max(0, list.length - this.visibleListItems(key, list, defaultLimit).length);
        },

        showMoreListItems(key, items, step = 6, defaultLimit = 6) {
            const list = Array.isArray(items) ? items : [];
            const current = Number(this.expandedListCounts[key] || defaultLimit);
            this.expandedListCounts = {
                ...this.expandedListCounts,
                [key]: Math.min(list.length, current + step),
            };
        },

        collapseListItems(key) {
            const next = { ...this.expandedListCounts };
            delete next[key];
            this.expandedListCounts = next;
        },

        formatRiskMessage(message) {
            const text = String(message || '');
            const exact = {
                'Correlation does not imply causation': '相关性不代表因果关系',
                'No dimension column was identified': '未识别到可用于分组拆解的维度字段',
                'No metric column was identified': '未识别到可用于指标分析的数值指标字段',
                'Descriptive trend only unless supported by experimental evidence': '仅能做描述性趋势分析，除非有实验或准实验设计支持',
                'Comparison quality depends on period comparability and seasonality': '对比质量取决于两个周期是否可比，以及是否受季节性影响',
                'Requires stable user IDs and event history': '需要稳定的用户 ID 和完整事件历史',
                'Requires valid event steps or aggregate funnel columns': '需要有效的步骤事件，或已经汇总好的漏斗字段',
            };
            if (exact[text]) return exact[text];
            if (text.includes('Data is aggregate grain and missing user or entity id columns')) {
                return '当前数据粒度偏汇总，缺少稳定的用户或实体 ID，不能直接做用户级留存判断';
            }
            if (text.includes('100% missing values')) {
                return text.replace('Column', '字段').replace('has 100% missing values', '完全为空');
            }
            if (text.includes('Requires confirmation before treating as a dimension')) {
                return '该字段是否能作为维度需要先确认业务含义';
            }
            return text;
        },

        formatWorkbenchText(value, category = '') {
            const text = String(value || '');
            const labels = {
                confidence: { host_verified: '回执已核实' },
                route: {
                    trend: '趋势分析',
                    period_compare: '周期对比',
                    correlation: '相关性分析',
                    rate_analysis: '比率分析',
                },
                kind: { route: '推荐分析方向', data_gap: '数据缺口' },
                verification: { not_run: '尚未验证' },
                data: { 'Grain not identified': '未识别数据粒度' },
            };
            const translated = labels[category]?.[text];
            if (translated) return translated;
            return category === 'risk' || category === 'data'
                ? this.formatRiskMessage(text)
                : text;
        },

        trustStatusLabel(status) {
            const labels = {
                empty: '空',
                clear: '无需确认',
                needs_confirmation: '待确认',
                not_run: '尚未验证',
                ready: '就绪',
                ready_with_notes: '可用，有说明',
                ready_with_warnings: '有提醒',
                pass: '通过',
                pass_with_downgrades: '有降级',
                fail: '失败',
                blocked: '阻塞',
                warning: '提醒',
                proposed: '待验证',
                supported: '支持',
                inconclusive: '不确定',
                weakened: '减弱',
                unsupported_by_data: '数据不支持',
                confirmed: '已确认',
                resolved: '已处理',
                linked: '已关联',
                possibly_linked: '可能关联',
                user_scoped_latest_only: '用户选择',
                available: '可用',
                used: '本次使用',
                not_needed: '本次不需要',
                needs_decision: '需要你选择',
                unavailable: '暂不可用',
                excluded: '已排除',
                unknown: '未知',
            };
            return labels[status || 'unknown'] || labels.unknown;
        },

        trustHelpText(topic) {
            if (topic === 'outputs') {
                return '本会话可导出的对话和已生成产出物，可用于复核、归档和分享。';
            }
            return '';
        },

        trustStatusClass(status) {
            const classes = {
                clear: 'trust-pill-ok',
                needs_confirmation: 'trust-pill-warn',
                not_run: 'trust-pill-muted',
                ready: 'trust-pill-ok',
                ready_with_notes: 'trust-pill-warn',
                ready_with_warnings: 'trust-pill-warn',
                pass: 'trust-pill-ok',
                pass_with_downgrades: 'trust-pill-warn',
                warning: 'trust-pill-warn',
                proposed: 'trust-pill-muted',
                supported: 'trust-pill-ok',
                inconclusive: 'trust-pill-warn',
                weakened: 'trust-pill-warn',
                unsupported_by_data: 'trust-pill-blocked',
                confirmed: 'trust-pill-ok',
                resolved: 'trust-pill-ok',
                linked: 'trust-pill-ok',
                possibly_linked: 'trust-pill-warn',
                user_scoped_latest_only: 'trust-pill-ok',
                available: 'trust-pill-ok',
                used: 'trust-pill-ok',
                not_needed: 'trust-pill-muted',
                needs_decision: 'trust-pill-warn',
                unavailable: 'trust-pill-blocked',
                excluded: 'trust-pill-muted',
                fail: 'trust-pill-blocked',
                blocked: 'trust-pill-blocked',
                empty: 'trust-pill-muted',
                unknown: 'trust-pill-muted',
            };
            return classes[status || 'unknown'] || classes.unknown;
        },

        async resetAnalysisState() {
            if (!this.currentSessionId || this.currentSessionId === '_pending_') return;
            if (!confirm('确认重置此会话的分析状态？对话和产出物将保留。')) return;
            const res = await fetch(`/api/sessions/${this.currentSessionId}/analysis/reset`, { method: 'POST' });
            if (res.ok) this.analysisState = await res.json();
        },

        async exportConversation(format = 'html', sessionId = this.currentSessionId) {
            if (!sessionId || sessionId === '_pending_') return;
            const res = await fetch(`/api/sessions/${sessionId}/export?format=${format}`);
            const result = await res.json();
            this.lastWorkbenchResult = result;
            await this.loadSessionArtifacts(sessionId);
            this._openArtifactResult(result);
        },

        _openArtifactResult(result) {
            const path = result && (result.artifact_path || result.fallback_artifact_path);
            if (path) window.open(this.artifactUrl(path), '_blank');
        },

        // --- Tasks ---

        async loadTasks() {
            try {
                const query = this.currentSessionId && this.currentSessionId !== '_pending_' ? `?session_id=${encodeURIComponent(this.currentSessionId)}` : '';
                const res = await fetch('/api/tasks' + query);
                const newTasks = await res.json();
                this.tasks = [...newTasks];
                // Progress is a read-only projection; expansion belongs to the user.
                this._updateTaskPollInterval();
            } catch (e) {
                console.warn('loadTasks failed:', e);
            }
        },

        _desiredTaskPollMs() {
            if (!this.currentSessionId || this.currentSessionId === '_pending_') return 0;
            if (this.activeTasks.some(t => t.status === 'in_progress')) return 5000;
            if (this.activeTasks.some(t => t.status === 'pending')) return 30000;
            return 0;
        },

        _updateTaskPollInterval() {
            const desired = this._desiredTaskPollMs();
            if (this._taskPollMs === desired) return;
            clearInterval(this._taskPollInterval);
            this._taskPollInterval = null;
            this._taskPollMs = desired;
            if (desired > 0) {
                this._taskPollInterval = setInterval(() => {
                    if (!document.hidden && this.currentSessionId && this.currentSessionId !== '_pending_') {
                        this.loadTasks();
                    }
                }, desired);
            }
        },

        _debouncedLoadTasks() {
            clearTimeout(this._taskDebounceTimer);
            this._taskDebounceTimer = setTimeout(() => this.loadTasks(), 300);
        },


        toggleTask(taskId) {
            this.expandedTasks[taskId] = !this.expandedTasks[taskId];
        },

        isTaskExpanded(taskId) {
            return !!this.expandedTasks[taskId];
        },

        // --- Popover ---

        popoverPos: { top: 0, left: 0, right: 0, align: 'left' },

        togglePopover(id, event) {
            if (event) event.stopPropagation();
            if (this.activePopover === id) {
                this.activePopover = null;
                return;
            }
            this.activePopover = id;
            const btn = event && event.currentTarget;
            if (btn) {
                const rect = btn.getBoundingClientRect();
                const isRight = btn.closest('[data-popover-right]');
                const viewportHeight = window.innerHeight;
                const _pos = (top) => ({
                    top, left: Math.round(rect.left),
                    right: Math.round(window.innerWidth - rect.right),
                    align: isRight ? 'right' : 'left',
                });
                // Default: position below button
                this.popoverPos = _pos(Math.round(rect.bottom + 4));
                // Wait for Alpine to render popover content, then flip above if it overflows
                setTimeout(() => {
                    const el = document.getElementById('global-popover');
                    if (!el) return;
                    const ph = el.offsetHeight;
                    if (ph === 0) return;
                    if (rect.bottom + 4 + ph > viewportHeight - 8) {
                        this.popoverPos = _pos(Math.max(4, Math.round(rect.top - ph - 4)));
                    }
                }, 50);
            }
        },

        // --- Rewind (toolbar alias) ---

        async rewindToRound(roundIndex) {
            return this.rewindMessage(roundIndex);
        },

        // --- Chat ---

        async sendMessage() {
            let text = this.inputText.trim();
            if (this.sessionReadOnly || this.isLoading || this.isUploading || (!text && !this.uploadedFiles.length)) return;
            const attachedUploads = this.uploadedFiles.map(file => ({
                upload_id: file.upload_id,
                filename: file.filename,
            }));
            // Auto-attach file references if files were uploaded
            if (attachedUploads.length) {
                const existingLines = new Set(text.split(/\r?\n/).map(line => line.trim()));
                const missingFileRefs = [];
                for (const file of attachedUploads) {
                    const fileRef = `分析文件: ${file.filename}`;
                    if (existingLines.has(fileRef)) continue;
                    existingLines.add(fileRef);
                    missingFileRefs.push(fileRef);
                }
                if (missingFileRefs.length) {
                    const fileRefs = missingFileRefs.join('\n');
                    text = text ? `${text}\n${fileRefs}` : fileRefs;
                }
            }
            this.inputText = '';
            this.connectionError = '';

            // Ensure we have a session
            if (!this.currentSessionId) {
                this.currentSessionId = '_pending_';
            }

            // Save state before modifying (in case we switch away during SSE)
            this._saveCurrentState();
            const state = this._getSessionState(this.currentSessionId);
            state._interrupted = false;
            state.runStatus = 'running';
            state.runId = null;
            state._localRunId = null;
            state.runGeneration = (state.runGeneration || 0) + 1;
            state._localStreamActive = true;
            state._historyRunKey = null;
            state.isLoading = true;
            const runGeneration = state.runGeneration;
            this._trustRequestGeneration += 1;
            this.trustView = null;
            this.trustError = '';

            state.turns.push({ role: 'user', content: text, roundIndex: this._countUserTurns(state.turns) + 1 });
            state.turns.push({
                role: 'assistant', content: '', toolCalls: [], artifacts: [],
                confirmation: null, isThinking: true, isResponding: true, thinkingText: '思考中...', _copied: false,
            });
            const turn = state.turns[state.turns.length - 1];

            // Sync to reactive properties
            this.turns = [...state.turns];
            this.isLoading = true;
            this._scrollToBottom();

            // Capture session ID for this SSE connection
            const sseSessionId = this.currentSessionId;
            let completedSessionId = sseSessionId;

            try {
                const body = { message: text };
                if (sseSessionId && sseSessionId !== '_pending_') body.session_id = sseSessionId;
                if (this.modelName) body.model_id = this.modelName;
                if (attachedUploads.length) body.uploads = attachedUploads;
                const response = await fetch('/api/chat', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body),
                });
                // A fetch response exposes headers before its SSE body.  Use
                // the server-issued id as the authoritative migration path;
                // `turn_start` remains the compatibility path for older
                // servers, but no longer gates the workbench on event timing.
                const responseSessionId = response.headers.get('X-Data-Agent-Session-Id');
                let effectiveSessionId = sseSessionId;
                if (sseSessionId === '_pending_' && responseSessionId) {
                    const pendingState = this._sessionStates['_pending_'] || state;
                    delete this._sessionStates['_pending_'];
                    this._sessionStates[responseSessionId] = pendingState;
                    if (this.currentSessionId === '_pending_') {
                        this.currentSessionId = responseSessionId;
                        this._syncSessionUrl(responseSessionId);
                    }
                    effectiveSessionId = responseSessionId;
                }
                if (!response.ok) {
                    const errData = await response.json().catch(() => ({ error: response.statusText }));
                    state.runStatus = response.status === 409 ? 'running' : 'failed';
                    if (response.status === 409) this._watchRunState(effectiveSessionId, state);
                    throw new Error(errData.error || `HTTP ${response.status}`);
                }
                if (attachedUploads.length) {
                    const acceptedIds = new Set(attachedUploads.map(file => file.upload_id));
                    this.uploadedFiles = this.uploadedFiles.filter(file => !acceptedIds.has(file.upload_id));
                }
                completedSessionId = await this._processSSE(response, turn, state, effectiveSessionId) || effectiveSessionId;
            } catch (e) {
                turn.isThinking = false;
                if (!['running', 'cancelling'].includes(state.runStatus)) turn.isResponding = false;
                turn.content += `\n\n**Connection error:** ${e.message}`; // i18n: Connection error
                this.connectionError = e.message;
            } finally {
                if (state.runGeneration !== runGeneration) return;
                if (!state._localRunId) state._interruptPending = false;
                state._localStreamActive = false;
                if (!['running', 'cancelling'].includes(state.runStatus)) {
                    state.isLoading = false;
                    if (this.currentSessionId === completedSessionId) {
                        this.isLoading = false;
                        this.turns = [...state.turns];
                    }
                }
                await this.loadSessions();
                await this.loadTasks();
                if (completedSessionId === this.currentSessionId) {
                    this._watchRunState(completedSessionId, state, state.isLoading);
                    await Promise.all([
                        this.loadAnalysisState(completedSessionId),
                        this.loadSessionArtifacts(completedSessionId),
                    ]);
                }
                requestAnimationFrame(() => {
                    const el = document.getElementById('messages-container');
                    if (el) this._renderMermaidInElement(el);
                });
            }
        },

        // --- Confirmation helpers ---

        _initConfirmationState() {
            return {
                freeText: '',
                selectedOptions: [],
                currentStep: 0,
                answers: [],
            };
        },

        _isMultiQuestion(confirmation) {
            if (!confirmation || !confirmation.context) return false;
            try {
                const parsed = JSON.parse(confirmation.context);
                return Array.isArray(parsed) && parsed.length > 0 && !!parsed[0].question;
            } catch { return false; }
        },

        _parseMultiQuestions(confirmation) {
            try { return JSON.parse(confirmation.context); }
            catch { return []; }
        },

        _toggleMultiSelect(confirmationState, value) {
            const idx = confirmationState.selectedOptions.indexOf(value);
            if (idx >= 0) confirmationState.selectedOptions.splice(idx, 1);
            else confirmationState.selectedOptions.push(value);
        },

        _isOptionSelected(confirmationState, value) {
            return confirmationState.selectedOptions.includes(value);
        },

        _toggleSingleOption(confirmationState, value) {
            confirmationState.selectedOptions =
                confirmationState.selectedOptions.includes(value) ? [] : [value];
            confirmationState.freeText = '';
        },

        _submitSingleAnswer(confirmation, confirmationState) {
            let answer;
            if (confirmationState.selectedOptions.length > 0) {
                answer = confirmationState.selectedOptions.join(', ');
            } else if (confirmationState.freeText.trim()) {
                answer = confirmationState.freeText.trim();
            } else {
                answer = 'skipped';
            }
            return answer;
        },

        _submitMultiQuestionStep(confirmation, confirmationState, question) {
            const stepAnswer = {
                question_id: question.question_id,
                question: question.question,
                answer: '',
                is_free_input: false,
            };
            if (confirmationState.selectedOptions.length > 0) {
                stepAnswer.answer = question.multi_select ? [...confirmationState.selectedOptions] : confirmationState.selectedOptions[0];
                stepAnswer.is_free_input = false;
            } else if (confirmationState.freeText.trim()) {
                stepAnswer.answer = confirmationState.freeText.trim();
                stepAnswer.is_free_input = true;
            } else {
                stepAnswer.answer = 'skipped';
            }
            confirmationState.answers.push(stepAnswer);
            confirmationState.selectedOptions = [];
            confirmationState.freeText = '';
            confirmationState.currentStep++;
        },

        _multiQuestionComplete(confirmation, confirmationState) {
            return JSON.stringify(confirmationState.answers);
        },

        async resumeConfirmation(userResponse, confirmation = null) {
            const state = this._getSessionState(this.currentSessionId);
            if (state._resuming || this.isLoading || this.sessionReadOnly) return;
            confirmation = confirmation || state.turns.at(-1)?.confirmation;
            if (!confirmation?.confirmation_id) return;
            const turn = state.turns.find(candidate =>
                candidate.confirmation?.confirmation_id === confirmation.confirmation_id
                && candidate.confirmation.version === confirmation.version);
            if (!turn) return;
            confirmation = turn.confirmation;
            state._resuming = true;
            if (!confirmation._idempotencyKey) {
                confirmation._idempotencyKey = `web_${Date.now()}_${Math.random().toString(16).slice(2)}`;
            }
            if (turn?.confirmation) {
                turn.confirmation._resuming = true;
                turn.confirmation._error = '';
            }
            state._interrupted = false;
            state.runStatus = 'running';
            state.runId = null;
            state._localRunId = null;
            state.runGeneration = (state.runGeneration || 0) + 1;
            state._localStreamActive = true;
            state._historyRunKey = null;
            state.isLoading = true;
            const runGeneration = state.runGeneration;
            this._trustRequestGeneration += 1;
            this.trustView = null;
            this.trustError = '';
            this.isLoading = true;
            this.turns = [...state.turns];
            let newTurn = null;
            const sseSessionId = this.currentSessionId;
            let completedSessionId = sseSessionId;

            try {
                const response = await fetch('/api/chat/resume', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        session_id: this.currentSessionId,
                        confirmation_id: confirmation.confirmation_id,
                        expected_version: confirmation.version,
                        idempotency_key: confirmation._idempotencyKey,
                        user_response: userResponse,
                    }),
                });
                if (!response.ok) {
                    const errData = await response.json().catch(() => ({ error: response.statusText }));
                    if (turn) {
                        turn.confirmation = confirmation;
                        turn.confirmation._resuming = false;
                        turn.confirmation._error = errData.error || 'Confirmation failed. Please retry.';
                    }
                    state._resuming = false;
                    state.runStatus = response.status === 409 ? 'running' : 'failed';
                    if (response.status === 409) this._watchRunState(sseSessionId, state);
                    this.turns = [...state.turns];
                    return;
                }
                if (turn) {
                    const isConfirmationOnlyPlaceholder = !turn.content
                        && (turn.toolCalls || []).length === 0
                        && (turn.artifacts || []).length === 0;
                    if (isConfirmationOnlyPlaceholder) {
                        const turnIndex = state.turns.indexOf(turn);
                        if (turnIndex >= 0) state.turns.splice(turnIndex, 1);
                    } else {
                        turn.confirmation = null;
                    }
                }
                state.turns.push({
                    role: 'user', content: this._confirmationAnswerText(confirmation, userResponse),
                    roundIndex: this._countUserTurns(state.turns) + 1,
                    isConfirmationResponse: true,
                });
                state.turns.push({
                    role: 'assistant', content: '', toolCalls: [], artifacts: [],
                    confirmation: null, isThinking: true, isResponding: true, thinkingText: '恢复中...', _copied: false,
                });
                newTurn = state.turns[state.turns.length - 1];
                this.turns = [...state.turns];
                this._scrollToBottom();
                completedSessionId = await this._processSSE(response, newTurn, state, sseSessionId) || sseSessionId;
            } catch (e) {
                const last = state.turns[state.turns.length - 1];
                if (last) {
                    last.isThinking = false;
                    if (!['running', 'cancelling'].includes(state.runStatus)) last.isResponding = false;
                    last.content += `\n\n**Connection error:** ${e.message}`; // i18n: Connection error
                }
                if (this.currentSessionId === sseSessionId) {
                    this.connectionError = e.message;
                }
            } finally {
                if (state.runGeneration !== runGeneration) return;
                if (!state._localRunId) state._interruptPending = false;
                state._localStreamActive = false;
                state._resuming = false;
                if (!['running', 'cancelling'].includes(state.runStatus)) {
                    state.isLoading = false;
                    if (this.currentSessionId === sseSessionId) {
                        this.isLoading = false;
                        this.turns = [...state.turns];
                    }
                }
                await this.loadSessions();
                await this.loadTasks();
                if (completedSessionId === this.currentSessionId) {
                    this._watchRunState(completedSessionId, state, state.isLoading);
                    await Promise.all([
                        this.loadAnalysisState(completedSessionId),
                        this.loadSessionArtifacts(completedSessionId),
                    ]);
                }
                if (this.currentSessionId === sseSessionId) {
                    requestAnimationFrame(() => {
                        const el = document.getElementById('messages-container');
                        if (el) this._renderMermaidInElement(el);
                    });
                }
            }
        },

        _submitConfirmation(turn) {
            if (this.sessionReadOnly || this.isLoading) return;
            const c = turn.confirmation;
            if (!c) return;
            const st = c._state;
            const isMulti = this._isMultiQuestion(c);

            if (isMulti) {
                const questions = this._parseMultiQuestions(c);
                const currentQ = questions[st.currentStep];
                if (st.currentStep < questions.length - 1) {
                    this._submitMultiQuestionStep(c, st, currentQ);
                    st.selectedOptions = [];
                    st.freeText = '';
                    return;
                }
                this._submitMultiQuestionStep(c, st, currentQ);
                const response = this._multiQuestionComplete(c, st);
                this.resumeConfirmation(response, c);
            } else {
                const response = this._submitSingleAnswer(c, st);
                this.resumeConfirmation(response, c);
            }
        },

        _skipConfirmation(turn) {
            if (this.sessionReadOnly || this.isLoading) return;
            const c = turn.confirmation;
            if (!c) return;
            const isMulti = this._isMultiQuestion(c);
            if (isMulti) {
                const st = c._state;
                const questions = this._parseMultiQuestions(c);
                st.answers.push({ question_id: questions[st.currentStep].question_id, question: questions[st.currentStep].question, answer: 'skipped', is_free_input: false });
                st.currentStep++;
                st.selectedOptions = [];
                st.freeText = '';
                if (st.currentStep >= questions.length) {
                    const response = this._multiQuestionComplete(c, st);
                    this.resumeConfirmation(response, c);
                }
            } else {
                this.resumeConfirmation('skipped', c);
            }
        },

        _cancelConfirmation(turn) {
            const c = turn.confirmation;
            if (!c) return;
            this.resumeConfirmation('cancelled', c);
        },

        async interruptTurn() {
            if (!this.currentSessionId) return;
            const sid = this.currentSessionId;
            const state = this._getSessionState(sid);
            if (state._interruptPending || !confirm('停止当前对话？此操作无法撤销。')) return;
            state._interrupted = true;
            state._interruptPending = true;
            state._snapshotGeneration += 1;
            state.runStatus = 'cancelling';
            state.isLoading = true;
            this.isLoading = true;
            const turn = state.turns[state.turns.length - 1];
            if (turn) { turn.isThinking = true; turn.thinkingText = '正在停止，请等待后台请求退出…'; }
            // A newly sent turn may still be waiting for its server identity.
            // turn_start sends this same stop after the session is bound.
            if (sid !== '_pending_' && (!state._localStreamActive || state._localRunId)) {
                await this._sendInterrupt(sid, state);
            }
        },

        async _sendInterrupt(sid, state) {
            const generation = state.runGeneration;
            // Name the turn this stop belongs to; a late stop from an earlier
            // turn must not end the run that replaced it.
            const turnId = state._localRunId || state.runId || null;
            try {
                const response = await fetch('/api/chat/interrupt', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(turnId ? { session_id: sid, turn_id: turnId }
                                                : { session_id: sid }),
                });
                if (!response.ok) throw new Error(`HTTP ${response.status}`);
                const payload = await response.json().catch(() => null);
                if (payload && payload.status === 'stale' && state.runGeneration === generation) {
                    // The target turn is gone; the newer turn keeps running.
                    state._interrupted = false;
                }
            } catch (error) {
                if (state.runGeneration === generation && this.currentSessionId === sid) {
                    this.connectionError = `停止请求未确认：${error.message}`;
                }
            } finally {
                if (state.runGeneration === generation) {
                    state._interruptPending = false;
                    this._watchRunState(sid, state);
                }
            }
        },

        _applyRunState(sid, state, run) {
            // A live local POST/SSE owns its reply and generation. An observer
            // owns only a server snapshot, whose turn may legitimately advance.
            if (state._localStreamActive || state._interruptPending || (run.session_id && run.session_id !== sid)) return false;
            state._serverRun = run;
            state.runId = run.turn_id || null;
            state.runStatus = run.status || 'idle';
            state.isLoading = ['running', 'cancelling'].includes(state.runStatus);
            let activeTurn = state.turns[state.turns.length - 1];
            if (state.isLoading && (!activeTurn || activeTurn.role !== 'assistant' || activeTurn.replyId)) {
                activeTurn = {role: 'assistant', content: '', toolCalls: [], artifacts: [], confirmation: null,
                    isThinking: true, isResponding: true, _observedRun: state.runId};
                state.turns.push(activeTurn);
            }
            if (activeTurn?.role === 'assistant' && !activeTurn.replyId) {
                activeTurn.isResponding = state.isLoading;
                activeTurn.isThinking = state.isLoading;
                activeTurn.thinkingText = state.runStatus === 'cancelling'
                    ? '正在停止，请等待后台请求退出…' : (run.progress_message || '正在处理本轮问题…');
            }
            const notice = run.notice || ({
                failed: '**执行失败：** 本轮分析未完成。',
                cancelled: '**已停止：** 本轮执行已取消，未完成的分析不代表有效结论。',
                unknown: '执行终态尚未确认，请勿将本轮视为分析完成。',
            }[state.runStatus] || '');
            // Runtime status never edits the body of an accepted, identified
            // answer. A new run's failure/unknown notice is a separate turn.
            if (notice && activeTurn?.replyId && !activeTurn.content.includes(notice)) {
                state.turns.push({role: 'assistant', content: '', toolCalls: [], artifacts: [],
                    confirmation: null, isThinking: false, isResponding: false});
            }
            this._appendExecutionNotice(state, notice);
            if (this.currentSessionId === sid) this.isLoading = state.isLoading;
            return true;
        },

        _appendExecutionNotice(state, notice) {
            if (!notice) return;
            let turn = state.turns[state.turns.length - 1];
            if (!turn || turn.role !== 'assistant') {
                turn = {role: 'assistant', content: '', toolCalls: [], artifacts: [], confirmation: null, isThinking: false, isResponding: false};
                state.turns.push(turn);
            }
            if (!turn.content.includes(notice)) {
                turn.content = turn.content.trim() ? turn.content + '\n\n' + notice : notice;
            }
            turn.executionStatus = state.runStatus;
        },

        _runStateKey(run = {}) {
            return JSON.stringify([run.turn_id || null, run.status || 'idle', run.updated_at || null,
                run.history_revision ?? null]);
        },

        _observationIsCurrent(sid, state, generation, viewGeneration) {
            return this.currentSessionId === sid && this._sessionStates[sid] === state
                && this._sessionViewGeneration === viewGeneration
                && (state.runGeneration || 0) === generation && !state._localStreamActive && !state._interruptPending;
        },

        async _loadObservedSession(sid, state, observedRun = null) {
            const generation = state.runGeneration || 0;
            const viewGeneration = this._sessionViewGeneration;
            const requestGeneration = ++state._snapshotGeneration;
            if (!this._observationIsCurrent(sid, state, generation, viewGeneration)) return false;
            const response = await fetch(`/api/sessions/${encodeURIComponent(sid)}`);
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data = await response.json();
            if (!this._observationIsCurrent(sid, state, generation, viewGeneration)
                || state._snapshotGeneration !== requestGeneration) return false;
            if ((data.session_id && data.session_id !== sid) || !Array.isArray(data.messages)) return false;
            const revision = Number.isInteger(data.history_revision) ? data.history_revision : null;
            if (revision !== null && state._historyRevision !== null && revision < state._historyRevision) return false;
            const historyChanged = revision === null || revision !== state._historyRevision;
            // Reconstruct from public messages even at an unchanged revision:
            // transient progress/confirmation placeholders are not saved replies.
            const previousConfirmations = new Map(state.turns.filter(turn => turn.confirmation)
                .map(turn => [turn.confirmation.confirmation_id, turn.confirmation]));
            state.turns = this._reconstructTurns(data.messages);
            state._historyRevision = revision;
            // If run-state A raced with snapshot B, adopt B now but mark only A
            // read. The next cheap poll reads B's history once, after B began.
            // This also covers history-read -> run-state-read inside GET session.
            state._historyRunKey = observedRun ? this._runStateKey(observedRun) : null;
            this.sessionReadOnly = data.read_only === true;
            state.readOnly = this.sessionReadOnly;
            this.activeProjectName = data.project_name || '';
            state.tokenPct = data.token_usage?.pct || 0;
            state.tokenSupported = !!data.token_usage;
            this._applyRunState(sid, state, data.run_state || observedRun || {});
            if (!this.sessionReadOnly) {
                this._restoreActiveConfirmation(state, data.active_confirmation);
                this._restoreHistoricalConfirmations(state, data.historical_confirmations, previousConfirmations);
            }
            this._restoreState(sid);
            this.turns = [...state.turns];
            this.connectionError = '';
            if (historyChanged) this._scrollToBottom();
            return true;
        },

        async _observeRunState(sid, state) {
            const generation = state.runGeneration || 0;
            const viewGeneration = this._sessionViewGeneration;
            const snapshotGeneration = state._snapshotGeneration;
            if (!this._observationIsCurrent(sid, state, generation, viewGeneration)) return false;
            const response = await fetch(`/api/sessions/${encodeURIComponent(sid)}/run-state`);
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const run = await response.json();
            if (!this._observationIsCurrent(sid, state, generation, viewGeneration)
                || state._snapshotGeneration !== snapshotGeneration
                || (run.session_id && run.session_id !== sid)) return false;
            if (this._runStateKey(run) === state._historyRunKey) {
                const loaded = this.trustView?.inflight_revision;
                if (run.status === 'running' && run.product_revision > 0
                    && (loaded?.turn_id !== run.turn_id || loaded.version < run.product_revision)) {
                    await this.loadTrustView(sid);
                }
                return false;
            }
            const applied = await this._loadObservedSession(sid, state, run);
            if (applied && this._observationIsCurrent(sid, state, generation, viewGeneration)) {
                await this._refreshCompletedSession(sid);
            }
            return applied;
        },

        _stopRunObserver(sid) {
            const state = this._sessionStates[sid];
            if (!state?._runWatcher) return;
            clearTimeout(state._runWatcher.timer);
            state._runWatcher.stopped = true;
            state._runWatcher = null;
        },

        _watchRunState(sid, state, immediate = true) {
            if (!sid || sid === '_pending_' || this.currentSessionId !== sid) return;
            if (state._runWatcher) {
                if (immediate) state._runWatcher.wake();
                return;
            }
            // Observe the visible session even while idle: another client can
            // begin a run. Only the small durable status is polled; history and
            // workbench projections are read on a run/status/revision change.
            const watcher = {timer: null, busy: false, stopped: false, wake: null};
            state._runWatcher = watcher;
            const poll = async () => {
                if (watcher.stopped || watcher.busy) return;
                if (this.currentSessionId !== sid || this._sessionStates[sid] !== state) {
                    watcher.stopped = true;
                    if (state._runWatcher === watcher) state._runWatcher = null;
                    return;
                }
                watcher.busy = true;
                const generation = state.runGeneration || 0;
                const viewGeneration = this._sessionViewGeneration;
                try {
                    if (!state._localStreamActive && !document.hidden) await this._observeRunState(sid, state);
                } catch (error) {
                    if (!watcher.stopped && this._observationIsCurrent(sid, state, generation, viewGeneration))
                        this.connectionError = `执行状态暂不可用：${error.message}`;
                } finally {
                    watcher.busy = false;
                    if (!watcher.stopped) {
                        const delay = document.hidden ? 30000 : (state.isLoading ? 1000 : 5000);
                        watcher.timer = setTimeout(poll, delay);
                    }
                }
            };
            watcher.wake = () => {
                clearTimeout(watcher.timer);
                if (!watcher.busy) return poll();
            };
            if (immediate) watcher.wake();
            else watcher.timer = setTimeout(poll, state.isLoading ? 1000 : 5000);
        },

        async uploadFile(event) {
            if (this.sessionReadOnly) { event.target.value = ""; return; }
            const files = event.target.files;
            if (!files || !files.length) return;
            this.isUploading = true;
            const uploads = Array.from(files);
            const results = await Promise.allSettled(uploads.map(async (file) => {
                const formData = new FormData();
                formData.append('file', file);
                const res = await fetch('/api/upload', { method: 'POST', body: formData });
                const data = await res.json();
                if (res.ok && data.filename) {
                    this.uploadedFiles.push({
                        upload_id: data.upload_id,
                        filename: data.filename,
                        size: data.size,
                        sha256: data.sha256,
                    });
                    return data.filename;
                } else {
                    throw new Error(data.error || 'Upload failed');
                }
            }));
            this.isUploading = false;
            const failures = results.filter(r => r.status === 'rejected');
            if (failures.length) {
                alert(failures.map(f => f.reason.message).join('\n'));
            }
            event.target.value = '';
        },

        async removeUploadedFile(index) {
            const removed = this.uploadedFiles[index];
            if (!removed?.upload_id) return;
            try {
                const response = await fetch(`/api/upload/${encodeURIComponent(removed.upload_id)}`, {
                    method: 'DELETE',
                });
                if (!response.ok) {
                    const data = await response.json().catch(() => ({ error: response.statusText }));
                    throw new Error(data.error || `HTTP ${response.status}`);
                }
                this.uploadedFiles = this.uploadedFiles.filter(
                    file => file.upload_id !== removed.upload_id,
                );
            } catch (error) {
                this.connectionError = `移除附件失败：${error.message}`;
            }
        },

        _escapeHtml(value) {
            return String(value || '')
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#39;');
        },

        _isDataBackedMermaid(text) {
            const source = String(text || '').trim();
            const lower = source.toLowerCase();
            if (lower.startsWith('xychart-beta')) return true;
            if (lower.startsWith('pie ') || lower.startsWith('pie\n')) {
                return /:\s*-?\d/.test(source);
            }
            return false;
        },

        _chartRefsFromContent(content) {
            const refs = [];
            const pattern = /\[\[chart:([^\]\n]+)\]\]/g;
            let match;
            while ((match = pattern.exec(content || '')) !== null) {
                refs.push(match[1].trim());
            }
            return refs;
        },

        _normalizeChartWrappers(content) {
            // Repair only the recognized full-width spelling; leave all
            // neighboring prose byte-for-byte intact.
            return String(content || '').replace(/［［\s*chart\s*：\s*([^］\n]+)］］/gi, '[[chart:$1]]');
        },

        _artifactKeys(art, includeDescription = true) {
            const path = art && art.path ? String(art.path) : '';
            const file = path.split('/').pop() || '';
            const stem = file.replace(/\.html$/i, '');
            const desc = art && art.description ? String(art.description) : '';
            const prefix = `sessions/${this.currentSessionId}/`;
            const relativePath = path.startsWith(prefix) ? path.slice(prefix.length) : '';
            return [path, relativePath, file, stem, ...(includeDescription ? [desc] : [])].filter(Boolean);
        },

        _stripChartHash(value) {
            return String(value || '').replace(/\.html$/i, '').replace(/_[a-f0-9]{6}$/i, '');
        },

        _chartArtifactMatches(art, ref) {
            const normalized = String(ref || '').trim();
            if (!normalized) return { exact: false, fuzzy: false };
            const identityBound = /[\\/]|\.html$/i.test(normalized) || /_[a-f0-9]{6}$/i.test(normalized);
            const normalizedBase = this._stripChartHash(normalized);
            let exact = false;
            let fuzzy = false;
            for (const key of this._artifactKeys(art, !identityBound)) {
                const keyBase = this._stripChartHash(key);
                if (key === normalized || (!identityBound && key.endsWith(normalized))) exact = true;
                if (!identityBound && normalizedBase.length >= 4 && keyBase.startsWith(normalizedBase)) fuzzy = true;
            }
            return { exact, fuzzy };
        },

        _artifactMatchesChartRef(art, ref) {
            const match = this._chartArtifactMatches(art, ref);
            return match.exact || match.fuzzy;
        },

        _chartArtifactFromText(text) {
            const match = String(text || '').match(/Chart saved:\s*(sessions\/\S+?\.html)/);
            if (!match) return null;
            const path = match[1];
            const desc = this._stripChartHash((path.split('/').pop() || '').replace(/\.html$/i, ''));
            return { path, type: 'chart', description: desc };
        },

        _artifactBelongsToSession(art, sessionId) {
            if (!art || !art.path || !sessionId || sessionId === '_pending_') return false;
            return String(art.path).startsWith(`sessions/${sessionId}/`);
        },

        _addTurnArtifact(turn, art, sessionId = this.currentSessionId) {
            if (!turn || !art || !art.path) return false;
            if (!turn.artifacts) turn.artifacts = [];
            if (turn.artifacts.some(existing => existing.path === art.path)) return false;
            turn.artifacts.push(art);
            if (sessionId === this.currentSessionId && this._artifactBelongsToSession(art, sessionId)) {
                if (!this.sessionArtifacts.some(existing => existing.path === art.path)) {
                    this.sessionArtifacts.push(art);
                }
            }
            return true;
        },

        _chartSearchArtifacts(turn) {
            const seen = new Set();
            const result = [];
            for (const art of [...((turn && turn.artifacts) || []), ...(this.sessionArtifacts || [])]) {
                if (!art || !art.path || seen.has(art.path)) continue;
                if (this.currentSessionId && this.currentSessionId !== '_pending_' &&
                    !this._artifactBelongsToSession(art, this.currentSessionId)) continue;
                seen.add(art.path);
                result.push(art);
            }
            return result;
        },

        _findChartArtifact(turn, ref) {
            const artifacts = this._chartSearchArtifacts(turn);
            const exact = artifacts.filter(art => art && art.path && this._chartArtifactMatches(art, ref).exact);
            if (exact.length === 1) return { status: 'found', artifact: exact[0] };
            if (exact.length > 1) return { status: 'ambiguous', matches: exact };
            const fuzzy = artifacts.filter(art => art && art.path && this._chartArtifactMatches(art, ref).fuzzy);
            if (fuzzy.length === 1) return { status: 'found', artifact: fuzzy[0] };
            if (fuzzy.length > 1) return { status: 'ambiguous', matches: fuzzy };
            return { status: 'missing', matches: [] };
        },

        _chartArtifactHtml(art) {
            const src = this._escapeHtml(this.artifactUrl(art.path));
            const title = this._escapeHtml(art.description || art.type || 'chart');
            return `
<div class="inline-chart-artifact rounded-lg border border-stone-200 dark:border-stone-700 overflow-hidden bg-white dark:bg-stone-900 shadow-sm not-prose my-3" data-inline-chart="${title}">
  <div class="px-3 py-2 border-b border-stone-200 dark:border-stone-700 text-xs text-stone-500">${title}</div>
  <iframe src="${src}" title="${title}" loading="lazy" class="w-full border-0" style="height:450px"></iframe>
  <a class="inline-chart-open-link px-3 py-2 text-xs" href="${src}" target="_blank" rel="noopener">Open chart in a new tab</a>
</div>`;
        },

        _renderAcceptedChartLinks(text, turn) {
            const paths = new Set();
            const html = String(text || '').replace(/\[((?:\\.|[^\]\\])*)\]\((\/api\/files\/[^)\s]+)\)/g, (link, label, href) => {
                let path;
                try { path = decodeURIComponent(href.slice('/api/files/'.length)); }
                catch { return link; }
                // Current accepted reply artifacts own these host-produced links.
                // A same-name session artifact or a document URL cannot grant a chart.
                const candidates = turn && Array.isArray(turn.acceptedChartArtifacts)
                    ? turn.acceptedChartArtifacts : ((turn && turn.artifacts) || []);
                const matches = candidates.filter(art =>
                    art && art.type === 'chart' && art.path === path &&
                    this._artifactBelongsToSession(art, this.currentSessionId));
                if (matches.length !== 1) return link;
                if (paths.has(path)) return link;
                paths.add(path);
                return this._chartArtifactHtml(matches[0]);
            });
            return { html, paths };
        },

        _replaceChartReferences(text, turn) {
            if (!turn || !text) return text;
            const accepted = this._renderAcceptedChartLinks(text, turn);
            text = accepted.html;
            const shown = new Set(accepted.paths);
            return text.replace(/\[\[chart:([^\]\n]*)\]\]/g, (match, rawRef) => {
                const result = this._findChartArtifact(turn, rawRef.trim());
                if (result.status === 'ambiguous') {
                    return `<div class="text-xs text-amber-600 bg-amber-50 border border-amber-200 rounded-md px-3 py-2 not-prose">Chart reference is ambiguous: ${this._escapeHtml(rawRef.trim())}</div>`;
                }
                if (result.status !== 'found') {
                    return `<div class="text-xs text-amber-600 bg-amber-50 border border-amber-200 rounded-md px-3 py-2 not-prose">Chart reference not found: ${this._escapeHtml(rawRef.trim())}</div>`;
                }
                if (shown.has(result.artifact.path)) {
                    return `<a href="${this._escapeHtml(this.artifactUrl(result.artifact.path))}" target="_blank" rel="noopener">查看已展示图表：${this._escapeHtml(result.artifact.description || 'chart')}</a>`;
                }
                shown.add(result.artifact.path);
                return this._chartArtifactHtml(result.artifact);
            });
        },

        supplementalArtifacts(turn) {
            const artifacts = (turn && turn.artifacts) || [];
            if (!artifacts.length) return [];
            const refs = this._chartRefsFromContent(this._normalizeChartWrappers(turn.content || ''));
            const accepted = this._renderAcceptedChartLinks(turn.content || '', turn).paths;
            return artifacts.filter(art => !accepted.has(art.path) && !refs.some(ref => this._artifactMatchesChartRef(art, ref)));
        },

        renderMarkdown(text, turn = null, allowArtifacts = true) {
            if (!text) return '';
            // Pre-process: extract Plotly JSON outside code blocks
            if (allowArtifacts) {
                text = this._normalizeChartWrappers(text);
                text = this._replaceChartReferences(text, turn);
                text = this._extractPlotlyJson(text);
            }
            // Extract math before markdown parsing
            const mathResult = this._extractMath(text);
            try {
                if (!this._markedReady) this._setupMarked();
                // Workbench details are exact accepted text fragments, with no
                // turn artifact authority. Tables/math share the body renderer;
                // links, images, raw HTML and chart code remain inert text.
                let renderer;
                if (!allowArtifacts) {
                    renderer = new marked.Renderer();
                    for (const kind of ['html', 'link', 'image']) {
                        renderer[kind] = token => this._escapeHtml(token.raw || token.text || '');
                    }
                }
                let html = marked.parse(mathResult.text, renderer ? { renderer } : undefined);
                // Restore math placeholders with KaTeX output
                html = this._restoreMath(html, mathResult.mathBlocks);
                // Fix file links generated by LLM: /files/ → /api/files/
                html = html.replace(/<table>/g, '<div class="markdown-table-scroll" tabindex="0" aria-label="Scrollable data table"><table>')
                    .replace(/<\/table>/g, '</table></div>');
                return html.replace(/(href=["'])\/files\//g, '$1/api/files/');
            } catch { return allowArtifacts ? text : this._escapeHtml(text); }
        },

        _extractMath(text) {
            const mathBlocks = [];
            let result = text;
            let idx = 0;

            // Step 1: protect code blocks and inline code
            const codeBlocks = [];
            result = result.replace(/```[\s\S]*?```/g, (m) => {
                const ph = `%%CODE_BLOCK_${idx}%%`;
                codeBlocks.push({ ph, content: m });
                idx++;
                return ph;
            });
            result = result.replace(/`[^`\n]+`/g, (m) => {
                const ph = `%%CODE_INLINE_${idx}%%`;
                codeBlocks.push({ ph, content: m });
                idx++;
                return ph;
            });

            // Step 2: extract display math $$...$$
            result = result.replace(/\$\$([\s\S]+?)\$\$/g, (_, formula) => {
                const ph = `%%MATH_BLOCK_${idx}%%`;
                mathBlocks.push({ ph, formula: formula.trim(), display: true });
                idx++;
                return ph;
            });

            // Step 3: extract inline math $...$
            result = result.replace(/\$([^\$\n]+?)\$/g, (_, formula) => {
                const ph = `%%MATH_INLINE_${idx}%%`;
                mathBlocks.push({ ph, formula: formula.trim(), display: false });
                idx++;
                return ph;
            });

            // Step 4: restore code blocks
            for (const cb of codeBlocks) {
                result = result.replace(cb.ph, cb.content);
            }

            return { text: result, mathBlocks };
        },

        _restoreMath(html, mathBlocks) {
            if (!mathBlocks.length || typeof katex === 'undefined') return html;
            for (const m of mathBlocks) {
                try {
                    const rendered = katex.renderToString(m.formula, {
                        displayMode: m.display,
                        throwOnError: false,
                    });
                    const replacement = m.display
                        ? `<div class="math-block">${rendered}</div>`
                        : rendered;
                    html = html.replace(m.ph, replacement);
                } catch {
                    html = html.replace(m.ph, m.display ? `$$${m.formula}$$` : `$${m.formula}$`);
                }
            }
            return html;
        },

        // Chart data store — avoids embedding large JSON in HTML attributes
        _chartData: {},

        _extractPlotlyJson(text) {
            const MARKER = '{"data":';
            let result = text;
            let searchOffset = 0;

            while (true) {
                const startIdx = result.indexOf(MARKER, searchOffset);
                if (startIdx === -1) break;

                // Skip if inside a code block
                const before = result.substring(Math.max(0, startIdx - 300), startIdx);
                const lastFence = before.lastIndexOf('```');
                if (lastFence !== -1 && !before.substring(lastFence).includes('\n```')) {
                    searchOffset = startIdx + 1;
                    continue;
                }

                // Extract complete JSON via brace matching
                let depth = 0, inStr = false, esc = false, endIdx = -1;
                for (let i = startIdx; i < result.length && i < startIdx + 200000; i++) {
                    const ch = result[i];
                    if (esc) { esc = false; continue; }
                    if (ch === '\\' && inStr) { esc = true; continue; }
                    if (ch === '"' && !esc) { inStr = !inStr; continue; }
                    if (inStr) continue;
                    if (ch === '{') depth++;
                    if (ch === '}') { depth--; if (depth === 0) { endIdx = i; break; } }
                }
                if (endIdx === -1) { searchOffset = startIdx + 1; continue; }

                const jsonStr = result.substring(startIdx, endIdx + 1);
                try {
                    const parsed = JSON.parse(jsonStr);
                    if (parsed && Array.isArray(parsed.data) && parsed.data.length > 0) {
                        const chartId = 'plotly-' + Math.random().toString(36).slice(2, 10);
                        this._chartData[chartId] = parsed;
                        const placeholder = `\n<div class="plotly-chart-container"><div id="${chartId}" class="plotly-chart"></div></div>\n`;
                        result = result.substring(0, startIdx) + placeholder + result.substring(endIdx + 1);
                        searchOffset = startIdx + placeholder.length;
                        continue;
                    }
                } catch {}
                searchOffset = startIdx + 1;
            }
            return result;
        },

        _markedReady: false,

        _setupMarked() {
            this._markedReady = true;
            const self = this;
            marked.use({
                renderer: {
                    code({ text, lang }) {
                        const language = (lang || '').toLowerCase().trim();

                        // Mermaid diagrams
                        if (language === 'mermaid') {
                            if (self._isDataBackedMermaid(text)) {
                                return '<div class="text-xs text-amber-600 bg-amber-50 border border-amber-200 rounded-md px-3 py-2 not-prose">Data-backed Mermaid charts are blocked. Use an interactive chart reference or a verified numeric table for analytical data.</div>';
                            }
                            const id = 'mermaid-' + Math.random().toString(36).slice(2, 10);
                            const escaped = text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
                            return `<div class="mermaid-container"><div class="mermaid" id="${id}">${escaped}</div></div>`;
                        }

                        // Plotly JSON charts — detect in ANY code block, only require `data` field
                        try {
                            const parsed = JSON.parse(text);
                            if (parsed && Array.isArray(parsed.data) && parsed.data.length > 0) {
                                const chartId = 'plotly-' + Math.random().toString(36).slice(2, 10);
                                self._chartData[chartId] = parsed;
                                return `<div class="plotly-chart-container"><div id="${chartId}" class="plotly-chart"></div></div>`;
                            }
                        } catch {}

                        // Regular code with syntax highlighting
                        let highlighted;
                        try {
                            if (language && hljs.getLanguage(language)) {
                                highlighted = hljs.highlight(text, { language }).value;
                            } else if (text.length > 0) {
                                highlighted = hljs.highlightAuto(text).value;
                            } else {
                                highlighted = '';
                            }
                        } catch {
                            highlighted = text.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
                        }
                        const langBadge = language ? `<span class="code-lang-badge">${language}</span>` : '';
                        return `<pre>${langBadge}<code class="hljs language-${language}">${highlighted}</code></pre>`;
                    },
                },
                breaks: true,
                gfm: true,
            });
        },

        async _renderMermaidInElement(el) {
            if (!el) return;
            // Render mermaid diagrams
            if (typeof mermaid !== 'undefined') {
                const mermaidDivs = el.querySelectorAll('.mermaid:not([data-processed])');
                for (const div of mermaidDivs) {
                    // Use a throwaway render id — mermaid.render() removes the DOM element
                    // whose id matches the renderId, so we must NOT use div.id here
                    const renderId = 'mr-' + Math.random().toString(36).slice(2, 10);
                    try {
                        const { svg } = await mermaid.render(renderId, div.textContent);
                        div.innerHTML = svg;
                    } catch (e) {
                        const msg = (e.message || e || 'Unknown error').substring(0, 120);
                        div.innerHTML = `<div class="mermaid-error">Diagram render error: ${msg}</div>`;
                    } finally {
                        const temp = document.getElementById('d' + renderId);
                        if (temp) temp.remove();
                        div.setAttribute('data-processed', 'true');
                    }
                }
            }
            // Render plotly charts — use _chartData map (primary) or data-chart attr (legacy)
            const plotlyDivs = el.querySelectorAll('.plotly-chart:not([data-processed])');
            for (const div of plotlyDivs) {
                try {
                    let chartObj = this._chartData[div.id];
                    if (!chartObj) {
                        const attr = div.getAttribute('data-chart');
                        if (attr) chartObj = JSON.parse(attr);
                    }
                    if (chartObj && typeof Plotly !== 'undefined') {
                        Plotly.newPlot(div, chartObj.data, chartObj.layout || {}, { responsive: true, displayModeBar: false });
                        div.setAttribute('data-processed', 'true');
                        delete this._chartData[div.id];
                    }
                } catch (e) {
                    div.innerHTML = `<div class="mermaid-error">Chart render error: ${e.message || e}</div>`;
                    div.setAttribute('data-processed', 'true');
                }
            }
        },

        async exportSingleReply(turn, format = 'markdown') {
            if (!turn.content) return;
            const sid = this.currentSessionId;
            const filename = `reply-${sid || 'conversation'}-${crypto.randomUUID()}`;
            try {
                const response = await fetch(`/api/sessions/${sid}/export-reply`, {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({reply_id: turn.replyId || '', content: turn.content, format}),
                });
                const result = await response.json();
                if (!response.ok || !result.artifact_path?.startsWith(`sessions/${sid}/reports/`))
                    throw new Error(result.error || '回复导出未生成');
                const artifact = await fetch(this.artifactUrl(result.artifact_path));
                if (!artifact.ok) throw new Error('回复导出文件读取失败');
                const blob = await artifact.blob();
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a'); a.href = url;
                a.download = filename + (format === 'html' ? '.html' : '.md'); a.click();
                URL.revokeObjectURL(url);
                await this.loadSessionArtifacts(sid);
            } catch (error) {
                this.showToast(`导出失败：${error.message}`);
            }
        },

        async copyToClipboard(text, turn) {
            try { await navigator.clipboard.writeText(text); } catch {
                const ta = document.createElement('textarea');
                ta.value = text; document.body.appendChild(ta);
                ta.select(); document.execCommand('copy'); document.body.removeChild(ta);
            }
            if (turn) {
                turn._copied = true;
                setTimeout(() => { turn._copied = false; }, 2000);
            }
        },

        artifactUrl(path) {
            if (!path) return '';
            // Encode each segment but preserve slashes so Flask <path:> routes correctly
            return '/api/files/' + path.split('/').map(encodeURIComponent).join('/');
        },

        injectChartPlotly(event) {
            const iframe = event.target;
            try {
                const doc = iframe.contentDocument;
                if (!doc) return;
                // Skip if Plotly script already included (new charts with include_plotlyjs)
                if (doc.querySelector('script[src*="plotly"]')) return;
                // Only process chart iframes that need Plotly
                if (!doc.querySelector('.plotly-graph-div')) return;
                const chartScript = doc.querySelector('body > script:not([src])');
                if (!chartScript) return;
                // Inject Plotly.js, then re-run the chart script
                const script = doc.createElement('script');
                script.src = '/static/js/plotly-3.5.0.min.js';
                doc.head.appendChild(script);
                script.onload = () => {
                    const ns = doc.createElement('script');
                    ns.textContent = chartScript.textContent;
                    chartScript.replaceWith(ns);
                };
            } catch(e) { /* cross-origin */ }
        },

        // --- SSE ---

        async _processSSE(response, turn, state, sessionId) {
            const reader = response.body.getReader();
            const decoder = new TextDecoder();
            let buffer = '';
            // Track the effective sessionId — updated when turn_start migrates _pending_
            let effectiveSid = sessionId;
            let eventType = '';
            let eventDataLines = [];
            let terminalReceived = false;
            const runGeneration = state.runGeneration;
            let completionProjection = null;
            // The server emits an SSE comment keepalive every ~2s. Missing
            // three consecutive keepalives means the browser should reconcile
            // against durable run_state rather than wait on a dead socket.
            const silenceTimeoutMs = this._sseSilenceTimeoutMs || 6000;

            const dispatchEvent = async () => {
                if (eventType && eventDataLines.length) {
                    const dispatchedType = eventType;
                    const eventData = eventDataLines.join('\n');
                    try {
                        if (state.runGeneration !== runGeneration || terminalReceived) {
                            eventType = '';
                            eventDataLines = [];
                            return;
                        }
                        const payload = JSON.parse(eventData);
                        if (dispatchedType !== 'turn_start' && state._localRunId
                            && payload.turn_id && payload.turn_id !== state._localRunId) {
                            eventType = '';
                            eventDataLines = [];
                            return;
                        }
                        const updated = this._handleEvent(eventType, payload, turn, state, effectiveSid);
                        if (updated) effectiveSid = updated;
                        if (dispatchedType === 'turn_end' && !terminalReceived) {
                            terminalReceived = true;
                            if (effectiveSid === this.currentSessionId) this.connectionError = '';
                            // Durable turn_end, not socket EOF, publishes the
                            // session. Start projection without blocking stream
                            // draining; never cancel the reader to force EOF.
                            completionProjection = this._refreshCompletedSession(effectiveSid)
                                .catch(e => {
                                    if (effectiveSid === this.currentSessionId && state.runGeneration === runGeneration)
                                        this.connectionError = `执行已结束，但页面同步失败：${e.message}`;
                                });
                        }
                    } catch (e) {
                        console.error('SSE event error:', eventType, e?.stack || e);
                    }
                }
                eventType = '';
                eventDataLines = [];
            };

            const processLine = async (rawLine) => {
                const line = rawLine.endsWith('\r') ? rawLine.slice(0, -1) : rawLine;
                if (line === '') {
                    await dispatchEvent();
                    return;
                }
                if (line.startsWith(':')) return;
                const separator = line.indexOf(':');
                const field = separator === -1 ? line : line.slice(0, separator);
                let value = separator === -1 ? '' : line.slice(separator + 1);
                if (value.startsWith(' ')) value = value.slice(1);
                if (field === 'event') eventType = value.trim();
                else if (field === 'data') eventDataLines.push(value);
            };

            while (true) {
                let result;
                let silenceTimer;
                const readOutcome = reader.read().then(
                    value => ({kind: 'read', value}),
                    error => ({kind: 'error', error}),
                );
                const silenceOutcome = new Promise(resolve => {
                    silenceTimer = setTimeout(() => resolve({kind: 'silence'}), silenceTimeoutMs);
                });
                const outcome = await Promise.race([readOutcome, silenceOutcome]);
                clearTimeout(silenceTimer);
                if (outcome.kind === 'silence') {
                    // The HTTP body can remain open even after the durable run
                    // has finished. Stop waiting on this socket and let the
                    // run-state watcher reconcile the authoritative terminal.
                    try { await reader.cancel?.('sse_silence_watchdog'); } catch {}
                    reader.releaseLock?.();
                    if (terminalReceived || state.runGeneration !== runGeneration) {
                        await completionProjection;
                        return effectiveSid;
                    }
                    turn.isThinking = false;
                    this.connectionError = '流式连接长时间无事件，正在核对后台执行状态';
                    this._watchRunState(effectiveSid, state);
                    return effectiveSid;
                }
                if (outcome.kind === 'error') {
                    reader.releaseLock?.();
                    if (terminalReceived || state.runGeneration !== runGeneration) {
                        await completionProjection;
                        return effectiveSid;
                    }
                    turn.isThinking = false;
                    if (!turn.content) turn.content = '**连接已断开。**';
                    this.connectionError = '连接已断开，正在核对后台执行状态';
                    this._watchRunState(effectiveSid, state);
                    return effectiveSid;
                }
                result = outcome.value;
                const { done, value } = result;
                if (done) {
                    buffer += decoder.decode();
                    if (buffer) {
                        for (const line of buffer.split('\n')) await processLine(line);
                        buffer = '';
                    }
                    // A clean EOF is also a terminal event boundary.  This
                    // preserves a final event even when no trailing blank line
                    // is present and flushes any pending multi-byte decoder data.
                    await dispatchEvent();
                    break;
                }
                buffer += decoder.decode(value, { stream: true });
                const lines = buffer.split('\n');
                buffer = lines.pop() || '';
                for (const line of lines) await processLine(line);
            }
            reader.releaseLock?.();
            if (state.runGeneration !== runGeneration) return effectiveSid;
            turn.isThinking = false;
            this._stopThinkingCycle();
            if (terminalReceived) {
                await completionProjection;
            } else {
                this.connectionError = '连接结束但未收到执行终态，正在核对后台状态';
                this._watchRunState(effectiveSid, state);
            }
            return effectiveSid;
        },

        _handleEvent(type, data, turn, state, sessionId) {
            let isCurrentSession = (this.currentSessionId === sessionId);
            // Return value: new sessionId if migrated from _pending_, else undefined
            let migratedSid;

            switch (type) {
                case 'turn_start':
                    turn.isResponding = true;
                    state._localRunId = data.turn_id || null;
                    state.runId = state._localRunId;
                    if (data.session_id && sessionId === '_pending_') {
                        // Migrate _pending_ state to real session ID
                        const oldState = this._sessionStates['_pending_'];
                        delete this._sessionStates['_pending_'];
                        this._sessionStates[data.session_id] = oldState || state;
                        if (this.currentSessionId === '_pending_') {
                            this.currentSessionId = data.session_id;
                            this._syncSessionUrl(data.session_id);
                        }
                        sessionId = data.session_id;
                        migratedSid = sessionId;
                        state = this._sessionStates[sessionId];
                        isCurrentSession = (this.currentSessionId === sessionId);
                    }
                    if (state._interruptPending && sessionId !== '_pending_') {
                        void this._sendInterrupt(sessionId, state);
                    }
                    if (data.pct !== undefined) {
                        state.tokenPct = data.pct;
                        state.tokenSupported = true;
                        if (isCurrentSession) { this.tokenPct = data.pct; this.tokenSupported = true; }
                    }
                    break;
                case 'llm_call_start':
                    turn.isResponding = true;
                    turn.isThinking = true;
                    if (data.purpose === 'execution_authorization') {
                        this._stopThinkingCycle();
                        turn.thinkingText = '正在核对本次允许的操作';
                    } else {
                        this._stopThinkingCycle();
                        turn.thinkingText = data.purpose === 'publication_review' ? '正在复核本轮答复…' : '正在分析本轮问题…';
                    }
                    if (data.pct !== undefined) {
                        state.tokenPct = data.pct;
                        state.tokenSupported = true;
                        if (isCurrentSession) { this.tokenPct = data.pct; this.tokenSupported = true; }
                    }
                    break;
                case 'text_delta':
                    turn.isResponding = true;
                    turn.isThinking = false;
                    turn.content = (turn.content || '') + data.text;
                    if (isCurrentSession) {
                        this._scrollToBottom();
                    }
                    break;
                case 'tool_call':
                    turn.isResponding = true;
                    turn.isThinking = true;
                    turn.thinkingText = `正在处理：${data.progress_label || data.name}`;
                    state.activeSteps.push({
                        tool_call_id: data.tool_call_id, name: data.name, progress_label: data.progress_label || data.name,
                        arguments: data.arguments, duration_ms: 0,
                        result_summary: '', status: 'running', _expanded: false,
                    });
                    break;
                case 'products_changed':
                    // Existing session/generation checks above guard this GET;
                    // the response also checks currentSessionId before applying.
                    this.loadTrustView(sessionId);
                    break;
                case 'tool_issue':
                    // The paired tool result carries the bounded explanation.
                    break;
                case 'tool_result':
                    turn.isResponding = true;
                    turn.isThinking = true;
                    turn.thinkingText = '处理结果中...';
                    const step = state.activeSteps.find(s => s.tool_call_id === data.tool_call_id);
                    if (step) {
                        step.duration_ms = data.duration_ms || 0;
                        const web = data.web || {};
                        step.status = web.status === 'failed' ? 'failed' : 'done';
                        turn.thinkingText = `${step.status === 'failed' ? '未完成' : '已处理'}：${step.progress_label}；正在整理已取得的结果。`;
                        step.result_summary = web.summary || web.content || '';
                        if (web.artifacts) {
                            for (const art of web.artifacts) {
                                if (art.path) this._addTurnArtifact(turn, art, sessionId);
                            }
                        }
                        const chartArtifact = this._chartArtifactFromText(web.summary || web.content || '');
                        if (chartArtifact) this._addTurnArtifact(turn, chartArtifact, sessionId);
                        if ((web.artifacts && web.artifacts.length) || chartArtifact) {
                            this.loadSessionArtifacts(sessionId);
                        }
                    }
                    break;
                case 'task_update':
                    this._debouncedLoadTasks();
                    break;
                case 'suspended':
                    turn.isThinking = false;
                    turn.isResponding = false;
                    turn.confirmation = this._confirmationFromPayload({
                        confirmation_id: data.confirmation_id || data.suspension_id,
                        version: data.version || 1,
                        status: 'suspended',
                        question: data.question,
                        options: data.options || [],
                        context: data.context || '',
                        multi_select: !!data.multi_select,
                        allow_free_text: data.allow_free_text,
                        confirmation_type: data.confirmation_type || '',
                        blocking_reason: data.blocking_reason || '',
                        related_task_id: data.related_task_id || '',
                        related_spec_id: data.related_spec_id || '',
                        skippable: data.skippable !== false,
                    });
                    if (isCurrentSession) {
                        this.turns = [...state.turns];
                    }
                    break;
                case 'turn_end':
                    state._localStreamActive = false;
                    turn.isThinking = false;
                    turn.isResponding = false;
                    if (data.reply_id && typeof data.reply_content === 'string') {
                        turn.replyId = data.reply_id;
                        turn.content = data.reply_content;
                        if (Array.isArray(data.reply_artifacts)) {
                            turn.acceptedChartArtifacts = data.reply_artifacts;
                            for (const art of data.reply_artifacts) this._addTurnArtifact(turn, art, sessionId);
                        }
                    }
                    state.runStatus = data.status || 'unknown';
                    turn.executionStatus = state.runStatus;
                    this._appendExecutionNotice(state, data.execution_notice || '');
                    state.isLoading = false;
                    state._resuming = false;
                    this._debouncedLoadTasks();
                    if (isCurrentSession) {
                        this.isLoading = false;
                        this.turns = [...state.turns];
                        this._scrollToBottom();
                        requestAnimationFrame(() => {
                            const el = document.getElementById('messages-container');
                            if (el) this._renderMermaidInElement(el);
                        });
                    }
                    if (data.pct !== undefined) {
                        state.tokenPct = data.pct;
                        state.tokenSupported = true;
                        if (isCurrentSession) { this.tokenPct = data.pct; this.tokenSupported = true; }
                    }
                    break;
                case 'error':
                    turn.isThinking = false;
                    turn.executionError = data.message;
                    if (isCurrentSession) {
                        this.turns = [...state.turns];
                    }
                    break;
            }
            return migratedSid;
        },

        // --- Helpers ---

        _countUserTurns(turns) {
            return turns.filter(t => t.role === 'user').length;
        },

        _confirmationAnswerText(confirmation, response) {
            const values = Array.isArray(response) ? response : [response];
            const selected = values.map(value => (confirmation.options || []).find(option => option.value === value));
            const answer = selected.length && selected.every(Boolean)
                ? selected.map(option => option.label + (option.description ? '：' + option.description : '')).join('\n')
                : String(response);
            return [confirmation.question, answer].filter(Boolean).join('\n');
        },

        _persistedConfirmationAnswer(content) {
            const value = String(content || '');
            if (!value.trimStart().startsWith('<confirmation_response ')
                || !value.trimEnd().endsWith('</confirmation_response>')) return null;
            const answerMarker = '\nUser answered:';
            const answerStart = value.lastIndexOf(answerMarker);
            const closingStart = value.lastIndexOf('\n</confirmation_response>');
            if (answerStart < 0 || closingStart <= answerStart) return null;
            const answer = value.slice(answerStart + answerMarker.length, closingStart).trim();
            return answer || '已确认';
        },

        _reconstructTurns(messages) {
            const turns = [];
            let currentAssistant = null;
            let roundIndex = 0;
            for (const msg of messages) {
                if (msg.role === 'user') {
                    if (currentAssistant) { turns.push(currentAssistant); currentAssistant = null; }
                    roundIndex++;
                    const confirmationAnswer = msg.is_confirmation_response
                        ? (msg.content || '已确认') : this._persistedConfirmationAnswer(msg.content);
                    turns.push({
                        role: 'user',
                        content: confirmationAnswer === null ? (msg.content || '') : confirmationAnswer,
                        roundIndex,
                        requestId: msg.request_id || null,
                        isConfirmationResponse: confirmationAnswer !== null,
                    });
                } else if (msg.role === 'assistant') {
                    if (currentAssistant && msg.reply_id && currentAssistant.replyId
                        && msg.reply_id !== currentAssistant.replyId) {
                        turns.push(currentAssistant);
                        currentAssistant = null;
                    }
                    const newContent = msg.content || '';
                    if (currentAssistant) {
                        // Merge consecutive assistant messages within same round
                        if (newContent.trim()) {
                            currentAssistant.content = currentAssistant.content.trim()
                                ? currentAssistant.content + '\n\n' + newContent
                                : newContent;
                        }
                    } else {
                        currentAssistant = {
                            role: 'assistant', content: newContent,
                            replyId: msg.reply_id || null,
                            toolCalls: [], artifacts: [], confirmation: null,
                            isThinking: false, isResponding: false, _copied: false,
                        };
                    }
                    if (Array.isArray(msg.accepted_artifacts)) {
                        currentAssistant.acceptedChartArtifacts = msg.accepted_artifacts;
                        for (const art of msg.accepted_artifacts) this._addTurnArtifact(currentAssistant, art, this.currentSessionId);
                    }
                } else if (msg.role === 'tool' && currentAssistant) {
                    const c = msg.content || '';
                    const chartMatch = c.match(/Chart saved:\s*(sessions\/\S+\.html)/);
                    if (chartMatch) {
                        const art = this._chartArtifactFromText(c);
                        if (art) this._addTurnArtifact(currentAssistant, art, this.currentSessionId);
                    }
                }
            }
            if (currentAssistant) turns.push(currentAssistant);
            return turns.filter(turn => turn.role !== 'assistant'
                || turn.content.trim() || turn.artifacts.length || turn.confirmation);
        },

        async _scrollToRequestedReply(sessionId) {
            const query = new URLSearchParams(window.location.search);
            const replyId = query.get('reply_id');
            this.replyNavigationError = '';
            if (query.get('session_id') !== sessionId || !replyId) return;
            if (!this.turns.some(turn => turn.role === 'assistant' && turn.replyId === replyId)) {
                this.replyNavigationError = '原答定位未找到，请核对该会话的原答链接';
                return;
            }
            await this.$nextTick();
            requestAnimationFrame(() => {
                if (this.currentSessionId !== sessionId) return;
                const original = document.getElementById(`reply-${replyId}`);
                if (original) original.scrollIntoView({block: 'start'});
            });
        },

        _scrollToBottom() {
            requestAnimationFrame(() => {
                const el = document.getElementById('messages-container');
                if (el) el.scrollTop = el.scrollHeight;
            });
        },

        _setupRenderObserver() {
            const container = document.getElementById('messages-container');
            if (!container || this._observerSetup) return;
            this._observerSetup = true;
            const self = this;
            const observer = new MutationObserver((mutations) => {
                // Skip mermaid/plotly rendering while streaming to avoid errors on incomplete code blocks
                if (self.isLoading) return;
                let needsRender = false;
                for (const mutation of mutations) {
                    for (const node of mutation.addedNodes) {
                        if (node.nodeType === 1 && (
                            (node.querySelector && (node.querySelector('.mermaid:not([data-processed])') || node.querySelector('.plotly-chart:not([data-processed])'))) ||
                            node.matches && (node.matches('.mermaid:not([data-processed])') || node.matches('.plotly-chart:not([data-processed])'))
                        )) {
                            needsRender = true;
                            break;
                        }
                    }
                    if (needsRender) break;
                }
                if (needsRender) {
                    requestAnimationFrame(() => self._renderMermaidInElement(container));
                }
            });
            observer.observe(container, { childList: true, subtree: true });
        },
    };
}
