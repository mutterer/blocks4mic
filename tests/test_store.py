"""Store schema, folder categories, revision consistency and failure isolation."""
import pytest
from enderblocks.store import list_blocks, validate_entry


def entry(identifier='spots'):
    return {'schema_version':1,'id':identifier,'title':'Spots','author':'Author',
            'description':'Find spots','version':'1.0.0',
            'block':{'type':'python_processing','extraState':{'code':'result={}'}}}


def test_catalog_uses_folders_and_pins_downloads_to_commit():
    seen=[]
    def fetch(url):
        seen.append(url)
        if url.endswith('/commits/main'):return {'sha':'commit123'}
        if '/git/trees/' in url:return {'tree':[
            {'type':'blob','path':'README.md'},
            {'type':'blob','path':'image-processing/python/spots.json'},
            {'type':'tree','path':'category.json'},
            {'type':'blob','path':'bad.json'}]}
        if url.endswith('/bad.json'):return {}
        return entry()
    result=list_blocks(fetch)
    assert len(result['blocks'])==1
    block=result['blocks'][0]
    assert block['category']=='image-processing/python'
    assert block['author']=='Author'
    assert block['block']['extraState']['code']=='result={}'
    assert result['revision']=='commit123'
    assert len(result['errors'])==1 and 'bad.json' in result['errors'][0]
    assert any('/commit123/image-processing/python/spots.json' in url for url in seen)


@pytest.mark.parametrize('key',['id','title','author','description','version'])
def test_metadata_is_required(key):
    document=entry();document.pop(key)
    with pytest.raises(ValueError,match=key):validate_entry(document,'spots.json')


def test_one_processing_block_with_code_not_workflow():
    document=entry();document['block']['next']={'block':{'type':'camera_acquire'}}
    with pytest.raises(ValueError,match='one block'):validate_entry(document,'spots.json')
    document=entry();document['block']['extraState']['code']=''
    with pytest.raises(ValueError,match='code'):validate_entry(document,'spots.json')


def test_duplicate_ids_and_truncated_listing():
    def fetch(url):
        if url.endswith('/commits/main'):return {'sha':'abc'}
        if '/git/trees/' in url:return {'tree':[{'type':'blob','path':p} for p in ['a.json','b.json']]}
        return entry()
    result=list_blocks(fetch)
    assert len(result['blocks'])==1 and 'Duplicate' in result['errors'][0]
    def truncated(url):return {'sha':'abc'} if url.endswith('/commits/main') else {'truncated':True}
    with pytest.raises(ValueError,match='truncated'):list_blocks(truncated)


def test_network_error_propagates_for_dialog_to_report():
    def fail(url):raise OSError('offline')
    with pytest.raises(OSError,match='offline'):list_blocks(fail)


from test_micromanager_launcher_ui import ui, wait


def test_store_bridge_fetches_off_ui_thread_and_reports_errors(ui, monkeypatch):
    import json
    from PySide6.QtCore import QThread
    app, bridge, parent = ui
    responses=[]
    bridge.event.connect(lambda value: responses.append(json.loads(value)))
    def fetch():
        assert QThread.currentThread() != app.thread()
        return {'blocks':[entry()], 'errors':[], 'revision':'abc'}
    monkeypatch.setattr('enderblocks.app.list_blocks',fetch)
    bridge.readStore()
    wait(app,lambda: bool(responses))
    assert responses[-1]['kind']=='store' and responses[-1]['ok']
    def fail():raise OSError('offline')
    monkeypatch.setattr('enderblocks.app.list_blocks',fail)
    bridge.readStore()
    wait(app,lambda: len(responses)==2)
    assert responses[-1]['ok'] is False and responses[-1]['error']=='offline'


@pytest.mark.gui
def test_store_dialog_category_import_and_persistence():
    import os
    from pathlib import Path
    import subprocess
    import sys
    result=subprocess.run([sys.executable,str(Path(__file__).with_name('store_dialog_check.py'))],
        env=dict(os.environ,QT_QPA_PLATFORM='offscreen',QTWEBENGINE_CHROMIUM_FLAGS='--no-sandbox --disable-gpu'),
        capture_output=True,text=True,timeout=40)
    assert result.returncode==0,result.stdout+result.stderr
    assert 'Store GUI passed' in result.stdout
