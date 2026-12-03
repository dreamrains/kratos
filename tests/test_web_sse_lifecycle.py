from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
APP_JS = ROOT / "src" / "data_agent" / "web" / "static" / "js" / "app.js"


NODE_CONTRACT = r"""
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const appPath = process.argv[2];
const scenario = process.argv[3];
let fetchImpl = async () => { throw new Error('unexpected fetch'); };

const documentStub = {
  hidden: false,
  addEventListener() {},
  getElementById() { return null; },
};
const windowStub = {
  location: { href: 'http://localhost/' },
  history: { replaceState() {} },
};
const context = {
  console,
  TextDecoder,
  TextEncoder,
  Blob,
  crypto: require('crypto').webcrypto,
  URL,
  URLSearchParams,
  clearInterval,
  clearTimeout,
  document: documentStub,
  fetch: (...args) => fetchImpl(...args),
  requestAnimationFrame: callback => callback(),
  setInterval,
  // A visible idle observer deliberately stays subscribed. Its long polling
  // timer must not keep this isolated Node process alive after the assertions.
  setTimeout: (callback, ms, ...args) => {
    const timer = setTimeout(callback, ms, ...args);
    if (ms >= 1000) timer.unref();
    return timer;
  },
  window: windowStub,
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(appPath, 'utf8') + '\nthis.__chatApp = chatApp;', context);

const encoder = new TextEncoder();

function makeApp() {
  const app = context.__chatApp();
  app._syncSessionUrl = () => {};
  app._scrollToBottom = () => {};
  app._renderMermaidInElement = () => {};
  app._stopThinkingCycle = () => {};
  app.loadSessions = async () => {};
  app.loadAnalysisState = async () => {};
  app.loadSessionArtifacts = async () => {};
  return app;
}

function streamResponse(chunks, sessionId = 'session-a') {
  const queue = chunks.map(chunk => typeof chunk === 'string' ? encoder.encode(chunk) : chunk);
  let index = 0;
  return {
    ok: true,
    status: 200,
    headers: { get: name => name === 'X-Data-Agent-Session-Id' ? sessionId : null },
    body: {
      getReader() {
        return {
          async read() {
            if (index < queue.length) return { done: false, value: queue[index++] };
            return { done: true, value: undefined };
          },
        };
      },
    },
    async json() { return {}; },
  };
}

function jsonResponse(payload) {
  return {
    ok: true,
    status: 200,
    async json() { return payload; },
  };
}

const completeSSE = [
  'event: turn_start\ndata: {"session_id":"session-a"}\n\n' +
  'event: text_delta\ndata: {"text":"done"}\n\n' +
  'event: turn_end\ndata: {"session_id":"session-a","status":"completed"}\n\n',
];

async function queuedAttachmentKeepsItsOwnerAfterPendingMigration() {
  const app = makeApp();
  let allowFirstResponse, finishQueued, queuedResponse;
  const firstResponse = new Promise(resolve => { allowFirstResponse = resolve; });
  const queuedTerminal = new Promise(resolve => { finishQueued = resolve; });
  const queuedStarted = new Promise(resolve => { queuedResponse = resolve; });
  const posts = [];
  fetchImpl = async (url, request) => {
    if (url !== '/api/chat') return jsonResponse({messages:[],run_state:{status:'idle'}});
    posts.push(JSON.parse(request.body));
    if (posts.length === 1) {
      await firstResponse;
      return streamResponse([
        'event: turn_start\ndata: {"session_id":"session-a","turn_id":"first"}\n\n',
        'event: turn_end\ndata: {"session_id":"session-a","turn_id":"first","status":"completed"}\n\n',
      ]);
    }
    queuedResponse();
    await queuedTerminal;
    return streamResponse(completeSSE, 'session-a');
  };
  app.inputText = 'first question';
  const initial = app.sendMessage();
  assert.strictEqual(app.currentSessionId, '_pending_');
  app.uploadedFiles = [{upload_id:'ticket-a',filename:'source-a.csv'}];
  app.showToast = () => {};
  await app.sendMessage();
  assert.strictEqual(app.uploadedFiles.length, 0);
  assert.strictEqual(app.inputText, '');
  assert.strictEqual(posts.length, 1);
  app.currentSessionId = 'session-b';
  app.inputText = 'unsubmitted input from B';
  app.uploadedFiles = [{upload_id:'ticket-b',filename:'source-b.csv'}];
  allowFirstResponse();
  await queuedStarted;
  assert.strictEqual(app.currentSessionId, 'session-b');
  assert.strictEqual(posts[1].session_id, 'session-a');
  assert.strictEqual(posts[1].message, '分析文件: source-a.csv');
  assert.deepStrictEqual(posts[1].uploads,[{upload_id:'ticket-a',filename:'source-a.csv'}]);
  assert.strictEqual(app.inputText, 'unsubmitted input from B');
  assert.strictEqual(app.uploadedFiles[0].upload_id, 'ticket-b');
  finishQueued();
  await initial;
}

async function observedQueueDrainsAfterSwitchAndRedirectWaitsForTerminal(redirect) {
  const {app,state,question,answer} = observerFixture();
  let run = {session_id:'session-a',turn_id:'first',status:'running',updated_at:'1'};
  const posts = [];
  const stops = [];
  fetchImpl = async (url, request) => {
    if (url === '/api/chat/interrupt') {
      stops.push(JSON.parse(request.body));
      run = {...run,status:'cancelling',updated_at:'2'};
      return jsonResponse({status:'cancelling'});
    }
    if (url === '/api/chat') {
      posts.push(JSON.parse(request.body));
      return streamResponse(completeSSE);
    }
    if (url === '/api/sessions/session-a/run-state') return jsonResponse(run);
    if (url === '/api/sessions/session-a') {
      return jsonResponse({session_id:'session-a',history_revision:1,
        messages:run.status === 'completed' ? [question,answer] : [question],run_state:run});
    }
    assert.ok(url.startsWith('/api/sessions/session-b'),url);
    return jsonResponse({session_id:'session-b',messages:[{role:'user',content:'B original'}],
      run_state:{session_id:'session-b',status:'idle'},project_name:'B project'});
  };
  app.showToast = () => {};
  await app._loadObservedSession('session-a',state);
  app.inputText = 'ordinary input for A';
  await app.sendMessage();
  if (redirect) {
    app.inputText = 'priority input for A';
    app.uploadedFiles = [{upload_id:'priority-ticket',filename:'priority.csv'}];
    await app.interruptTurn(true);
    assert.deepStrictEqual(stops,[{session_id:'session-a',turn_id:'first'}]);
  }
  assert.strictEqual(posts.length,0);
  await app.switchSession('session-b');
  app.inputText = 'unsent B draft';
  assert.ok(state._runWatcher, 'session A retained its queued work after switching');
  run = {...run,status:redirect ? 'cancelled' : 'completed',updated_at:'3'};
  try {
    await state._runWatcher.wake();
    assert.deepStrictEqual(posts[0],redirect ? {session_id:'session-a',
      message:'priority input for A\n分析文件: priority.csv',
      uploads:[{upload_id:'priority-ticket',filename:'priority.csv'}]}
      : {session_id:'session-a',message:'ordinary input for A'});
    assert.strictEqual(app.currentSessionId,'session-b');
    assert.strictEqual(app.inputText,'unsent B draft');
    assert.strictEqual(app.activeProjectName,'B project');
    assert.strictEqual(app.turns[0].content,'B original');
    if (!redirect) assert.strictEqual(stops.length,0);
  } finally {
    app._stopRunObserver('session-a');
    app._stopRunObserver('session-b');
  }
}

async function normalChatUsesOneCompletionRefresh() {
  const app = makeApp();
  const analysisCalls = [];
  app.inputText = 'analyze';
  app.loadAnalysisState = async sessionId => { analysisCalls.push(sessionId); };
  fetchImpl = async url => {
    assert.strictEqual(url, '/api/chat');
    return streamResponse(completeSSE);
  };

  await app.sendMessage();

  assert.strictEqual(app.currentSessionId, 'session-a');
  assert.strictEqual(app.isLoading, false);
  assert.deepStrictEqual(analysisCalls, ['session-a']);
}

async function uploadedFileReferencesAreAddedExactlyOnce() {
  const app = makeApp();
  let requestBody = null;
  app.inputText = '分析这两个文件\n分析文件: M01-sales.csv';
  app.uploadedFiles = [
    {upload_id:'upload-1', filename:'M01-sales.csv'},
    {upload_id:'upload-2', filename:'M01-costs.csv'},
  ];
  app.loadAnalysisState = async () => {};
  fetchImpl = async (url, options) => {
    assert.strictEqual(url, '/api/chat');
    requestBody = JSON.parse(options.body);
    return streamResponse(completeSSE);
  };

  await app.sendMessage();

  const userText = app._sessionStates['session-a'].turns[0].content;
  for (const text of [requestBody.message, userText]) {
    assert.strictEqual((text.match(/^分析文件: M01-sales\.csv$/gm) || []).length, 1);
    assert.strictEqual((text.match(/^分析文件: M01-costs\.csv$/gm) || []).length, 1);
  }
  assert.deepStrictEqual(requestBody.uploads, [
    {upload_id:'upload-1', filename:'M01-sales.csv'},
    {upload_id:'upload-2', filename:'M01-costs.csv'},
  ]);
  assert.deepStrictEqual(app.uploadedFiles, []);
}

async function confirmationResumeUsesCompletionRefresh() {
  const app = makeApp();
  const analysisCalls = [];
  const confirmation = {
    confirmation_id: 'confirm-1',
    version: 1,
    _idempotencyKey: 'resume-key',
    _resuming: false,
    _error: '',
  };
  const state = app._emptySessionState();
  state.turns = [{
    role: 'assistant',
    content: '',
    confirmation,
    isThinking: false,
    toolCalls: [],
    artifacts: [],
  }];
  app.currentSessionId = 'session-a';
  app._sessionStates['session-a'] = state;
  app.turns = state.turns;
  app.loadAnalysisState = async sessionId => { analysisCalls.push(sessionId); };
  const originalProcessSSE = app._processSSE.bind(app);
  app._processSSE = async (...args) => {
    assert.strictEqual(app.isLoading, true);
    assert.strictEqual(state.isLoading, true);
    return originalProcessSSE(...args);
  };
  fetchImpl = async url => {
    assert.strictEqual(url, '/api/chat/resume');
    return streamResponse(completeSSE, null);
  };

  await app.resumeConfirmation('continue', confirmation);

  assert.strictEqual(state._resuming, false);
  assert.strictEqual(app.isLoading, false);
  assert.deepStrictEqual(analysisCalls, ['session-a']);
  assert.strictEqual(
    state.turns.filter(turn => turn.role === 'assistant' && !turn.content && !turn.confirmation && !turn.isThinking).length,
    0,
  );
}

async function persistedConfirmationProtocolIsReconstructedAsFriendlyAnswer() {
  const app = makeApp();
  const turns = app._reconstructTurns([
    { role: 'user', content: '请选择拟合方法' },
    {
      role: 'user',
      content: '<confirmation_response confirmation_id="confirm-1">\nOriginal question: choose\nUser answered: confirm_method\n</confirmation_response>',
    },
    { role: 'assistant', content: '已继续分析' },
  ]);

  assert.strictEqual(turns.length, 3);
  assert.strictEqual(turns[1].content, 'confirm_method');
  assert.strictEqual(turns[1].isConfirmationResponse, true);
  assert.strictEqual(turns[1].content.includes('<confirmation_response'), false);
}

async function boundConfirmationResponseKeepsItsOriginalRewindRound() {
  const app=makeApp(), rewinds=[], questions=[];
  app.currentSessionId='session-a';
  const turns=app._reconstructTurns([
    {role:'user',request_id:'original-a',content:'原问题A'},
    {role:'assistant',content:'请选择口径'},
    {role:'user',confirmation_request_id:'original-a',is_confirmation_response:true,
      confirmation_display:{question:'口径',answer:'全表'},content:'口径\n全表'},
    {role:'assistant',content:'原结果A'},
    {role:'user',request_id:'original-b',content:'独立问题B'},
  ]);
  const users=turns.filter(turn=>turn.role==='user');
  assert.deepStrictEqual(Array.from(users,turn=>turn.roundIndex),[1,1,2]);
  assert.strictEqual(users[1].isControlResponse,true);
  assert.strictEqual(users[1].isConfirmationResponse,true);
  assert.strictEqual(app._countUserTurns(turns),2);
  context.confirm=message=>{questions.push(message);return true;};
  app._doRewind=async round=>{rewinds.push(round);};
  await app.rewindMessage(users[1].roundIndex,users[1].isControlResponse);
  assert.deepStrictEqual(rewinds,[1]);
  assert.ok(questions[0].includes('所属的原问题'));
  // Legacy display syntax alone does not establish a control-message owner.
  const legacy=app._reconstructTurns([
    {role:'user',content:'原问题'},
    {role:'user',content:'<confirmation_response confirmation_id="old">\nUser answered: all\n</confirmation_response>'},
  ]);
  assert.strictEqual(app._countUserTurns(legacy),2);
}

async function chunkedSSEPreservesEventStateAndFlushesEOF() {
  const app = makeApp();
  app.loadAnalysisState = async () => {};
  const state = app._emptySessionState();
  const turn = { role: 'assistant', content: '', isThinking: true, isResponding: true, toolCalls: [], artifacts: [] };
  const eventTypes = [];
  const originalHandleEvent = app._handleEvent.bind(app);
  app.currentSessionId = 'session-a';
  app._sessionStates['session-a'] = state;
  app._handleEvent = (...args) => {
    eventTypes.push(args[0]);
    return originalHandleEvent(...args);
  };
  const payload = encoder.encode(
    'event: turn_start\ndata: {"session_id":"session-a"}\n\n' +
    'event: text_delta\ndata: {"text":"分块完成"}\n\n' +
    'event: turn_end\ndata: {"session_id":"session-a","status":"completed"}'
  );
  const oneByteChunks = Array.from(payload, byte => Uint8Array.of(byte));

  const effectiveSessionId = await app._processSSE(
    streamResponse(oneByteChunks), turn, state, 'session-a'
  );

  assert.strictEqual(effectiveSessionId, 'session-a');
  assert.deepStrictEqual(eventTypes, ['turn_start', 'text_delta', 'turn_end']);
  assert.strictEqual(turn.content, '分块完成');
  assert.strictEqual(turn.isThinking, false);
  assert.strictEqual(turn.isResponding, false);
}

async function switchingSessionDoesNotProjectBackgroundCompletion() {
  const app = makeApp();
  const analysisCalls = [];
  let releaseSecondRead;
  let markSecondReadStarted;
  const secondReadStarted = new Promise(resolve => { markSecondReadStarted = resolve; });
  const first = encoder.encode('event: turn_start\ndata: {"session_id":"session-a"}\n\n');
  const second = encoder.encode(
    'event: text_delta\ndata: {"text":"background done"}\n\n' +
    'event: turn_end\ndata: {"session_id":"session-a","status":"completed"}\n\n'
  );
  let readIndex = 0;
  const response = {
    ok: true,
    status: 200,
    headers: { get: name => name === 'X-Data-Agent-Session-Id' ? 'session-a' : null },
    body: {
      getReader() {
        return {
          async read() {
            readIndex += 1;
            if (readIndex === 1) return { done: false, value: first };
            if (readIndex === 2) {
              markSecondReadStarted();
              return new Promise(resolve => { releaseSecondRead = resolve; });
            }
            return { done: true, value: undefined };
          },
        };
      },
    },
    async json() { return {}; },
  };
  app.inputText = 'analyze in background';
  app.loadAnalysisState = async sessionId => { analysisCalls.push(sessionId); };
  fetchImpl = async () => response;

  const sending = app.sendMessage();
  await secondReadStarted;
  const foregroundState = app._emptySessionState();
  foregroundState.turns = [{ role: 'user', content: 'foreground session' }];
  app._sessionStates['session-b'] = foregroundState;
  app.currentSessionId = 'session-b';
  app.turns = foregroundState.turns;
  releaseSecondRead({ done: false, value: second });
  await sending;

  assert.strictEqual(app.currentSessionId, 'session-b');
  assert.strictEqual(app.turns, foregroundState.turns);
  assert.strictEqual(app.turns[0].content, 'foreground session');
  assert.deepStrictEqual(analysisCalls, []);
  assert.strictEqual(app._sessionStates['session-a'].isLoading, false);
}

async function staleAnalysisResponseCannotOverwriteNewerProjection() {
  const app = context.__chatApp();
  const pending = [];
  app.currentSessionId = 'session-a';
  fetchImpl = async url => {
    assert.strictEqual(url, '/api/sessions/session-a/analysis');
    return new Promise(resolve => { pending.push(resolve); });
  };
  const older = app.loadAnalysisState('session-a');
  const newer = app.loadAnalysisState('session-a');
  assert.strictEqual(pending.length, 2);

  pending[1](jsonResponse({ inflight_reply: { turn_id:'new', content:'new' } }));
  await newer;
  pending[0](jsonResponse({ inflight_reply: { turn_id:'old', content:'old' } }));
  await older;

  assert.strictEqual(app.analysisState.inflight_reply.turn_id, 'new');
}

async function executionNoticesSurviveReplayWithoutDuplication() {
  for (const status of ['failed', 'cancelled']) {
    const app = makeApp();
    const notice = status === 'failed' ? '**执行失败：** transport stopped' : '**已停止：** cancelled';
    app.inputText = 'analyze';
    app.loadAnalysisState = async () => {};
    fetchImpl = async () => streamResponse([
      'event: turn_start\ndata: {"session_id":"session-a"}\n\n' +
      'event: error\ndata: {"message":"transport stopped"}\n\n' +
      'event: turn_end\ndata: ' + JSON.stringify({session_id:'session-a',status,execution_notice:notice}) + '\n\n'
    ]);
    await app.sendMessage();
    const live = app.turns[app.turns.length - 1].content;
    const state = app._emptySessionState();
    state.turns = app._reconstructTurns([{role:'user',content:'analyze'}, {role:'assistant',content:notice}]);
    app._applyRunState('session-a', state, {status,notice});
    assert.strictEqual(state.turns[state.turns.length - 1].content, live);
    assert.strictEqual(live, notice);
    assert.strictEqual(state.isLoading, false);
  }
}

async function evidenceDetailsKeepTheExactAcceptedBodyAndRejectForeignOrLateViews() {
  const app = makeApp();
  app.currentSessionId = 'session-a';
  const body = '🔎 Published total: 30\nMethod: actual sum.\n';
  const turns = app._reconstructTurns([
    {role:'user',content:'compute'},
    {role:'assistant',content:'unpublished draft',reply_id:'reply-a'},
    {role:'tool',content:'raw internal receipt'},
    {role:'assistant',content:body,reply_id:'reply-a',answer_id:'answer-a'},
  ]);
  const cold = turns[turns.length - 1];
  assert.strictEqual(cold.content, body);
  assert.strictEqual(cold.answerId, 'answer-a');
  const state = app._emptySessionState();
  const warm = {role:'assistant',content:'transient',artifacts:[],isResponding:true};
  app._handleEvent('turn_end', {reply_id:'reply-a',reply_content:body,answer_id:'answer-a',reply_artifacts:[],status:'completed'}, warm, state, 'session-a');
  assert.strictEqual(warm.content, body);
  assert.strictEqual(warm.answerId, 'answer-a');
  const view = {schema:'accepted_answer_source_view.v1',answer_id:'answer-a',body,claims:[],
    parts:[{kind:'claim',ref:'c_total',start:2,end:22},{kind:'text',claim_refs:['c_total'],start:22,end:42},
      {kind:'claim',ref:'foreign',start:0,end:1},{kind:'claim',ref:'c_total',start:-1,end:999}],
    source_versions:{c_total:[{dataset:'orders',version_id:'v1'},{dataset:'orders',version_id:'v1'}],
      second:[{dataset:'orders',version_id:'v2'}],invalid:[null,{dataset:7,version_id:'bad'}]},
    answer_references:{q_exact:{kind:'quantity',path:[0,'amount'],value:30,unit:null}}};
  let requested = 0;
  fetchImpl = async url => {
    requested++;
    assert.strictEqual(url, '/api/sessions/session-a/replies/reply-a/evidence');
    return jsonResponse(view);
  };
  await app.loadReplyEvidence(cold);
  assert.strictEqual(requested, 1);
  assert.strictEqual(cold.evidenceView.body, body);
  assert.strictEqual(app.evidenceQuantities(cold).length, 1);
  assert.strictEqual(app.evidenceQuantities(cold)[0][1].value, 30);
  assert.strictEqual(app.evidenceValue(0), '0');
  assert.strictEqual(app.evidenceValue(null), 'null');
  assert.strictEqual(app.evidenceContext(cold,'c_total'),'Published total: 30\n\n\nMethod: actual sum.\n');
  assert.deepStrictEqual(Array.from(app.evidenceSources(cold),row => [row.dataset,row.version_id]),[['orders','v1'],['orders','v2']]);
  fetchImpl = async () => jsonResponse({...view,answer_id:'foreign'});
  await app.loadReplyEvidence(cold);
  assert.strictEqual(cold.evidenceView, null);
  assert(cold.evidenceError.includes('不一致'));
  fetchImpl = async () => ({ok:false,json:async () => ({error:'original unavailable'})});
  await app.loadReplyEvidence(cold);
  assert.strictEqual(cold.evidenceView, null);
  assert.strictEqual(cold.evidenceError, 'original unavailable');
  let finish;
  fetchImpl = () => new Promise(resolve => { finish = resolve; });
  const pending = app.loadReplyEvidence(cold);
  app.currentSessionId = 'session-b';
  finish(jsonResponse(view));
  await pending;
  assert.strictEqual(cold.evidenceView, null);
  assert.strictEqual(cold.evidenceLoading, false);
}

async function terminalPublishesBeforeEOFAndOldEOFDoesNotUnlockNextRun() {
  for (const resumed of [false, true]) {
    const app = makeApp();
    const updates = [];
    app.loadSessions = async () => updates.push('sessions');
    app.loadAnalysisState = async () => updates.push('analysis');
    app.loadSessionArtifacts = async () => updates.push('artifacts');
    let releaseEOF, waiting;
    const waitingForEOF = new Promise(resolve => { waiting = resolve; });
    let index = 0;
    const response = streamResponse([]);
    response.body.getReader = () => ({
      async read() {
        if (index++ === 0) return {done:false,value:encoder.encode(completeSSE[0])};
        waiting();
        return new Promise(resolve => { releaseEOF = resolve; });
      },
      cancel() { throw new Error('must drain, never cancel to manufacture completion'); },
      releaseLock() {},
    });
    fetchImpl = async () => response;
    let sending;
    if (resumed) {
      app.currentSessionId = 'session-a';
      const state = app._getSessionState('session-a');
      const confirmation = {confirmation_id:'c',version:1};
      state.turns = [{role:'assistant',content:'',confirmation}];
      app.turns = state.turns;
      sending = app.resumeConfirmation('confirm_method', confirmation);
    } else {
      app.inputText = 'analyze';
      sending = app.sendMessage();
    }
    await waitingForEOF;
    assert.strictEqual(app.isLoading, false);
    assert.deepStrictEqual(updates.sort(), ['analysis','artifacts','sessions']);
    const state = app._getSessionState('session-a');
    state.runGeneration += 1;
    state.runStatus = 'running';
    state.isLoading = true;
    state._resuming = true;
    app.isLoading = true;
    releaseEOF({done:true});
    await sending;
    assert.strictEqual(app.isLoading, true);
    assert.strictEqual(state._resuming, true);
    assert.strictEqual(updates.length, 3, 'Old EOF must not refresh or unlock the newer run');
  }
}

async function silentSSEFallsBackToDurableRunState() {
  const app = makeApp();
  app._sseSilenceTimeoutMs = 5;
  app.inputText = 'analyze';
  let cancelled = false;
  let runStateChecks = 0;
  const response = streamResponse([]);
  response.body.getReader = () => ({
    read() { return new Promise(() => {}); },
    async cancel() { cancelled = true; },
    releaseLock() {},
  });
  fetchImpl = async url => {
    if (url === '/api/chat') return response;
    if (url === '/api/sessions/session-a/run-state') {
      runStateChecks += 1;
      return jsonResponse({turn_id:null,status:'completed',notice:''});
    }
    if (url === '/api/sessions/session-a') {
      return jsonResponse({messages:[{role:'user',content:'analyze'},{role:'assistant',content:'done'}],run_state:{status:'completed'}});
    }
    throw new Error('unexpected fetch ' + url);
  };
  app.loadAnalysisState = async () => {};

  await app.sendMessage();
  await new Promise(resolve => setTimeout(resolve, 20));

  assert.strictEqual(cancelled, true);
  assert.ok(runStateChecks >= 1);
  assert.strictEqual(app.isLoading, false);
  assert.strictEqual(app._getSessionState('session-a').isLoading, false);
}

async function keepalivePreventsFalseSilentStreamRecovery() {
  const app = makeApp();
  app._sseSilenceTimeoutMs = 15;
  app.inputText = 'analyze';
  let cancelled = false;
  let readIndex = 0;
  const chunks = [
    'event: turn_start\ndata: {"session_id":"session-a"}\n\n',
    ': keepalive\n\n',
    ': keepalive\n\n',
    'event: text_delta\ndata: {"text":"done"}\n\n' +
      'event: turn_end\ndata: {"session_id":"session-a","status":"completed"}\n\n',
  ];
  const response = streamResponse([]);
  response.body.getReader = () => ({
    async read() {
      if (readIndex >= chunks.length) return {done:true,value:undefined};
      await new Promise(resolve => setTimeout(resolve, 5));
      return {done:false,value:encoder.encode(chunks[readIndex++])};
    },
    async cancel() { cancelled = true; },
    releaseLock() {},
  });
  fetchImpl = async url => {
    assert.strictEqual(url, '/api/chat');
    return response;
  };
  app.loadAnalysisState = async () => {};

  await app.sendMessage();

  assert.strictEqual(cancelled, false);
  assert.strictEqual(app.connectionError, '');
  assert.strictEqual(app.turns[app.turns.length - 1].content, 'done');
}

async function exactReplyNavigationSurvivesSuccessfulSessionRefresh() {
  const app = context.__chatApp();
  app.currentSessionId = 'session-a';
  app.turns = app._reconstructTurns([
    {role:'assistant',reply_id:'original',answer_id:'aa-original',content:'same original words'},
    {role:'assistant',reply_id:'latest',answer_id:'aa-latest',content:'same original words'},
  ]);
  app.$nextTick = async () => {};
  const lookups = [], scrolled = [];
  documentStub.getElementById = id => {
    lookups.push(id);
    return {scrollIntoView: options => scrolled.push([id,options.block])};
  };
  const query = reply => {
    windowStub.location.href = `http://localhost/?session_id=session-a&reply_id=${reply}`;
    windowStub.location.search = new URL(windowStub.location.href).search;
  };
  query('missing');
  await app._scrollToRequestedReply('session-a');
  const rejection = app.replyNavigationError;
  assert.ok(rejection.includes('原答定位未找到'));
  fetchImpl = async url => {
    assert.strictEqual(url,'/api/sessions');
    return jsonResponse([{session_id:'session-a'}]);
  };
  await app.loadSessions(); // A healthy connection must not erase a bad-link rejection.
  assert.strictEqual(app.connectionError,'');
  assert.strictEqual(app.replyNavigationError,rejection);
  assert.deepStrictEqual(lookups,[]);
  assert.deepStrictEqual(scrolled,[]);

  query('original');
  await app._scrollToRequestedReply('session-a');
  assert.strictEqual(app.replyNavigationError,'');
  assert.deepStrictEqual(scrolled,[['reply-original','start']]);
  query('latest');
  await app._scrollToRequestedReply('session-b');
  assert.strictEqual(scrolled.length,1); // A foreign session cannot choose its latest reply.
  // Public historical links use the exact AA identity; no retired workbench
  // URL-builder is needed to exercise the actual navigation consumer.
  const originalUrl = '/?session_id=session-a&answer_id=aa-original';
  const target = new URL(originalUrl, 'http://localhost');
  assert.strictEqual(target.searchParams.get('session_id'),'session-a');
  assert.strictEqual(target.searchParams.get('answer_id'),'aa-original');
  assert.strictEqual(target.searchParams.get('reply_id'),null);
  windowStub.location.href = target.href;
  windowStub.location.search = target.search;
  await app._scrollToRequestedReply('session-a');
  assert.strictEqual(app.replyNavigationError,'');
  assert.deepStrictEqual(scrolled.at(-1),['reply-original','start']);
  target.searchParams.set('reply_id','latest');
  windowStub.location.href = target.href;
  windowStub.location.search = target.search;
  await app._scrollToRequestedReply('session-a');
  assert.ok(app.replyNavigationError.includes('原答定位未找到'));
  assert.strictEqual(scrolled.length,2,'Conflicting exact IDs cannot select equal prose or latest');
  target.searchParams.delete('reply_id');
  target.searchParams.set('answer_id','unavailable-original');
  windowStub.location.href = target.href;
  windowStub.location.search = target.search;
  await app._scrollToRequestedReply('session-a');
  assert.strictEqual(scrolled.length,2);
  assert.ok(app.replyNavigationError.includes('原答定位未找到'));
  app.replyNavigationError = rejection;
  let replaced;
  windowStub.history.replaceState = (_,__,url) => { replaced = url; };
  app._syncSessionUrl('session-b');
  assert.strictEqual(replaced.searchParams.get('reply_id'),null);
  assert.strictEqual(replaced.searchParams.get('answer_id'),null);
  assert.strictEqual(app.replyNavigationError,'');
}

function r07OriginalReplyAndFailureNoticeRemainSeparate() {
  const app = makeApp();
  const turns = app._reconstructTurns([
    {role:'user',content:'全表记录数'},
    {role:'assistant',content:'原接受答案：3行。',reply_id:'accepted_reply'},
    {role:'assistant',content:'执行失败：冲突回答。',reply_id:'failure_reply'},
  ]);
  assert.strictEqual(turns.length,3);
  assert.strictEqual(turns[1].replyId,'accepted_reply');
  assert.strictEqual(turns[1].content,'原接受答案：3行。');
  assert.strictEqual(turns[2].replyId,'failure_reply');
  assert.strictEqual(turns[2].content,'执行失败：冲突回答。');
}


function acceptedHostChartLinksRenderAtTheirExactBodyPosition() {
  const app = makeApp();
  app.currentSessionId = 'session-a';
  const own = { path: 'sessions/session-a/charts/原图_abc123.html', type: 'chart', description: '原图' };
  const foreign = { path: 'sessions/session-b/charts/原图_abc123.html', type: 'chart', description: 'foreign' };
  const body = `Before\n[原图](/api/files/${encodeURI(own.path)})\nAfter`;
  const turn = { content: body, artifacts: [own] };
  const rendered = app._replaceChartReferences(body, turn);
  assert(rendered.indexOf('Before') < rendered.indexOf('<iframe'));
  assert(rendered.indexOf('<iframe') < rendered.indexOf('After'));
  assert(rendered.includes('title="原图"') && rendered.includes('Open chart in a new tab'));
  assert.strictEqual(app.supplementalArtifacts(turn).length, 0);
  const repeated = body + `\n[[chart:原图_abc123.html]]\n[原图](/api/files/${encodeURI(own.path)})`;
  assert.strictEqual((app._replaceChartReferences(repeated, turn).match(/<iframe/g) || []).length, 1);
  assert(app._replaceChartReferences(repeated, turn).includes('查看已展示图表'));

  for (const href of [
    '/api/files/sessions/session-a/charts/原图_wronghash.html',
    '/api/files/' + encodeURI(foreign.path),
    'https://external.invalid/chart.html',
  ]) {
    const text = `[candidate](${href})`;
    assert(!app._replaceChartReferences(text, { content: text, artifacts: [own, foreign] }).includes('<iframe'));
  }
  app.sessionArtifacts = [own];
  assert(!app._replaceChartReferences(body, { content: body, artifacts: [] }).includes('<iframe'));
  // A document artifact is still a link, even when its path ends with html.
  assert(!app._replaceChartReferences(body, { content: body, artifacts: [{...own, type:'report'}] }).includes('<iframe'));

  const prefix = '数据趋势 📊\n\n';
  const chartText = '来源：原表\n\n原图';
  const anchorText = '查看已交付的结果与口径';
  const separator = '\n\n';
  const csvText = '每周数据';
  const official = [prefix + chartText, anchorText, csvText].join(separator);
  const chartStart = Array.from(prefix).length;
  const chartEnd = chartStart + Array.from(chartText).length;
  const anchorStart = chartEnd + separator.length;
  const anchorEnd = anchorStart + Array.from(anchorText).length;
  const csvStart = anchorEnd + separator.length;
  const data = {id:'csv',type:'download',path:'sessions/session-a/output/weekly.csv'};
  const accepted = {
    answerId:'official', content:official,
    acceptedChartArtifacts:[{...own,id:'chart'},data],
    replyPlacements:[
      {start:chartStart,end:chartEnd,artifact_id:'chart'},
      {start:anchorStart,end:anchorEnd,reply_id:'original reply'},
      {start:csvStart,end:Array.from(official).length,artifact_id:'csv'},
    ],
  };
  const positioned = app._placeAcceptedReferences(official, accepted);
  assert(positioned.includes(prefix) && positioned.includes('来源：原表'));
  assert(positioned.indexOf('<iframe') < positioned.indexOf(anchorText));
  assert(positioned.includes('/?session_id=session-a&amp;reply_id=original+reply'));
  assert(positioned.includes('/api/files/sessions/session-a/output/weekly.csv'));
  assert(positioned.indexOf(anchorText) < positioned.indexOf('下载文件'));
  assert(!app._placeAcceptedReferences(official, {...accepted,acceptedChartArtifacts:[]}).includes('<iframe'));
}


function acceptedEvidenceFragmentsUseTablesWithoutArtifactAuthority() {
  context.marked = require(require('path').join(require('path').dirname(appPath), '../vendor/marked/marked-15.0.4.min.js'));
  context.katex = require(require('path').join(require('path').dirname(appPath), '../vendor/katex/katex-0.16.11.min.js'));
  const app = makeApp();
  app.currentSessionId = 'session-a';
  const fragment = 'Before\n\n| field | value |\n| --- | --- |\n| escaped\\_key | 0 |\n\n$120/12=10$\n\nAfter';
  const html = app.renderMarkdown(fragment, null, false);
  assert(html.includes('<table>') && html.includes('escaped_key') && html.includes('>0</td>'));
  assert(html.includes('tabindex="0"') && html.includes('katex'));
  assert(html.indexOf('Before') < html.indexOf('<table>') && html.indexOf('</table>') < html.indexOf('After'));
  const hostile = '<iframe src="/api/files/sessions/session-a/charts/original.html"></iframe>\n\n' +
    '[owned](/api/files/sessions/session-a/charts/original.html)\n\n' +
    '![image](https://external.invalid/p.png)\n\n' +
    '[chart:original]\n\n{"data":[{"x":[1],"y":[2]}]}\n\n' +
    '```json\n{"data":[{"x":[1],"y":[2]}]}\n```\n\n```mermaid\nflowchart LR\n A-->B\n```';
  const safe = app.renderMarkdown(hostile, {artifacts:[{path:'sessions/session-a/charts/original.html',type:'chart'}]}, false);
  assert(!/<(?:iframe|img|a)\b/.test(safe));
  assert(!safe.includes('plotly-chart') && !safe.includes('mermaid-container'));
  assert(safe.includes('&lt;iframe') && safe.includes('[owned]') && safe.includes('[chart:original]'));
  assert(safe.includes('<pre><code') && Object.keys(app._chartData).length === 0);
  for (const summary of ['观测与日均详情','原方法与范围审计详情','源整体审计']) {
    const opener = '<details><summary>' + summary + '</summary>';
    const folded = app.renderMarkdown(opener + '\n\n' + fragment + '\n\n</details>', null, false);
    assert.strictEqual((folded.match(/<details>/g) || []).length, 1);
    assert.strictEqual((folded.match(/<summary>/g) || []).length, 1);
    assert.strictEqual((folded.match(/<\/details>/g) || []).length, 1);
    assert(folded.indexOf('<details>') < folded.indexOf('<table>') && folded.indexOf('</table>') < folded.indexOf('</details>'));
    assert(!folded.includes('&lt;details&gt;') && folded.includes(summary));
    for (const bad of [opener.replace('<details>', '<details open ontoggle="bad()">'),
      opener + '<img src=x onerror="bad()">', '<details><summary>untrusted label</summary>',
      '<script>bad()</script>', '<iframe src=x></iframe>']) {
      const inert = app.renderMarkdown(bad + '\n\n' + fragment + '\n\n</details>', null, false);
      assert(!/<(?:details|summary|script|iframe|img)\b/.test(inert));
      assert(inert.includes('<table>') && inert.includes('&lt;'));
    }
    const literal = app.renderMarkdown('```html\n' + opener + '\n```', null, false);
    assert(!literal.includes('<details>') && literal.includes('&lt;details&gt;'));
  }
  const template = fs.readFileSync(require('path').join(require('path').dirname(appPath), '../../templates/index.html'), 'utf8');
  const css = fs.readFileSync(require('path').join(require('path').dirname(appPath), '../css/app.css'), 'utf8');
  const detailRule = css.match(/\.answer-evidence-summary\s*\{([^}]+)\}/)[1];
  assert(/white-space:\s*normal/.test(detailRule), 'HTML details must not preserve Markdown-generated whitespace');
}

async function savedAcceptedChartsRemainPerReplyWithoutErasingOtherArtifacts() {
  const app = makeApp();
  app.loadAnalysisState = async () => {};
  app.currentSessionId = 'session-a';
  const charts = Array.from({length:6}, (_, i) => ({id:'chart-'+i,type:'chart',
    path:`sessions/session-a/charts/source_${i}_abc123.html`,description:'Source '+i,sha256:'sha256:'+String(i).repeat(64)}));
  const report = {path:'sessions/session-a/reports/original.csv',type:'download',description:'Original export'};
  const plugin = {path:'sessions/session-a/output/plugin.txt',type:'file',description:'Plugin output'};
  const exploratory = {path:'sessions/session-a/charts/exploratory_abc123.html',type:'chart',description:'Supplemental exploration'};
  const foreign = {...charts[0],path:'sessions/session-b/charts/source_0_abc123.html'};
  const body = charts.map(a => `[${a.description}](/api/files/${a.path})`).join('\n\n');
  app.sessionArtifacts = [foreign, exploratory, report, plugin];
  const turns = app._reconstructTurns([
    {role:'user',content:'Original chart request'},
    {role:'assistant',content:'',reply_id:'first',tool_calls:[{id:'original-chart-call'}]},
    {role:'tool',content:'Chart saved: '+exploratory.path, tool_call_id:'original-chart-call',
      progress_label:'生成图表',progress_status:'done'},
    {role:'assistant',content:body,reply_id:'first',accepted_artifacts:charts},
    {role:'user',content:'Reuse the original accepted charts'},
    {role:'assistant',content:'Retained context\n\n'+body,reply_id:'second',accepted_artifacts:charts},
  ]);
  const replies = turns.filter(turn => turn.role==='assistant');
  assert.strictEqual(replies.length,2);
  for (const reply of replies) {
    assert.strictEqual(reply.acceptedChartArtifacts.length,6);
    assert.strictEqual((app._renderAcceptedChartLinks(reply.content,reply).html.match(/<iframe/g)||[]).length,6);
    assert(charts.every(a => reply.artifacts.some(b => b.path===a.path)));
  }
  assert(!replies[0].artifacts.some(a => a.path===exploratory.path));
  assert.strictEqual(replies[0].toolCalls[0].label,'生成图表');
  assert.strictEqual(replies[0].toolCalls[0].status,'done');
  assert(!replies[1].toolCalls.length);
  assert(!replies[1].artifacts.some(a => a.path===foreign.path));

  const state = app._emptySessionState();
  const live = {role:'assistant',content:'pending',replyId:'pending',artifacts:[report,plugin,exploratory],toolCalls:[]};
  state.turns=[live];app._sessionStates['session-a']=state;
  const payload = 'event: turn_end\ndata: '+JSON.stringify({session_id:'session-a',status:'completed',
    reply_id:'second',reply_content:body,reply_artifacts:charts})+'\n\n';
  await app._processSSE(streamResponse([payload]),live,state,'session-a');
  assert.strictEqual(live.replyId,'second');
  assert.strictEqual(live.content,body);
  assert.strictEqual(live.acceptedChartArtifacts.length,6);
  assert.strictEqual((app._renderAcceptedChartLinks(body,live).html.match(/<iframe/g)||[]).length,6);
  for (const prior of [report,plugin,exploratory]) {
    assert(live.artifacts.some(a => a.path===prior.path));
    assert(app.supplementalArtifacts(live).some(a => a.path===prior.path));
  }
  // Explicit empty selected authority closes host links; prior tools and the
  // session catalogue remain separate legitimate supplemental capabilities.
  app._handleEvent('turn_end',{reply_id:'third',reply_content:body,reply_artifacts:[],status:'completed'},live,state,'session-a');
  assert(Array.isArray(live.acceptedChartArtifacts) && live.acceptedChartArtifacts.length===0);
  assert(!app._renderAcceptedChartLinks(body,live).html.includes('<iframe'));
  assert([report,plugin,exploratory].every(prior => live.artifacts.some(a => a.path===prior.path)));
  app._handleEvent('turn_end',{reply_id:'foreign',reply_content:`[foreign](/api/files/${foreign.path})`,reply_artifacts:[foreign],status:'completed'},live,state,'session-a');
  assert(!app._renderAcceptedChartLinks(live.content,live).html.includes('<iframe'));
  const invalid = app._reconstructTurns([{role:'assistant',content:body,reply_id:'invalid',accepted_artifacts:[]}])[0];
  assert(!app._renderAcceptedChartLinks(body,invalid).html.includes('<iframe'));
  // Historical payloads omit this projection and retain the original capability.
  const legacy = {content:body,artifacts:charts};
  assert.strictEqual((app._renderAcceptedChartLinks(body,legacy).html.match(/<iframe/g)||[]).length,6);
}


function observerFixture() {
  const app = makeApp();
  app.loadAnalysisState = async () => {};
  app.currentSessionId = 'session-a';
  const state = app._getSessionState('session-a');
  const question = {role:'user',content:'分别比较六个来源，保留各来源原值、记录数和图表。'};
  const answer = {role:'assistant',reply_id:'reply-first',content:'source_1：10 → 11；source_2：20 → 22；source_3：30 → 33；source_4：40 → 44；source_5：50 → 55；source_6：60 → 66。每期1条，原单位未知。'};
  const followup = {role:'user',content:'好的，继续。'};
  return {app,state,question,answer,followup};
}

async function runningObserverReadsProductsWithoutReloadingHistory() {
  const {app,state,question} = observerFixture();
  const run = {turn_id:'current',status:'running',updated_at:'same',product_revision:1};
  state.turns = app._reconstructTurns([question]);
  app._applyRunState('session-a',state,run);
  state._historyRunKey = app._runStateKey(run);
  const calls = [];
  const content = '记录数 12；amount 合计 120（单位未知）';
  app.loadAnalysisState = async sid => {
    calls.push(sid);
    app.analysisState = {inflight_revision:{turn_id:'current',version:run.product_revision},
      inflight_reply:{turn_id:'current',content}};
  };
  fetchImpl = async url => {
    assert.strictEqual(url,'/api/sessions/session-a/run-state');
    return jsonResponse(run);
  };
  await app._observeRunState('session-a',state);
  assert.strictEqual(app.inflightReply(state.turns.at(-1)),content);
  await app._observeRunState('session-a',state);
  assert.deepStrictEqual(calls,['session-a']);
  run.product_revision += 1;
  await app._observeRunState('session-a',state);
  assert.deepStrictEqual(calls,['session-a','session-a']);
}

async function observerSkipsTerminalButRetainsBothPublishedReplies() {
  const {app,state,question,answer,followup} = observerFixture();
  const oldRun = {turn_id:'first',status:'running',updated_at:'1'};
  state.turns = app._reconstructTurns([question]);
  app._applyRunState('session-a',state,oldRun);
  state._historyRunKey = app._runStateKey(oldRun);
  let run = {turn_id:'second',status:'running',updated_at:'2'};
  let messages = [question,answer,followup];
  let revision = 2, historyReads = 0;
  fetchImpl = async url => {
    if (url.endsWith('/run-state')) return jsonResponse(run);
    assert.strictEqual(url,'/api/sessions/session-a');
    historyReads += 1;
    return jsonResponse({session_id:'session-a',messages,history_revision:revision,run_state:run});
  };
  await app._observeRunState('session-a',state);
  assert.strictEqual(app.turns.find(t => t.replyId === 'reply-first').content,answer.content);
  assert.strictEqual(app.turns.filter(t => t.replyId === 'reply-first').length,1);
  assert.strictEqual(app.turns.at(-2).content,followup.content);
  assert.strictEqual(app.turns.at(-1).content,'');
  assert.strictEqual(app.turns.at(-1).isResponding,true);
  assert.strictEqual(state.runId,'second');
  assert.strictEqual(app.isLoading,true);
  await app._observeRunState('session-a',state);
  assert.strictEqual(historyReads,1,'unchanged active status must not reload large history');
  const second = {role:'assistant',reply_id:'reply-second',content:'原六来源已交付；没有新增计算，六个原来源保持。'};
  messages = [...messages,second]; revision = 3;
  run = {turn_id:'second',status:'completed',updated_at:'3'};
  await app._observeRunState('session-a',state);
  assert.deepStrictEqual(Array.from(app.turns.filter(t => t.replyId),t => [t.replyId,t.content]),
    [[answer.reply_id,answer.content],[second.reply_id,second.content]]);
  assert.strictEqual(app.turns.some(t => t.isResponding),false);
  assert.strictEqual(app.isLoading,false);
  await app._observeRunState('session-a',state);
  assert.strictEqual(historyReads,2);
}

async function idleObserverDiscoversExternalRunWithoutReloadingHistoryEveryPoll() {
  const {app,state,question,answer,followup} = observerFixture();
  let run = {turn_id:'first',status:'completed',updated_at:'1'};
  let messages = [question,answer], revision = 1, historyReads = 0, polls = 0;
  fetchImpl = async url => {
    if (url.endsWith('/run-state')) { polls += 1; return jsonResponse(run); }
    historyReads += 1;
    return jsonResponse({messages,history_revision:revision,run_state:run});
  };
  await app._loadObservedSession('session-a',state,run);
  app._watchRunState('session-a',state,false);
  try {
    await state._runWatcher.wake();
    assert.strictEqual(historyReads,1);
    assert.strictEqual(app.turns.at(-1).replyId,'reply-first');
    run = {turn_id:'second',status:'running',updated_at:'2'};
    messages = [...messages,followup]; revision = 2;
    await state._runWatcher.wake();
    assert.strictEqual(historyReads,2);
    assert.strictEqual(app.turns.find(t => t.replyId === 'reply-first').content,answer.content);
    assert.strictEqual(app.turns.at(-2).content,'好的，继续。');
    assert.strictEqual(app.turns.at(-1).isResponding,true);
    await state._runWatcher.wake();
    assert.strictEqual(polls,3);
    assert.strictEqual(historyReads,2);
  } finally { app._stopRunObserver('session-a'); }
}

async function runStateToHistoryRaceFollowsTheNewRunAndRechecksItsHistory() {
  const {app,state,question,answer,followup} = observerFixture();
  let run = {turn_id:'first',status:'completed',updated_at:'1'};
  const next = {turn_id:'second',status:'running',updated_at:'2'};
  let historyReads = 0;
  fetchImpl = async url => {
    if (url.endsWith('/run-state')) return jsonResponse(run);
    historyReads += 1;
    // GET session can read history just before a new run begins, then see
    // that run in its run_state field. The subsequent read must not be lost.
    run = next;
    return jsonResponse({history_revision:historyReads,messages:historyReads === 1
      ? [question,answer] : [question,answer,followup],run_state:next});
  };
  await app._observeRunState('session-a',state);
  assert.strictEqual(state.runId,'second');
  assert.strictEqual(app.turns.find(t => t.replyId === 'reply-first').content,answer.content);
  assert.strictEqual(app.turns.at(-1).isResponding,true);
  await app._observeRunState('session-a',state);
  assert.strictEqual(historyReads,2);
  assert.strictEqual(app.turns.at(-2).content,followup.content);
  await app._observeRunState('session-a',state);
  assert.strictEqual(historyReads,2);
}

async function inFlightSnapshotCannotOverwriteLocalSendOrSwitchedView() {
  for (const change of ['send','cancel','switch','switch_back','older_revision']) {
    const {app,state,question,answer} = observerFixture();
    state.turns = app._reconstructTurns([question,answer]);
    app.turns = state.turns;
    state._historyRevision = 10;
    let release;
    fetchImpl = async () => new Promise(resolve => { release = resolve; });
    const pending = app._loadObservedSession('session-a',state);
    if (change === 'send') {
      state.runGeneration += 1;
      state._localStreamActive = true;
      state.isLoading = true; app.isLoading = true;
      state.turns.push({role:'user',content:'本地新问题'},{role:'assistant',content:'本地正在接收',isResponding:true});
      app.turns = state.turns;
      assert.strictEqual(app._applyRunState('session-a',state,{turn_id:'old',status:'completed'}),false);
    } else if (change === 'cancel') {
      state._interruptPending = true;
      state._snapshotGeneration += 1;
      state.runStatus = 'cancelling';
      state.isLoading = true; app.isLoading = true;
    } else if (change.startsWith('switch')) {
      app._sessionViewGeneration += 1;
      app.currentSessionId = 'session-b';
      app.turns = [{role:'user',content:'另一个会话'}];
      if (change === 'switch_back') {
        app._sessionViewGeneration += 1;
        app.currentSessionId = 'session-a';
        app.turns = [{role:'assistant',replyId:'new-view',content:'回到会话后的新快照'}];
      }
    }
    const projected = app.turns;
    release(jsonResponse({messages:[question,{...answer,content:'过期快照'}],
      history_revision:change === 'older_revision' ? 9 : 11,run_state:{turn_id:'old',status:'completed'}}));
    assert.strictEqual(await pending,false);
    assert.strictEqual(app.turns,projected);
    assert.strictEqual(app.turns.some(t => t.content === '过期快照'),false);
    if (change === 'send') {
      assert.strictEqual(app.turns.at(-1).content,'本地正在接收');
      assert.strictEqual(app.turns.find(t => t.replyId === 'reply-first').content,answer.content);
      assert.strictEqual(app.isLoading,true);
    } else if (change === 'cancel') {
      assert.strictEqual(state.runStatus,'cancelling');
      assert.strictEqual(app.isLoading,true);
    }
  }
}

async function observerPreservesConfirmationAndNonSuccessStates() {
  for (const status of ['cancelling','cancelled','failed','unknown','suspended']) {
    const {app,state,question,answer,followup} = observerFixture();
    const run = {turn_id:'second',status,updated_at:'2'};
    const confirmation = status === 'suspended' ? {confirmation_id:'current-confirmation',version:2,
      question:'当前版本扣除哪些成本？',options:[{label:'两种成本',value:'both'}]} : null;
    fetchImpl = async () => jsonResponse({messages:[question,answer,followup],history_revision:2,
      run_state:run,active_confirmation:confirmation});
    await app._loadObservedSession('session-a',state,run);
    assert.strictEqual(app.turns.find(t => t.replyId === 'reply-first').content,answer.content);
    assert.strictEqual(app.isLoading,status === 'cancelling');
    assert.strictEqual(state.runStatus,status);
    if (confirmation) {
      assert.strictEqual(app.turns.at(-1).confirmation.confirmation_id,'current-confirmation');
      assert.strictEqual(app.turns.at(-1).confirmation.question,'当前版本扣除哪些成本？');
    } else if (status !== 'cancelling') {
      assert.ok(app.turns.at(-1).content.includes(status === 'failed' ? '执行失败' : status === 'cancelled' ? '已停止' : '终态尚未确认'));
      assert.strictEqual(app.turns.at(-1).replyId,undefined);
    }
  }
  const {app,state,question,answer} = observerFixture();
  fetchImpl = async () => jsonResponse({messages:[question,answer],history_revision:1,read_only:true,
    run_state:{status:'idle'},active_confirmation:{confirmation_id:'historical',question:'旧确认'}});
  await app._loadObservedSession('session-a',state);
  assert.strictEqual(app.sessionReadOnly,true);
  assert.strictEqual(app.turns.some(t => t.confirmation),false);
  assert.strictEqual(app.turns.at(-1).replyId,'reply-first');
}

async function originalCardRemainsOnItsOwnRequestAfterIndependentAnswer() {
  const {app,state} = observerFixture();
  const messages = [
    {role:'user',request_id:'original',content:'继续哪一项？'},
    {role:'user',request_id:'independent',content:'换个话题'},
    {role:'assistant',reply_id:'independent-answer',content:'独立知识答复'},
  ];
  const card = {request_id:'original',confirmation_id:'original-card',version:4,
    options:[{value:'a',label:'原业务 A'}],allow_free_text:false};
  fetchImpl = async () => jsonResponse({messages,history_revision:2,
    run_state:{status:'completed'},active_confirmation:null,historical_confirmations:[card]});
  await app._loadObservedSession('session-a',state);
  assert.strictEqual(app.turns[0].requestId,'original');
  assert.strictEqual(app.turns[1].confirmation.confirmation_id,card.confirmation_id);
  assert.strictEqual(app.turns[2].requestId,'independent');
  const independent = app.turns.at(-1);
  let submitted = 0;
  fetchImpl = async (url, options) => {
    assert.strictEqual(url,'/api/chat/resume');
    const request = JSON.parse(options.body);
    assert.strictEqual(request.confirmation_id,card.confirmation_id);
    assert.strictEqual(request.expected_version,card.version);
    assert.strictEqual(request.user_response,'a');
    submitted++;
    return streamResponse(completeSSE);
  };
  await app.resumeConfirmation('a', {...card,version:3});
  assert.strictEqual(submitted,0);
  await app.resumeConfirmation('a', app.turns[1].confirmation);
  assert.strictEqual(submitted,1);
  assert.strictEqual(app.turns[1].requestId,'independent');
  assert.strictEqual(app.turns[2],independent);
  assert.strictEqual(independent.content,'独立知识答复');
  assert.strictEqual(independent.confirmation,null);
  assert.strictEqual(app.turns.some(turn => turn.confirmation),false);
}

async function localSSEKeepsItsOwnTurnAndIgnoresEventsAfterTerminal() {
  const app = makeApp();
  app.inputText = '本地请求';
  const updates = [];
  app.loadAnalysisState = async sid => updates.push(sid);
  fetchImpl = async url => {
    assert.strictEqual(url,'/api/chat');
    return streamResponse([
      'event: turn_start\ndata: {"session_id":"session-a","turn_id":"local"}\n\n' +
      'event: turn_end\ndata: {"turn_id":"foreign","status":"completed","reply_id":"wrong","reply_content":"错误会话正文"}\n\n' +
      'event: turn_end\ndata: {"turn_id":"local","status":"completed","reply_id":"local-reply","reply_content":"本地实际已保存正文"}\n\n' +
      'event: turn_end\ndata: {"turn_id":"local","status":"failed","reply_id":"late","reply_content":"迟到终态不能改写"}\n\n'
    ]);
  };
  await app.sendMessage();
  assert.strictEqual(app.turns.at(-1).replyId,'local-reply');
  assert.strictEqual(app.turns.at(-1).content,'本地实际已保存正文');
  assert.strictEqual(app._getSessionState('session-a').runStatus,'completed');
  assert.strictEqual(app.isLoading,false);
  assert.deepStrictEqual(updates,['session-a']);
}

async function exactSessionInitialization(available) {
  const app = makeApp();
  const target = 'not-in-recent-list', scrolled=[], watched=[], reads=[];
  windowStub.location.href = `http://localhost/?session_id=${target}&reply_id=original`;
  windowStub.location.search = `?session_id=${target}&reply_id=original`;
  app.$nextTick=async()=>{};
  app.loadSessions=async()=>{app.sessions=[];};
  for (const name of ['loadProjects','loadModelInfo','loadAnalysisState']) app[name]=async()=>{};
  app._setupRenderObserver=()=>{};app._updateTaskPollInterval=()=>{};
  app._watchRunState=sid=>{watched.push(sid);};
  documentStub.getElementById=id=>({scrollIntoView:()=>scrolled.push(id)});
  fetchImpl=async (url,options) => {
    assert.strictEqual(options?.method || 'GET','GET');
    assert.strictEqual(url,`/api/sessions/${target}`);
    reads.push(url);
    if (!available) return {ok:false,status:404};
    return jsonResponse({session_id:target,history_revision:1,messages:[{role:'user',content:'original question'},
      {role:'assistant',reply_id:'original',content:'original answer'}],run_state:{status:'idle'}});
  };
  await app.init();
  assert.deepStrictEqual(reads,[`/api/sessions/${target}`]);
  if (available) {
    assert.strictEqual(app.replyNavigationError,'');
    assert.deepStrictEqual(scrolled,['reply-original']);
    assert.strictEqual(app.currentSessionId,target);
  } else {
    assert.ok(app.replyNavigationError.includes('原答会话不存在或当前不可访问'));
    assert.deepStrictEqual(scrolled,[]);
    assert.deepStrictEqual(watched,[]);
    app.connectionError=''; // Healthy list/network refresh cannot erase navigation failure.
    assert.ok(app.replyNavigationError);
  }
}

async function compactNotificationsStayWithTheirOriginalSession() {
  for (const ok of [true,false]) {
    for (const switchSession of [false,true]) {
      const app = makeApp();
      app.currentSessionId = 'session-a';
      const state = app._getSessionState('session-a');
      state.turns = [{role:'assistant',content:'原正式答复',replyId:'original'}];
      app.turns = [...state.turns];
      app.compactDialog = {show:true,focus:'',loading:false};
      let release, calls = 0;
      fetchImpl = async (url, options) => {
        calls += 1;
        assert.strictEqual(url,'/api/compact');
        assert.deepStrictEqual(JSON.parse(options.body),{session_id:'session-a'});
        return await new Promise(resolve => { release = resolve; });
      };
      const pending = app.doCompact();
      const other = [{role:'assistant',content:'另一个会话',replyId:'other'}];
      if (switchSession) {
        app.currentSessionId = 'session-b';
        app.turns = other;
      }
      release({ok,async json() { return ok ? {message:'上下文已压缩'} : {error:'canonical_history_conflict'}; }});
      await pending;
      const expected = ok ? '上下文已压缩' : '压缩失败：canonical_history_conflict';
      assert.strictEqual(state.turns.at(-1).content,expected);
      assert.strictEqual(state.turns[0].replyId,'original');
      assert.strictEqual(app.turns.at(-1).content,switchSession ? '另一个会话' : expected);
      assert.strictEqual(calls,1);
      assert.strictEqual(app.isCompact,false);
      assert.strictEqual(app.compactDialog.show,false);
    }
  }
}

const scenarios = {
  config_save_refusal: async () => {
    const app = makeApp();
    const alerts = [];
    context.alert = message => alerts.push(message);
    app.modelName = 'previous';
    Object.assign(app.configModal, {show: true, model_id: 'requested', main_reasoning_effort: 'invalid'});
    fetchImpl = async (url, opts) => {
      assert.strictEqual(url, '/api/config');
      assert.strictEqual(JSON.parse(opts.body).main_reasoning_effort, 'invalid');
      return {ok: false, status: 400, json: async () => ({error: '推理强度无效'})};
    };
    await app.saveConfig();
    assert.deepStrictEqual(alerts, ['保存失败：推理强度无效']);
    assert.strictEqual(app.modelName, 'previous');
    assert.strictEqual(app.configModal.show, true);
    assert.strictEqual(app.configModal.saving, false);
    app.configModal.main_reasoning_effort = 'high';
    fetchImpl = async (url, opts) => {
      assert.strictEqual(JSON.parse(opts.body).main_reasoning_effort, 'high');
      return {ok: true};
    };
    await app.saveConfig();
    assert.strictEqual(app.modelName, 'requested');
    assert.strictEqual(app.configModal.show, false);
    assert.strictEqual(alerts.length, 1);
  },
  compact_notifications: compactNotificationsStayWithTheirOriginalSession,
  missing_session_link:()=>exactSessionInitialization(false),
  unlisted_valid_session_link:()=>exactSessionInitialization(true),
  exact_reply_navigation: exactReplyNavigationSurvivesSuccessfulSessionRefresh,
  observer_local_sse_owner: localSSEKeepsItsOwnTurnAndIgnoresEventsAfterTerminal,
  observer_skipped_terminal: observerSkipsTerminalButRetainsBothPublishedReplies,
  observer_idle_external: idleObserverDiscoversExternalRunWithoutReloadingHistoryEveryPoll,
  observer_snapshot_race: runStateToHistoryRaceFollowsTheNewRunAndRechecksItsHistory,
  observer_local_view_guard: inFlightSnapshotCannotOverwriteLocalSendOrSwitchedView,
  observer_confirmation_terminal: observerPreservesConfirmationAndNonSuccessStates,
  resolved_confirmation_history: () => {
    const app = makeApp();
    const option = {label:'两种成本',value:'{"costs":["coupon","channel"]}',description:'扣代金券及渠道成本'};
    const confirmation = {question:'确认成本？',options:[option]};
    const friendly = app._confirmationAnswerText(confirmation, option.value);
    assert.strictEqual(friendly, '确认成本？\n两种成本：扣代金券及渠道成本');
    const turns = app._reconstructTurns([
      {role:'user',content:'计算净收益'},
      {role:'assistant',content:'',reply_id:'tools',tool_calls:[{id:'c'}]},
      {role:'tool',content:'internal confirmation payload'},
      {role:'user',content:friendly,is_confirmation_response:true},
      {role:'assistant',content:'账面净收益86',reply_id:'answer'},
    ]);
    assert.strictEqual(turns.length, 3);
    assert.strictEqual(turns[1].content, friendly);
    assert.strictEqual(turns[2].content, '账面净收益86');
    const state = {turns:app._reconstructTurns([{role:'user',content:'新版本'}])};
    app._restoreActiveConfirmation(state, {confirmation_id:'new', question:'新版确认？',options:[option]});
    assert.strictEqual(state.turns.length, 2);
    assert.strictEqual(state.turns[1].confirmation.question, '新版确认？');
    assert(app._confirmationAnswerText(confirmation,'自由输入').endsWith('自由输入'));
  },
  observer_live_products: runningObserverReadsProductsWithoutReloadingHistory,
  accepted_evidence_fragment: acceptedEvidenceFragmentsUseTablesWithoutArtifactAuthority,
  r07_identity: r07OriginalReplyAndFailureNoticeRemainSeparate,
  accepted_host_chart_links: acceptedHostChartLinksRenderAtTheirExactBodyPosition,
  saved_accepted_chart_projection: savedAcceptedChartsRemainPerReplyWithoutErasingOtherArtifacts,
  terminal_before_eof: terminalPublishesBeforeEOFAndOldEOFDoesNotUnlockNextRun,
  silent_sse_recovery: silentSSEFallsBackToDurableRunState,
  sse_keepalive: keepalivePreventsFalseSilentStreamRecovery,
  accepted_reply_evidence: evidenceDetailsKeepTheExactAcceptedBodyAndRejectForeignOrLateViews,
  execution_notice: executionNoticesSurviveReplayWithoutDuplication,
  normal_chat: normalChatUsesOneCompletionRefresh,
  queued_attachment_owner: queuedAttachmentKeepsItsOwnerAfterPendingMigration,
  observed_queue_owner: () => observedQueueDrainsAfterSwitchAndRedirectWaitsForTerminal(false),
  explicit_redirect_owner: () => observedQueueDrainsAfterSwitchAndRedirectWaitsForTerminal(true),
  upload_file_refs: uploadedFileReferencesAreAddedExactlyOnce,
  confirmation_resume: confirmationResumeUsesCompletionRefresh,
  chunked_sse: chunkedSSEPreservesEventStateAndFlushesEOF,
  session_switch: switchingSessionDoesNotProjectBackgroundCompletion,
  historical_confirmation: originalCardRemainsOnItsOwnRequestAfterIndependentAnswer,
  stale_analysis: staleAnalysisResponseCannotOverwriteNewerProjection,
  reconstruct_confirmation: persistedConfirmationProtocolIsReconstructedAsFriendlyAnswer,
  rewind_confirmation_round: boundConfirmationResponseKeepsItsOriginalRewindRound,
};

(async () => {
  assert.ok(scenarios[scenario], `unknown scenario: ${scenario}`);
  await scenarios[scenario]();
  process.stdout.write(`PASS ${scenario}\n`);
})().catch(error => {
  console.error(error && error.stack ? error.stack : error);
  process.exitCode = 1;
});
"""


