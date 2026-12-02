import base64
import hashlib
import io
import tomllib
from pathlib import Path

import pytest
from openpyxl import Workbook
from streamlit.testing.v1 import AppTest

from cloud_storage import NeonStorage, validate_object
from file_policy import MAX_PREVIEW_INPUT, UPLOAD_LIMIT_MB
from filetools import parse_upload
from foldertools import prepare_uploads
from workspace import Forbidden, WorkspaceError, prepare_import
from tests.test_neon_ai import FakeS3, ENDPOINT
from tests.test_workspace import workspace
from tests.test_ui import healthy


class StorageClient(FakeS3):
    def __init__(self):
        super().__init__()
        self.multipart, self.signed = [], []

    def upload_fileobj(self, source, bucket, key, ExtraArgs, Config):
        self.multipart.append((bucket, key, Config.max_concurrency))
        self.put_object(Bucket=bucket, Key=key, Body=source.read(), **ExtraArgs)

    def generate_presigned_url(self, method, Params, ExpiresIn):
        self.signed.append((method, Params, ExpiresIn))
        return ENDPOINT + '/gday-private/original?signature=synthetic'


def attach(store):
    client = StorageClient()
    store.storage = NeonStorage(ENDPOINT, 'gday-private', 'local-test', 'local-secret', 'eu-central-1', client)
    return client


def test_larger_original_round_trip_has_no_old_size_or_cache_limit(workspace):
    store, token = workspace
    client = attach(store)
    raw = b'unchanged-original\x00' * 550_000  # >8 MiB, arbitrary binary
    records, _ = prepare_uploads([('large.bin', raw)], 'p_general', storage=store.storage)
    assert 'blob' not in records[0] and records[0]['object']['size'] == len(raw)
    store.add_files(token, records)
    saved = store.read(token)[0]['files'][0]
    assert store.file_bytes(token, saved['id']) == raw
    assert store.file_bytes(token, saved['id']) == raw
    assert len(client.gets) == 2  # Large originals never consume the LRU budget.
    portable = store.export_with_originals(token)
    assert base64.b64decode(prepare_import(portable)['data']['files'][0]['blob']) == raw
    client.objects[('gday-private', saved['object']['key'])] = raw[:-1]
    with pytest.raises(WorkspaceError, match='سلامة'):
        store.file_bytes(token, saved['id'])


def test_multipart_upload_and_private_download_keep_large_bytes_out_of_workspace(workspace):
    store, token = workspace
    client = attach(store)
    raw = b'original-content' * 1_200_000  # >16 MiB -> multipart + direct GET
    records, _ = prepare_uploads([('المشروع/ملف كبير.bin', raw)], 'p_general', directory=True, storage=store.storage)
    assert client.multipart and client.multipart[0][2] == 2
    store.add_files(token, records)
    state, _ = store.read(token)
    saved = state['files'][0]
    assert len(store.backup_bytes(state)) < 4000
    assert saved['object']['sha256'] == hashlib.sha256(raw).hexdigest()
    assert store.file_download_url(token, saved['id']).startswith(ENDPOINT)
    method, params, expiry = client.signed[-1]
    assert method == 'get_object' and expiry == 300 and params['Bucket'] == 'gday-private'
    assert '%D9%85' in params['ResponseContentDisposition']
    assert not client.gets  # Presigning does not load any original into RAM.
    store.logout(token)
    with pytest.raises(Forbidden):
        store.file_download_url(token, saved['id'])
    assert len(client.signed) == 1


def test_folder_over_64_mib_and_200_files_saves_atomically(workspace):
    store, token = workspace
    attach(store)
    raw = b'original' * (9 * 1024 * 1024 // 8)
    uploads = [(f'folder/large{i}.bin', raw) for i in range(8)]
    uploads += [(f'folder/small{i}.txt', b'content') for i in range(203)]
    records, ignored = prepare_uploads(uploads, 'p_general', directory=True, storage=store.storage)
    assert len(records) == 211 and ignored == 0
    report = store.add_files(token, records, deduplicate=True)
    assert report == {'added': 211, 'skipped': 0, 'folders_added': 1}
    saved = store.read(token)[0]['files'][0]
    assert store.file_bytes(token, saved['id']) == raw


def test_large_original_and_wide_excel_keep_original_even_when_preview_is_bounded():
    raw = b'x' * (MAX_PREVIEW_INPUT + 1)
    record = parse_upload('large.bin', raw, 'p_general', allow_attachment=True)
    assert record['previewLimited'] and base64.b64decode(record['blob']) == raw
    book = Workbook()
    book.active.append(list(range(61)))
    output = io.BytesIO()
    book.save(output)
    raw = output.getvalue()
    record = parse_upload('wide.xlsx', raw, 'p_general', allow_attachment=True)
    assert record['type'] == 'attachment' and record['previewLimited']
    assert base64.b64decode(record['blob']) == raw
    with pytest.raises(WorkspaceError, match='60'):
        parse_upload('wide.xlsx', raw, 'p_general')


def test_large_original_opens_download_without_fetching_it(workspace, monkeypatch):
    store, token = workspace
    client = attach(store)
    raw = b'original' * (MAX_PREVIEW_INPUT // 8 + 1)
    records, _ = prepare_uploads([('large.bin', raw)], 'p_general', storage=store.storage)
    store.add_files(token, records)
    monkeypatch.setattr(store, 'file_bytes', lambda *args: pytest.fail('large original fetched on dialog open'))
    app = AppTest.from_string('''
import streamlit as st
from components import edit_file
store = st.session_state['store']
token = st.session_state['token']
state, revision, actor = store.context(token)
edit_file(store, token, state, actor, state['files'][0])
''', default_timeout=20)
    app.session_state['store'] = store
    app.session_state['token'] = token
    app.run()
    healthy(app)
    assert app.get('link_button')[0].proto.label == 'تنزيل الملف الأصلي'
    assert not client.gets
    assert any('الأصل محفوظ' in item.value for item in app.info)


def test_deleted_record_cannot_mint_an_old_object_link(workspace):
    store, token = workspace
    client = attach(store)
    records, _ = prepare_uploads([('original.bin', b'unchanged')], 'p_general', storage=store.storage)
    store.add_files(token, records)
    saved = store.read(token)[0]['files'][0]
    store.remove(token, 'files', saved['id'], saved['version'])
    with pytest.raises(WorkspaceError, match='غير موجود'):
        store.file_download_url(token, saved['id'])
    assert not client.signed


def test_transport_limits_match_and_object_validation_stays_strict():
    config = tomllib.loads((Path(__file__).parents[1] / '.streamlit/config.toml').read_text())
    assert config['server']['maxUploadSize'] == UPLOAD_LIMIT_MB == 2048
    reference = {'version': 1, 'endpoint': ENDPOINT, 'bucket': 'gday-private',
                 'key': 'gday/v1/' + 'a' * 64, 'sha256': 'a' * 64, 'size': 3 * 1024**3}
    assert validate_object(reference) == reference
    for bad in (-1, True, '100'):
        with pytest.raises(WorkspaceError):
            validate_object(reference | {'size': bad})
