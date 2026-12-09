"""Subprocess helper for the real Qt/Blockly store dialog test."""
import json,sys,tempfile,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src/main/python'))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
import enderblocks.app as module
from enderblocks.samples import OBJECT_DETECTION
from enderblocks.fiji import RESULTS_MACRO
from enderblocks.store import validate_entry
catalog={'blocks':[], 'errors':[], 'revision':'fixture'}
for kind,title,identifier,code in [('fiji_processing','Find Maxima (Fiji)','fiji-find-maxima',RESULTS_MACRO), ('python_processing','Object detection (Python)','python-object-detection',OBJECT_DETECTION)]:
 language='fiji' if kind=='fiji_processing' else 'python'
 catalog['blocks'].append(validate_entry({'schema_version':1,'id':identifier,'title':title,'author':'Jerome Mutterer','description':'Example processing block','version':'1.0.0','block':{'type':kind,'fields':{'LABEL':title},'extraState':{'code':code}}},f'image-processing/{language}/{identifier}.json'))
module.list_blocks=lambda:catalog
module.Bridge.checkMicroManager=lambda self:None
app=QApplication([])
folder=tempfile.TemporaryDirectory()
project={'version':1,'source':'simulate','positions':[],'catalogs':{},'selections':{},'workspace':{'blocks':{'languageVersion':0,'blocks':[{'type':'experiment','x':30,'y':30}]}}}
Path(folder.name,'project.json').write_text(json.dumps(project))
w=module.Window(folder.name);w.mm_timer.stop();w.show()
phase={'step':0,'busy':False}
def answer(value):
 phase['busy']=False
 if not value:return
 result=json.loads(value)
 if result.get('waiting'):return
 if result.get('error'):
  print('GUI ERROR:',result['error'],flush=True);w.cleanup();app.exit(1);return
 phase['step']+=1
 if phase['step']==9:
  print('Store GUI passed: category opens dialog, confirmation/cancel, orange marker, close/focus behavior, filtering, metadata, import, persistence, no execution.',flush=True)
  w.cleanup();app.exit(0)
def check():
 if phase['busy']:return
 phase['busy']=True
 steps=[
 "if (!window.enderblocks?.ready) return {waiting:true}; const ws=window.enderblocks.workspace; ws.getTopBlocks(false)[0].select(); const item=ws.getToolbox().getToolboxItems().find(item=>item.getName()==='Store'); if(!item) throw Error('Store category missing'); if(item.colour_!=='#ff7900')throw Error('Store marker is not orange'); ws.getToolbox().setSelectedItem(item); item.onClick(); return {ok:true};",
 "if(!document.getElementById('store-dialog').open || document.getElementById('store-blocks').options.length!==2) return {waiting:true}; if(!document.getElementById('store-author').textContent.includes('Mutterer'))throw Error('Author missing'); document.getElementById('store-close').click(); return {ok:true};",
 "if(document.getElementById('store-dialog').open)throw Error('Store reopened after close'); const item=window.enderblocks.workspace.getToolbox().getToolboxItems().find(item=>item.getName()==='Store'); item.onNodeFocus(); item.setSelected(true); return {ok:true};",
 "if(document.getElementById('store-dialog').open)throw Error('Focus restoration reopened Store'); window.enderblocks.workspace.getToolbox().getToolboxItems().find(item=>item.getName()==='Store').onClick(); return {ok:true};",
 "if(!document.getElementById('store-dialog').open)return {waiting:true}; document.getElementById('store-category').value='image-processing/python'; document.getElementById('store-category').dispatchEvent(new Event('change')); if(document.getElementById('store-blocks').options.length!==1)throw Error('Filter failed'); document.getElementById('store-add').click(); if(!document.getElementById('store-confirm-dialog').open)throw Error('Security confirmation missing'); const warning=document.getElementById('store-security-warning').textContent; if(!warning.includes('not sandboxed') || !warning.includes('files') || !warning.includes('microscope'))throw Error('Incomplete security warning'); if(window.enderblocks.compileProgram().length!==0)throw Error('Block added before confirmation'); document.getElementById('store-confirm-cancel').click(); return {ok:true};",
 "if(!document.getElementById('store-dialog').open || document.getElementById('store-confirm-dialog').open)throw Error('Cancel did not return to Store'); if(window.enderblocks.compileProgram().length!==0)throw Error('Cancelled import added a block'); document.getElementById('store-add').click(); document.getElementById('store-confirm-add').click(); const p=window.enderblocks.compileProgram(); if(p.length!==1 || p[0].type!=='python' || !p[0].code.includes('ndimage.label'))throw Error('Confirmed Python import failed'); window.enderblocks.loadProject(window.enderblocks.getProject()); const b=window.enderblocks.workspace.getAllBlocks(false).find(b=>b.type==='python_processing'); if(JSON.parse(b.data).store.id!=='python-object-detection')throw Error('Metadata lost'); b.select(); window.enderblocks.workspace.getToolbox().getToolboxItems().find(item=>item.getName()==='Store').onClick(); return {ok:true};",
 "if(!document.getElementById('store-dialog').open)return {waiting:true}; document.getElementById('store-category').value='image-processing/fiji'; document.getElementById('store-category').dispatchEvent(new Event('change')); document.getElementById('store-add').click(); if(!document.getElementById('store-confirm-dialog').open || window.enderblocks.compileProgram().length!==1)throw Error('Fiji confirmation bypassed'); document.getElementById('store-confirm-add').click(); const p=window.enderblocks.compileProgram(); if(p.length!==2 || p[1].type!=='fiji' || !p[1].code.includes('Find Maxima'))throw Error('Fiji import failed'); return {ok:true};",
 "if(document.getElementById('store-dialog').open)throw Error('Store reopened after import'); const item=window.enderblocks.workspace.getToolbox().getToolboxItems().find(item=>item.getName()==='Store'); item.onNodeFocus(); item.setSelected(true); return {ok:true};",
 "if(document.getElementById('store-dialog').open || document.getElementById('store-confirm-dialog').open)throw Error('Dialog reopened after focus restoration'); return {ok:true};",
 ]
 script='(()=>{try{'+steps[phase['step']]+'}catch(e){return {error:String(e)}}})()'
 w.page.runJavaScript('JSON.stringify('+script+')',answer)
timer=QTimer();timer.timeout.connect(check);timer.start(250)
QTimer.singleShot(30000,lambda:app.exit(2))
code=app.exec()
assert not w.engine.runner.snapshot()['running'] and w.engine.runner.snapshot()['frames']==0
w.cleanup();folder.cleanup();os._exit(code)
