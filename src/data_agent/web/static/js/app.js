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
        sessionReadOnlyReason: '',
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
        configModal: { show: false, model_id: '', api_base: '', api_key: '', has_key: false, main_reasoning_effort: '', saving: false },
        methodMaterials: [],
        managementCenter: { show: false, loading: false },

        // Artifacts modal
        artifactsModal: { show: false, sessionId: '', items: [] },
        sessionArtifacts: [],

        // Analysis state
        analysisState: null,
        _analysisRequestGeneration: 0,

        // Bind-to-project modal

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
        // Stores: { turns, isLoading, tokenPct, isCompact, _interrupted }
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
                _interrupted: false,
                runGeneration: 0,
                _localStreamActive: false,
                _localRunId: null,
                _historyRunKey: null,
                _historyRevision: null,
                _snapshotGeneration: 0,
                readOnly: false,
                readOnlyReason: '',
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
            s.readOnlyReason = this.sessionReadOnlyReason;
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
            this.sessionReadOnlyReason = s.readOnlyReason || '';
        },

        _syncSessionUrl(sessionId) {
            const url = new URL(window.location.href);
            if (url.searchParams.get('session_id') !== sessionId) {
                url.searchParams.delete('reply_id');
                url.searchParams.delete('answer_id');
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
                this.loadModelInfo(),
            ]);
            const requestedSessionId = new URLSearchParams(window.location.search).get('session_id');
            if (requestedSessionId) {
                // A recent-list entry is not an existence or permission proof.
                // Resolve the exact target through the normal backend reader.
                const loaded = await this.switchSession(requestedSessionId);
                if (loaded !== false) await this._scrollToRequestedReply(requestedSessionId);
                else if (['reply_id', 'answer_id'].some(key => new URLSearchParams(window.location.search).has(key))) {
                    this.replyNavigationError = '原答会话不存在或当前不可访问，请核对原答链接';
                }
            }
            document.addEventListener('click', (e) => {
                if (this.activePopover && !e.target.closest('[data-popover]')) {
                    this.activePopover = null;
                }
            });
            this._setupRenderObserver();
            // Refresh on tab focus
            document.addEventListener('visibilitychange', () => {
                if (!document.hidden && this.currentSessionId) {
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


        get popoverTargetId() {
            if (!this.activePopover) return '';
            if (this.activePopover.startsWith('s-')) return this.activePopover.slice(2);
            if (this.activePopover.startsWith('u-')) return this.activePopover.slice(2);
            if (this.activePopover.startsWith('proj-')) return this.activePopover.slice(5);
            return '';
        },

        // --- Model ---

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
                    main_reasoning_effort: data.main_reasoning_effort ?? '',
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
                // An empty value is a real choice ("not set"), so it is sent as
                // an empty string rather than omitted or replaced by a tier.
                body.main_reasoning_effort = this.configModal.main_reasoning_effort || '';
                const response = await fetch('/api/config', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body),
                });
                if (!response.ok) {
                    const detail = await response.json().catch(() => ({}));
                    throw new Error(detail.error || `HTTP ${response.status}`);
                }
                this.modelName = this.configModal.model_id || this.modelName;
                this.configModal.show = false;
            } catch (e) {
                alert('保存失败：' + e.message);
            }
            this.configModal.saving = false;
        },

        async openManagementCenter() {
            this.managementCenter.show = true;
            this.managementCenter.loading = true;
            try {
                const response = await fetch('/api/skills');
                if (!response.ok) throw new Error(`HTTP ${response.status}`);
                this.methodMaterials = await response.json();
            } catch {
                this.showToast('方法材料加载失败');
            } finally {
                this.managementCenter.loading = false;
            }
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

        async rewindMessage(roundIndex, isControlResponse = false) {
            if (!this.currentSessionId || this.currentSessionId === '_pending_') return;
            const question = isControlResponse
                ? '从这次确认所属的原问题创建分支？新分支会填回原问题供编辑，原会话保留。'
                : '从这条消息创建分支？新分支会填回原问题供编辑，原会话保留。';
            if (!confirm(question)) return;
            await this._doRewind(roundIndex);
        },

        async showRewindDialog() {
            if (!this.currentSessionId || this.currentSessionId === '_pending_') return;
            this.rewindModal = { show: true, rounds: [], selectedRound: null, loading: true };
            try {
                const res = await fetch(`/api/sessions/${this.currentSessionId}/rewind-info`);
                const data = await res.json();
                if (!res.ok) throw new Error(data.message || '无法读取原会话轮次。');
                this.rewindModal.rounds = (data.rounds || []).map(r => ({
                    ...r,
                    user_preview: r.user_text || r.user_preview || '',
                    assistant_preview: r.assistant_summary || r.assistant_preview || '',
                }));
            } catch (error) {
                this.rewindModal.show = false;
                this.showToast(error.message);
            }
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
                // Going back forks the conversation at that boundary: the parent
                // keeps its messages and accepted answers, and the branch
                // inherits only the still-valid prefix. No data, receipt,
                // confirmation or authority is copied or rolled back.
                const res = await fetch(`/api/sessions/${this.currentSessionId}/branch`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ branch_name: `回退至 Round ${roundIndex}`, through_round: roundIndex - 1 }),
                });
                const data = await res.json();
                if (res.ok) {
                    const parentId = this.currentSessionId;
                    const newId = data.session_id || parentId;
                    delete this._sessionStates[parentId];
                    this.currentSessionId = null;
                    await this.switchSession(newId);
                    if (data.user_message) {
                        this.inputText = data.user_message;
                    }
                    this.showToast(`已从 Round ${roundIndex} 创建分支，原会话保留`);
                } else {
                    alert(data.message || data.error || '回退失败');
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

        async newSession(projectName = '') {
            if (this.isLoading && !confirm('任务正在运行，确认新建会话？')) return;
            this._saveCurrentState();
            if (!this._hasQueuedInput(this.currentSessionId)) this._stopRunObserver(this.currentSessionId);
            this._sessionViewGeneration += 1;
            this.currentSessionId = null;
            this.sessionReadOnly = false;
            this.sessionReadOnlyReason = '';
            this._analysisRequestGeneration += 1;
            this.analysisState = null;
            this.activeProjectName = projectName;
            this.analysisState = null;
            this.sessionArtifacts = [];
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
            if (!this._hasQueuedInput(this.currentSessionId)) this._stopRunObserver(this.currentSessionId);
            const viewGeneration = ++this._sessionViewGeneration;
            this.currentSessionId = sessionId;
            this._analysisRequestGeneration += 1;
            this.analysisState = null;
            this._syncSessionUrl(sessionId);
            this._restoreState(sessionId);
            this.activeProjectName = '';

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
                this.loadSessionArtifacts(sessionId),
            ]);
            this._scrollToBottom();
        },

        async deleteSession(sessionId) {
            if (!confirm('确认删除此会话？')) return;
            const res = await fetch(`/api/sessions/${sessionId}`, { method: 'DELETE' });
            // Immediately remove from local sessions array for instant UI update
            this.sessions = this.sessions.filter(s => s.session_id !== sessionId);
            this._stopRunObserver(sessionId);
            if (res.ok) this.queuedInput = this.queuedInput.filter(item => item.sessionId !== sessionId);
            delete this._sessionStates[sessionId];
            if (this.currentSessionId === sessionId) {
                this.currentSessionId = null;
                this._analysisRequestGeneration += 1;
            this.analysisState = null;
                this.turns = [];
                this.isLoading = false;
                this.tokenPct = 0;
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

        async deleteArtifactFromModal(artifact) {
            if (!artifact.id) return;
            if (!confirm('确认删除此产出物？')) return;
            try {
                const res = await fetch(`/api/sessions/${this.artifactsModal.sessionId}/artifacts/${encodeURIComponent(artifact.id)}`, { method: 'DELETE' });
                if (!res.ok) throw new Error((await res.json()).error || 'Artifact could not be deleted');
                this.artifactsModal.items = this.artifactsModal.items.filter(item => item.id !== artifact.id);
                await this.loadSessionArtifacts(this.artifactsModal.sessionId);
            } catch (e) {
                alert('Delete failed: ' + e.message);
            }
        },


        async loadAnalysisState(sessionId = this.currentSessionId) {
            const generation = ++this._analysisRequestGeneration;
            if (!sessionId || sessionId === '_pending_') {
                this.analysisState = null;
                return;
            }
            if (sessionId !== this.currentSessionId) return;
            try {
                const res = await fetch(`/api/sessions/${sessionId}/analysis`);
                const data = res.ok ? await res.json() : null;
                if (generation === this._analysisRequestGeneration && sessionId === this.currentSessionId) {
                    this.analysisState = data;
                }
            } catch {
                if (generation === this._analysisRequestGeneration && sessionId === this.currentSessionId) {
                    this.analysisState = null;
                }
            }
        },


        inflightReply(turn) {
            const state = this._sessionStates[this.currentSessionId];
            const reply = this.analysisState?.inflight_reply;
            if (!reply || !state || state.runStatus !== 'running' || state.runId !== reply.turn_id) return '';
            return state.turns.at(-1) === turn && !turn.replyId && !turn.content ? reply.content : '';
        },

        renderInflightReply(turn) {
            const text = this.inflightReply(turn);
            if (!text) return '';
            const artifacts = this.analysisState?.inflight_reply?.artifacts || [];
            return this.renderMarkdown(text) + artifacts.map(artifact => this._chartArtifactHtml(artifact)).join('');
        },

        async _refreshCompletedSession(sessionId) {
            if (!sessionId || sessionId === '_pending_') return false;
            const updates = [this.loadSessions()];
            if (sessionId === this.currentSessionId) {
                updates.push(this.loadAnalysisState(sessionId),
                    this.loadSessionArtifacts(sessionId));
            }
            await Promise.all(updates);
            return sessionId === this.currentSessionId;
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

        // --- Chat ---

        queuedInput: [],
        _hasQueuedInput(sessionId) {
            return this.queuedInput.some(item => item.sessionId === sessionId);
        },
        _queueInput(text, uploads, next = false) {
            const item = {sessionId: this.currentSessionId, text, uploads, requestKey: this._newRequestKey()};
            if (next) this.queuedInput.unshift(item);
            else this.queuedInput.push(item);
            this.inputText = '';
            this.uploadedFiles = [];
        },
        _drainQueuedInput(sessionId, state) {
            if (state.isLoading || state._localStreamActive || state.readOnly
                || !['completed', 'failed', 'cancelled', 'idle'].includes(state.runStatus)) return;
            const index = this.queuedInput.findIndex(item => item.sessionId === sessionId);
            if (index < 0) return;
            const [item] = this.queuedInput.splice(index, 1);
            void this._sendSessionMessage(sessionId, item.text, item.uploads, item);
        },

        async sendMessage() {
            const text = this.inputText.trim();
            if (this.sessionReadOnly || this.isUploading || (!text && !this.uploadedFiles.length)) return;
            const uploads = this.uploadedFiles.map(({upload_id, filename}) => ({upload_id, filename}));
            if (this.isLoading) {
                this._queueInput(text, uploads);
                this._watchRunState(this.currentSessionId, this._getSessionState(this.currentSessionId));
                this.showToast('已排队，本轮结束后自动发送');
                return;
            }
            this.inputText = '';
            if (!this.currentSessionId) this.currentSessionId = '_pending_';
            this._saveCurrentState();
            return this._sendSessionMessage(this.currentSessionId, text, uploads);
        },

        _migratePendingSession(sessionId, state) {
            delete this._sessionStates['_pending_'];
            this._sessionStates[sessionId] = state;
            for (const item of this.queuedInput) {
                if (item.sessionId === '_pending_') item.sessionId = sessionId;
            }
            if (this.currentSessionId === '_pending_') {
                this.currentSessionId = sessionId;
                this._syncSessionUrl(sessionId);
            }
        },

        _newRequestKey() {
            return Array.from(crypto.getRandomValues(new Uint32Array(4)), value => value.toString(16).padStart(8, '0')).join('');
        },

        async _sendSessionMessage(sseSessionId, text, attachedUploads, queued = null) {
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
            const state = this._getSessionState(sseSessionId);
            state._interrupted = false;
            state.runStatus = 'running';
            state.runId = null;
            state._localRunId = null;
            state.runGeneration = (state.runGeneration || 0) + 1;
            state._localStreamActive = true;
            state._historyRunKey = null;
            state.isLoading = true;
            const runGeneration = state.runGeneration;
            state.turns.push({ role: 'user', content: text, roundIndex: this._countUserTurns(state.turns) + 1 });
            state.turns.push({
                role: 'assistant', content: '', toolCalls: [], artifacts: [],
                confirmation: null, isThinking: true, isResponding: true, thinkingText: '思考中...', _copied: false,
            });
            const turn = state.turns[state.turns.length - 1];

            if (this.currentSessionId === sseSessionId) {
                this.connectionError = '';
                this._analysisRequestGeneration += 1;
                this.analysisState = null;
                this.turns = [...state.turns];
                this.isLoading = true;
                this._scrollToBottom();
            }
            let completedSessionId = sseSessionId;

            try {
                const body = { message: text, request_key: queued?.requestKey || this._newRequestKey() };
                if (sseSessionId && sseSessionId !== '_pending_') body.session_id = sseSessionId;
                else if (this.activeProjectName) body.project_name = this.activeProjectName;
                if (this.modelName) body.model_id = this.modelName;
                if (attachedUploads.length) body.uploads = attachedUploads;
                const post = () => fetch('/api/chat', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body),
                });
                const response = await post().catch(() => post());
                // A fetch response exposes headers before its SSE body.  Use
                // the server-issued id as the authoritative migration path;
                // `turn_start` remains the compatibility path for older
                // servers, but no longer gates current products on event timing.
                const responseSessionId = response.headers.get('X-Data-Agent-Session-Id');
                let effectiveSessionId = sseSessionId;
                if (sseSessionId === '_pending_' && responseSessionId) {
                    this._migratePendingSession(responseSessionId, state);
                    effectiveSessionId = responseSessionId;
                }
                if (!response.ok) {
                    const errData = await response.json().catch(() => ({ error: response.statusText }));
                    state.runStatus = response.status === 409 ? 'running' : 'failed';
                    completedSessionId = effectiveSessionId;
                    if (response.status === 409) {
                        if (queued) this.queuedInput.unshift(queued);
                        this._watchRunState(effectiveSessionId, state);
                    }
                    throw new Error(errData.error || `HTTP ${response.status}`);
                }
                if (!queued && attachedUploads.length) {
                    const acceptedIds = new Set(attachedUploads.map(file => file.upload_id));
                    this.uploadedFiles = this.uploadedFiles.filter(file => !acceptedIds.has(file.upload_id));
                }
                completedSessionId = await this._processSSE(response, turn, state, effectiveSessionId) || effectiveSessionId;
            } catch (e) {
                turn.isThinking = false;
                if (!['running', 'cancelling'].includes(state.runStatus)) turn.isResponding = false;
                turn.content += `\n\n**Connection error:** ${e.message}`; // i18n: Connection error
                if (this.currentSessionId === completedSessionId) this.connectionError = e.message;
            } finally {
                if (state.runGeneration !== runGeneration) return;
                const needsCompletionRefresh = state._localStreamActive;
                if (!state._localRunId) state._interruptPending = false;
                state._localStreamActive = false;
                if (!['running', 'cancelling'].includes(state.runStatus)) {
                    state.isLoading = false;
                    if (this.currentSessionId === completedSessionId) {
                        this.isLoading = false;
                        this.turns = [...state.turns];
                    }
                }
                // turn_end already refreshed this generation before EOF.
                // Only a stream without that terminal needs the fallback read.
                if (needsCompletionRefresh) await this._refreshCompletedSession(completedSessionId);
                this._watchRunState(completedSessionId, state, state.isLoading);
                this._drainQueuedInput(completedSessionId, state);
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
            this._analysisRequestGeneration += 1;
            this.analysisState = null;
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
                    roundIndex: this._countUserTurns(state.turns),
                    isConfirmationResponse: true,
                    isControlResponse: true,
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
                const needsCompletionRefresh = state._localStreamActive;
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
                if (needsCompletionRefresh) await this._refreshCompletedSession(completedSessionId);
                if (completedSessionId === this.currentSessionId) {
                    this._watchRunState(completedSessionId, state, state.isLoading);
                }
                this._drainQueuedInput(completedSessionId, state);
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

        async interruptTurn(redirect = false) {
            if (!this.currentSessionId) return;
            const sid = this.currentSessionId;
            const state = this._getSessionState(sid);
            if (state._interruptPending || state.runStatus !== 'running') return;
            if (redirect) {
                const text = this.inputText.trim();
                if (this.sessionReadOnly || this.isUploading || (!text && !this.uploadedFiles.length)) return;
                const uploads = this.uploadedFiles.map(({upload_id, filename}) => ({upload_id, filename}));
                this._queueInput(text, uploads, true);
            } else if (!confirm('停止当前对话？此操作无法撤销。')) return;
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
            this._appendExecutionNotice(state, notice);
            if (this.currentSessionId === sid) this.isLoading = state.isLoading;
            return true;
        },

        _appendExecutionNotice(state, notice) {
            if (!notice) return;
            let turn = state.turns[state.turns.length - 1];
            // Runtime status never edits the body of an accepted, identified
            // answer: its notice is a separate turn below it, live and after a
            // refresh alike, so copying the answer copies only the answer.
            if (turn?.replyId) turn = null;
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
            return (this.currentSessionId === sid || this._hasQueuedInput(sid)) && this._sessionStates[sid] === state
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
            state.readOnly = data.read_only === true;
            state.readOnlyReason = data.read_only_reason || '';
            state.tokenPct = data.token_usage?.pct || 0;
            state.tokenSupported = !!data.token_usage;
            this._applyRunState(sid, state, data.run_state || observedRun || {});
            if (!state.readOnly) {
                this._restoreActiveConfirmation(state, data.active_confirmation);
                this._restoreHistoricalConfirmations(state, data.historical_confirmations, previousConfirmations);
            }
            if (this.currentSessionId === sid) {
                this.activeProjectName = data.project_name || '';
                this._restoreState(sid);
                this.turns = [...state.turns];
                this.connectionError = '';
                if (historyChanged) this._scrollToBottom();
            }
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
                const loaded = this.analysisState?.inflight_revision;
                if (this.currentSessionId === sid && run.status === 'running' && run.product_revision > 0
                    && (loaded?.turn_id !== run.turn_id || loaded.version < run.product_revision)) {
                    await this.loadAnalysisState(sid);
                }
                return false;
            }
            const applied = await this._loadObservedSession(sid, state, run);
            if (applied && this._observationIsCurrent(sid, state, generation, viewGeneration)) {
                await this._refreshCompletedSession(sid);
                if (this._observationIsCurrent(sid, state, generation, viewGeneration)) {
                    this._drainQueuedInput(sid, state);
                }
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
            if (!sid || sid === '_pending_' || (this.currentSessionId !== sid && !this._hasQueuedInput(sid))) return;
            if (state._runWatcher) {
                if (immediate) state._runWatcher.wake();
                return;
            }
            // Observe visible runs and sessions with pending input. Read history
            // when durable status or revision changes; only the visible view
            // consumes its current product projection.
            const watcher = {timer: null, busy: false, stopped: false, wake: null};
            state._runWatcher = watcher;
            const poll = async () => {
                if (watcher.stopped || watcher.busy) return;
                if ((this.currentSessionId !== sid && !this._hasQueuedInput(sid)) || this._sessionStates[sid] !== state) {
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
                    if (!watcher.stopped && this.currentSessionId === sid
                        && this._observationIsCurrent(sid, state, generation, viewGeneration))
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
            const src = this._escapeHtml(this.artifactUrl(art.path, art.reply_query));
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
                    art && art.path === path &&
                    (art.reply_query || (art.type === 'chart' && this._artifactBelongsToSession(art, this.currentSessionId))));
                if (matches.length !== 1) return link;
                if (matches[0].type !== 'chart') {
                    return `[${label}](${this.artifactUrl(path, matches[0].reply_query)})`;
                }
                if (paths.has(path)) return link;
                paths.add(path);
                return this._chartArtifactHtml(matches[0]);
            });
            return { html, paths };
        },

        _placeAcceptedReferences(text, turn) {
            const placements = turn?.replyPlacements;
            if (!Array.isArray(placements) || !placements.length) return text;
            // Python offsets count Unicode code points. JS strings count code units.
            const characters = Array.from(text);
            const output = [];
            let start = 0;
            for (const placement of [...placements].sort((left, right) => left.start - right.start)) {
                const {start: begin, end} = placement;
                if (!Number.isInteger(begin) || !Number.isInteger(end) ||
                    begin < start || end <= begin || end > characters.length) continue;
                const label = characters.slice(begin, end).join('');
                let component;
                if (placement.artifact_id) {
                    const artifact = turn.acceptedChartArtifacts?.find(item => item.id === placement.artifact_id);
                    if (!artifact) continue;
                    if (artifact.type === 'chart') {
                        const captionEnd = label.lastIndexOf('\n\n');
                        const caption = captionEnd < 0 ? '' : label.slice(0, captionEnd) + '\n\n';
                        component = caption + this._chartArtifactHtml(artifact);
                    } else {
                        const url = this._escapeHtml(this.artifactUrl(artifact.path));
                        component = label + '\n\n<a href="' + url + '" download>下载文件</a>';
                    }
                } else if (placement.reply_id && this.currentSessionId) {
                    const query = new URLSearchParams({
                        session_id: this.currentSessionId, reply_id: placement.reply_id,
                    });
                    component = '<a href="/?' + this._escapeHtml(query.toString()) + '">' +
                        this._escapeHtml(label) + '</a>';
                }
                if (component === undefined) continue;
                output.push(characters.slice(start, begin).join(''), component);
                start = end;
            }
            output.push(characters.slice(start).join(''));
            return output.join('');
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
            const placed = new Set((turn.replyPlacements || []).map(placement => placement.artifact_id));
            return artifacts.filter(art => !placed.has(art.id) && !accepted.has(art.path) && !refs.some(ref => this._artifactMatchesChartRef(art, ref)));
        },

        renderMarkdown(text, turn = null, allowArtifacts = true) {
            if (!text) return '';
            // Pre-process: extract Plotly JSON outside code blocks
            if (allowArtifacts) {
                if (turn?.answerId && Array.isArray(turn.replyPlacements)) {
                    const placed = this._placeAcceptedReferences(text, turn);
                    text = this._renderAcceptedChartLinks(placed, turn).html;
                } else {
                    text = this._normalizeChartWrappers(text);
                    text = this._replaceChartReferences(text, turn);
                    text = this._extractPlotlyJson(text);
                }
            }
            // Extract math before markdown parsing
            const mathResult = this._extractMath(text);
            try {
                if (!this._markedReady) this._setupMarked();
                // Accepted evidence details are exact accepted text fragments, with no
                // turn artifact authority. Tables/math share the body renderer;
                // links, images, arbitrary HTML and chart code remain inert text.
                // Fixed host fold tokens preserve the literal text boundary.
                let renderer;
                if (!allowArtifacts) {
                    renderer = new marked.Renderer();
                    const hostBlocks = new Set([
                        '<details><summary>观测与日均详情</summary>',
                        '<details><summary>原方法与范围审计详情</summary>',
                        '<details><summary>源整体审计</summary>', '</details>',
                    ]);
                    renderer.html = token => {
                        const raw = token.raw || token.text || '';
                        return hostBlocks.has(raw.replace(/[\r\n]+$/, '')) ? raw : this._escapeHtml(raw);
                    };
                    for (const kind of ['link', 'image']) {
                        renderer[kind] = token => this._escapeHtml(token.raw || token.text || '');
                    }
                }
                let html = marked.parse(mathResult.text, renderer ? { renderer } : undefined);
                // Restore math placeholders with KaTeX output
                html = this._restoreMath(html, mathResult.mathBlocks);
                html = html.replace(/<table>/g, '<div class="markdown-table-scroll" tabindex="0" aria-label="Scrollable data table"><table>')
                    .replace(/<\/table>/g, '</table></div>');
                return html;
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

        async loadReplyEvidence(turn) {
            const sid = this.currentSessionId;
            if (!sid || !turn.replyId || !turn.answerId || turn.evidenceLoading) return;
            turn.evidenceLoading = true;
            turn.evidenceError = '';
            turn.evidenceView = null;
            try {
                const response = await fetch(`/api/sessions/${encodeURIComponent(sid)}/replies/${encodeURIComponent(turn.replyId)}/evidence`);
                const view = await response.json();
                if (!response.ok) throw new Error(view.error || '正式证据读取失败');
                if (view.answer_id !== turn.answerId || view.body !== turn.content)
                    throw new Error('证据与当前显示的正式答复不一致');
                if (this.currentSessionId === sid) turn.evidenceView = view;
            } catch (error) {
                if (this.currentSessionId === sid) turn.evidenceError = error.message || '正式证据不可读取';
            } finally {
                turn.evidenceLoading = false;
            }
        },

        evidenceQuantities(turn) {
            return Object.entries(turn.evidenceView?.answer_references || {})
                .filter(([, row]) => row.kind === 'quantity');
        },

        evidenceSources(turn) {
            const sources = new Map();
            for (const rows of Object.values(turn.evidenceView?.source_versions || {})) {
                if (!Array.isArray(rows)) continue;
                for (const row of rows) {
                    if (!row || typeof row.dataset !== 'string' || typeof row.version_id !== 'string') continue;
                    sources.set(JSON.stringify([row.dataset, row.version_id]), row);
                }
            }
            return [...sources.values()];
        },

        evidenceContext(turn, claimId) {
            const view = turn.evidenceView;
            if (!view || typeof view.body !== 'string') return '';
            const chars = Array.from(view.body); // Saved trace offsets use Unicode code points.
            return [...new Set((view.parts || [])
                .filter(row => (row.kind === 'claim' && row.ref === claimId ||
                    row.kind === 'text' && Array.isArray(row.claim_refs) && row.claim_refs.includes(claimId)) &&
                    Number.isInteger(row.start) && Number.isInteger(row.end) &&
                    row.start >= 0 && row.end > row.start && row.end <= chars.length)
                .map(row => chars.slice(row.start, row.end).join('')))].join('\n\n');
        },

        evidenceValue(value) {
            return typeof value === 'string' ? value : JSON.stringify(value, null, 2);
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

        artifactUrl(path, replyQuery = '') {
            if (!path) return '';
            // Encode each segment but preserve slashes so Flask <path:> routes correctly
            const url = '/api/files/' + path.split('/').map(encodeURIComponent).join('/');
            return replyQuery ? url + '?' + replyQuery : url;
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
                        this._migratePendingSession(data.session_id, state);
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
                        this._stopThinkingCycle();
                        turn.thinkingText = data.purpose === 'publication_review' ? '正在复核本轮答复…' : '正在分析本轮问题…';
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
                    turn.thinkingText = '正在处理本轮数据…';
                    turn.toolCalls ||= [];
                    if (!turn.toolCalls.some(step => step.id === data.tool_call_id)) {
                        turn.toolCalls.push({id: data.tool_call_id, label: data.progress_label || '处理本轮请求',
                            status: 'running'});
                    }
                    break;
                case 'products_changed':
                    // Existing session/generation checks above guard this GET;
                    // the response also checks currentSessionId before applying.
                    this.loadAnalysisState(sessionId);
                    break;
                case 'tool_issue':
                    // The paired tool result carries the bounded explanation.
                    break;
                case 'tool_result':
                    turn.isResponding = true;
                    turn.isThinking = true;
                    turn.thinkingText = '处理结果中...';
                    const step = turn.toolCalls?.find(entry => entry.id === data.tool_call_id);
                    if (step) {
                        step.status = data.web?.status === 'failed' ? 'failed' : 'done';
                        turn.thinkingText = '正在整理已取得的结果…';
                    }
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
                        turn.answerId = data.answer_id || null;
                        turn.replyPlacements = data.reply_placements;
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
            return turns.filter(t => t.role === 'user' && !t.isControlResponse).length;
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
                    const isControlResponse = !!msg.confirmation_request_id ||
                        (msg.confirmation_display !== null && typeof msg.confirmation_display === 'object' &&
                            !Array.isArray(msg.confirmation_display));
                    if (!isControlResponse) roundIndex++;
                    const confirmationAnswer = msg.is_confirmation_response
                        ? (msg.content || '已确认') : this._persistedConfirmationAnswer(msg.content);
                    turns.push({
                        role: 'user',
                        content: confirmationAnswer === null ? (msg.content || '') : confirmationAnswer,
                        roundIndex,
                        requestId: msg.request_id || null,
                        isConfirmationResponse: confirmationAnswer !== null,
                        isControlResponse,
                    });
                } else if (msg.role === 'assistant') {
                    if (currentAssistant && msg.reply_id && currentAssistant.replyId
                        && msg.reply_id !== currentAssistant.replyId && currentAssistant.content.trim()) {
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
                    if (msg.answer_id) {
                        currentAssistant.replyId = msg.reply_id;
                        currentAssistant.answerId = msg.answer_id;
                        currentAssistant.replyPlacements = msg.reply_placements;
                        currentAssistant.content = newContent;
                    }
                    if (Array.isArray(msg.accepted_artifacts)) {
                        currentAssistant.acceptedChartArtifacts = msg.accepted_artifacts;
                        for (const art of msg.accepted_artifacts) this._addTurnArtifact(currentAssistant, art, this.currentSessionId);
                    }
                } else if (msg.role === 'tool' && currentAssistant && msg.progress_label && msg.tool_call_id) {
                    currentAssistant.toolCalls.push({
                        id: msg.tool_call_id, label: msg.progress_label, status: msg.progress_status,
                    });
                }
            }
            if (currentAssistant) turns.push(currentAssistant);
            return turns.filter(turn => turn.role !== 'assistant'
                || turn.content.trim() || turn.artifacts.length || turn.confirmation);
        },

        async _scrollToRequestedReply(sessionId) {
            const query = new URLSearchParams(window.location.search);
            const requestedReply = query.get('reply_id');
            const answerId = query.get('answer_id');
            this.replyNavigationError = '';
            if (query.get('session_id') !== sessionId || !(requestedReply || answerId)) return;
            const matches = this.turns.filter(turn => turn.role === 'assistant'
                && (!requestedReply || turn.replyId === requestedReply)
                && (!answerId || turn.answerId === answerId));
            if (matches.length !== 1 || !matches[0].replyId) {
                this.replyNavigationError = '原答定位未找到，请核对该会话的原答链接';
                return;
            }
            const replyId = matches[0].replyId;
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