@pytest.mark.parametrize(
    "scenario",
    [
        "config_save_refusal",
        "compact_notifications",
        "missing_session_link",
        "unlisted_valid_session_link",
        "exact_reply_navigation",
        "observer_local_sse_owner",
        "observer_skipped_terminal",
        "observer_idle_external",
        "observer_snapshot_race",
        "observer_live_products",
        "observer_local_view_guard",
        "observer_confirmation_terminal",
        "resolved_confirmation_history",
        "normal_chat",
        "queued_attachment_owner",
        "observed_queue_owner",
        "explicit_redirect_owner",
        "upload_file_refs",
        "terminal_before_eof",
        "silent_sse_recovery",
        "sse_keepalive",
        "confirmation_resume",
        "historical_confirmation",
        "chunked_sse",
        "session_switch",
        "stale_analysis",
        "reconstruct_confirmation",
        "rewind_confirmation_round",
        "execution_notice",
        "accepted_reply_evidence",
        "r07_identity",
        "accepted_host_chart_links",
        "saved_accepted_chart_projection",
        "accepted_evidence_fragment",
    ],
)
def test_web_sse_completion_lifecycle(tmp_path: Path, scenario: str) -> None:
    node = shutil.which("node")
    assert node, "Node.js is required for the browser lifecycle contract"
    runner = tmp_path / "web_sse_lifecycle_contract.cjs"
    runner.write_text(NODE_CONTRACT, encoding="utf-8")

    completed = subprocess.run(
        [node, str(runner), str(APP_JS), scenario],
        cwd=ROOT,
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=False,
        timeout=30,
    )

    assert completed.returncode == 0, (
        f"Node lifecycle contract failed for {scenario}\n"
        f"stdout:\n{completed.stdout}\n"
        f"stderr:\n{completed.stderr}"
    )
    assert f"PASS {scenario}" in completed.stdout


