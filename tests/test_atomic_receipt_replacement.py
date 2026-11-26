import ctypes
import json
import os
from pathlib import Path
import threading

import pytest

from data_agent.utils.atomic_files import replace_file


def test_replacement_denial_is_bounded_and_does_not_publish_partial_state(tmp_path, monkeypatch):
    destination, source = tmp_path/'receipt.json', tmp_path/'receipt.tmp'
    destination.write_text('old')
    source.write_text('new')
    attempts = []

    def denied(self, target):
        attempts.append(1)
        exc = PermissionError('locked')
        exc.winerror = 5
        raise exc

    monkeypatch.setattr(Path, 'replace', denied)
    monkeypatch.setattr('data_agent.utils.atomic_files.time.sleep', lambda _: None)
    with pytest.raises(PermissionError):
        replace_file(source, destination, attempts=3)
    assert len(attempts) == 3
    assert destination.read_text() == 'old' and source.read_text() == 'new'


@pytest.mark.skipif(os.name != 'nt', reason='Windows sharing semantics')
def test_real_windows_read_lock_preserves_then_commits_scripted_receipt(tmp_path):
    from ctypes import wintypes
    path = tmp_path/'receipt.json'
    source = tmp_path/'receipt.tmp'
    path.write_text(json.dumps({'calls': [{'status': 'started'}]}), encoding='utf-8')
    source.write_text(json.dumps({'calls': [{'status': 'completed'}]}), encoding='utf-8')
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateFileW(str(path), 0x80000000, 1, None, 3, 0, None)
    assert handle != ctypes.c_void_p(-1).value
    timer = threading.Timer(0.08, lambda: kernel.CloseHandle(handle))
    try:
        assert json.loads(path.read_text())['calls'][0]['status'] == 'started'
        timer.start()
        replace_file(source, path)
    finally:
        timer.join(timeout=1)
        if timer.ident is None:
            kernel.CloseHandle(handle)
    assert json.loads(path.read_text())['calls'][0]['status'] == 'completed'
    assert not source.exists()


def test_non_windows_permission_failure_is_not_retried(tmp_path, monkeypatch):
    def denied(self, target):
        raise PermissionError('not a sharing violation')
    monkeypatch.setattr(Path, 'replace', denied)
    monkeypatch.setattr('data_agent.utils.atomic_files.time.sleep', lambda _: pytest.fail('must not retry'))
    with pytest.raises(PermissionError):
        replace_file(tmp_path/'source', tmp_path/'destination')


def test_atomic_text_preserves_declared_utf8_bytes_and_line_endings(tmp_path):
    from data_agent.utils.atomic_files import write_text_atomic
    content = '原件\n下一行\r\n保留原始换行\n'
    path = tmp_path / 'original.json'
    write_text_atomic(path, content)
    assert path.read_bytes() == content.encode('utf-8')


@pytest.mark.parametrize('successor',['replace','delete','create'])
def test_failed_atomic_owner_preserves_independent_successor_and_rolls_back_own_other_file(tmp_path,successor):
    from contextvars import Context
    from data_agent.utils.atomic_files import rollback_atomic_writes,write_bytes_atomic,unlink_with_rollback
    shared,owned=tmp_path/'shared',tmp_path/'owned'
    shared.write_bytes(b'original-shared');owned.write_bytes(b'original-owned')
    with pytest.raises(RuntimeError,match='independent successor'):
        with rollback_atomic_writes():
            write_bytes_atomic(owned,b'owned-change')
            if successor=='create':unlink_with_rollback(shared)
            else:write_bytes_atomic(shared,b'this-owner')
            if successor=='delete':Context().run(lambda:shared.unlink())
            else:Context().run(lambda:write_bytes_atomic(shared,b'independent-original'))
            raise OSError('original producer failure')
    assert owned.read_bytes()==b'original-owned'
    if successor=='delete':assert not shared.exists()
    else:assert shared.read_bytes()==b'independent-original'


def test_trust_metadata_reuses_old_windows_bytes_without_overwriting(tmp_path, monkeypatch):
    from data_agent.config import get_config
    from data_agent.tools.data_io import _persist_trust_record
    monkeypatch.setattr(get_config(), 'sessions_dir', tmp_path / 'sessions')
    record = {'dataset': '原数据', 'quality': {'warnings': []}}
    path = _persist_trust_record('same_original', 'data', 'dataset_contract', record)
    canonical = json.dumps(record, ensure_ascii=False, indent=2, default=str).encode('utf-8')
    assert path.read_bytes() == canonical
    old_windows_bytes = canonical.replace(b'\n', b'\r\n')
    path.write_bytes(old_windows_bytes)
    assert _persist_trust_record('same_original', 'data', 'dataset_contract', record) == path
    assert path.read_bytes() == old_windows_bytes
    path.write_bytes(old_windows_bytes.replace('原数据'.encode('utf-8'), b'forged'))
    with pytest.raises(ValueError, match='identity collision'):
        _persist_trust_record('same_original', 'data', 'dataset_contract', record)


def test_detail_identity_never_overwrites_a_different_result(tmp_path, monkeypatch):
    from data_agent.config import get_config
    from data_agent.tools._utils import persist_detail
    monkeypatch.setattr(get_config(), 'sessions_dir', tmp_path / 'sessions')
    path = persist_detail('immutable_detail', 'same_call', {'value':1})
    original = path.read_bytes()
    assert persist_detail('immutable_detail', 'same_call', {'value':1}) == path
    with pytest.raises(ValueError, match='identity collision'):
        persist_detail('immutable_detail', 'same_call', {'value':2})
    assert path.read_bytes() == original


from tests.support.execution_authorization import authorize_description_request as authorize
from tests.support.execution_authorization import business_scope as scope
from tests.test_trusted_publication_semantics import engine as core_engine

def test_hot_auto_save_preserves_changed_durable_source_and_c14_stops_next_read(core_engine,monkeypatch):
    from pathlib import Path
    import pandas as pd
    from functools import wraps
    from data_agent.config import get_config
    from data_agent.tools.registry import registry
    from tests.support.source_units import external_source_write
    from tests.support.publication_runtime import native_tool_receipt
    loop,_=core_engine
    author=authorize(loop,scope(operations=('inspection',)))
    rid,result=native_tool_receipt(loop,'registry','preview_data',{'name':'orders','n':1})
    assert rid and result['observation']['source_rows']==12 and result['data'][0]['amount']==10
    directory=get_config().sessions_resolved/loop.session_id
    original=next((directory/'data').glob('orders.*'))
    old=original.read_bytes()
    external_source_write(loop,'orders',pd.DataFrame({'amount':[999]}))
    changed=original.read_bytes()
    assert changed!=old
    metadata=(directory/'workspace_meta.json').read_bytes()
    loop._auto_save()
    assert original.read_bytes()==changed and (directory/'workspace_meta.json').read_bytes()==metadata
    import sys
    producer=registry.get('preview_data').func;calls=[]
    previous=sys.getprofile()
    def observe(frame,event,arg):
        if event=='call' and frame.f_code is producer.__code__:calls.append(True)
    sys.setprofile(observe)
    try:rid,error=native_tool_receipt(loop,'registry','preview_data',{'name':'orders','n':2})
    finally:sys.setprofile(previous)
    assert not rid and error['error_type']=='stale_request_source'
    assert not calls and len(author.requests)==1
    assert original.read_bytes()==changed