def test_page_shell_keeps_chat_scroll_and_connection_errors() -> None:
    base_html = (ROOT / "src" / "data_agent" / "web" / "templates" / "base.html").read_text(encoding="utf-8")
    index_html = (ROOT / "src" / "data_agent" / "web" / "templates" / "index.html").read_text(encoding="utf-8")

    assert '<html lang="zh-CN" class="h-full overflow-hidden">' in base_html
    assert '<body class="h-full overflow-hidden' in base_html
    assert '<div class="flex h-full min-h-0 overflow-hidden"' in index_html
    assert '<aside class="w-72 min-h-0 overflow-hidden sidebar-panel' in index_html
    assert "'w-0 overflow-hidden border-r-0'" not in index_html
    assert 'id="messages-container"' in index_html
    assert index_html.count('flex-1 min-h-0 overflow-y-auto overscroll-contain') >= 2
    assert 'analysisWorkbenchTitle' not in index_html
    assert 'x-show="connectionError || replyNavigationError"' in index_html
    assert "replyNavigationError || connectionError" in index_html
    assert "<p>图表加载失败。</p>" in index_html


import http.client
import threading
def test_finite_sse_has_server_owned_framing_and_closes_on_real_http():
    from flask import Flask
    from werkzeug.serving import make_server
    from data_agent.web.blueprints.chat import _sse_response
    from data_agent.web.event_bus import EventQueue, SSEEvent
    app = Flask(__name__)

    @app.get("/finite-stream")
    def stream():
        queue = EventQueue()
        queue.put(SSEEvent("turn_end", {"status":"completed"}))
        queue.close()
        response = _sse_response(queue)
        assert "Connection" not in response.headers
        return response

    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval":0.01})
    thread.start()
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
    try:
        connection.request("GET", "/finite-stream")
        response = connection.getresponse()
        assert response.status == 200
        assert response.read().decode() == 'event: turn_end\ndata: {"status": "completed"}\n\n'
    finally:
        connection.close()
        server.shutdown()
        server.server_close()
        thread.join(2)
    assert not thread.is_alive()
