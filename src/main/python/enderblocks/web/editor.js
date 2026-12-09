'use strict';
(() => {
    let desktop, workspace, state, sampleCode, fijiMacro, editingBlock, editingFijiBlock, loading = true, saveTimer, messageTimer, fitFrame;
    let mmConnection = {state:'checking',message:'Checking the Micro-Manager connection.'};
    const activePresets = {}, channelGroups = {};
    let experimentRunning = false, presetPending = false, navigationRunning = false;
    const byId = id => document.getElementById(id);
    const clone = value => JSON.parse(JSON.stringify(value));
    function message(text) {
        byId('message').textContent = text;
        byId('message').hidden = false;
        clearTimeout(messageTimer);
        messageTimer = setTimeout(() => { byId('message').hidden = true; }, 8000);
    }
    function catalog() { return state.catalogs[state.source] || {}; }
    function selected(group) { return (catalog()[group] || []).slice(); }
    function groupOptions() {
        const groups = Object.keys(catalog());
        return groups.length ? groups.map(group => [group, group]) : [['Read MM presets first', '']];
    }
    function presetGroup(role) {
        const groups = Object.keys(catalog());
        if (role === 'channel' && catalog()[channelGroups[state.source]]) return channelGroups[state.source];
        return groups.find(group => group.toLowerCase() === role) || '';
    }
    function presetOptions(role) {
        const presets = catalog()[presetGroup(role)] || [];
        return presets.length ? presets.map(preset => [preset,preset]) : [['Read '+role+' presets first','']];
    }
    function deviceCatalog() { return (state.device_catalogs || {})[state.source] || {}; }
    function deviceOptions() {
        const devices = Object.keys(deviceCatalog());
        return devices.length ? devices.map(device => [device,device]) : [['Refresh devices first','']];
    }
    function propertyOptions(device) {
        const properties = deviceCatalog()[device] || [];
        return properties.length ? properties.map(prop => [prop,prop]) : [['No editable properties','']];
    }
    function refreshDeviceBlocks() {
        for (const block of workspace.getAllBlocks(false)) {
            if (block.type !== 'device_property') continue;
            const device = block.getFieldValue('DEVICE'), property = block.getFieldValue('PROPERTY');
            const devices = deviceOptions();
            block.getField('DEVICE').setOptions(deviceOptions);
            if (devices.some(option => option[1] === device)) block.setFieldValue(device, 'DEVICE');
            block.updateProperties(block.getFieldValue('DEVICE'));
            if (propertyOptions(block.getFieldValue('DEVICE')).some(option => option[1] === property)) block.setFieldValue(property, 'PROPERTY');
        }
    }
    function defineBlocks() {
        class AlertColourField extends Blockly.FieldTextInput {
            constructor(value = '#ffffff') { super(value, candidate => /^#[0-9a-f]{6}$/i.test(candidate) ? candidate : null); }
            static fromJson(options) { return new AlertColourField(options.colour); }
            showEditor_() {
                Blockly.DropDownDiv.hideWithoutAnimation();
                Blockly.DropDownDiv.clearContent();
                const picker = document.createElement('input');
                picker.type = 'color'; picker.value = this.getValue();
                picker.setAttribute('aria-label', 'Alert background color');
                picker.addEventListener('input', () => this.setValue(picker.value));
                Blockly.DropDownDiv.getContentDiv().append(picker);
                Blockly.DropDownDiv.showPositionedByField(this);
            }
        }
        Blockly.fieldRegistry.register('field_alert_colour', AlertColourField);
        const loop = {previousStatement:null, nextStatement:null};
        Blockly.common.defineBlocksWithJsonArray([
            {type:'experiment',message0:'experiment',nextStatement:null,colour:'#294c62',tooltip:'Connect your workflow below. Only one experiment can run at a time.'},
            {type:'vars',message0:'vars',nextStatement:null,colour:'#a65c81',tooltip:'Initialize global variables before the experiment. Values reset on every run.'},
            {...loop,type:'positions_table_add',message0:'add to positions table %1 clear first %2',args0:[{type:'input_value',name:'VALUE'},{type:'field_checkbox',name:'CLEAR',checked:false}],colour:'#6c83a5',tooltip:'Append a position or list of positions. Clear first replaces the table. Does not move the stage.'},
            {type:'pattern_generator',message0:'generate %1 position list',args0:[{type:'field_dropdown',name:'PATTERN',options:[['raster','raster'],['snake','snake'],['random','random'],['spiral','spiral']]}],
                message1:'origin %1',args1:[{type:'input_value',name:'ORIGIN',check:'Position'}],
                message2:'grid columns %1 rows %2',args2:[{type:'field_number',name:'COLS',value:4,min:1,max:10000,precision:1},{type:'field_number',name:'ROWS',value:3,min:1,max:10000,precision:1}],
                message3:'random / spiral points %1 random seed %2',args3:[{type:'field_number',name:'COUNT',value:50,min:1,max:10000,precision:1},{type:'field_number',name:'SEED',value:1,min:0,max:4294967295,precision:1}],
                message4:'X spacing %1 Y spacing %2 µm',args4:[{type:'field_number',name:'STEP_X',value:1},{type:'field_number',name:'STEP_Y',value:1}],
                output:'List',colour:'#6c83a5',tooltip:'Return absolute XYZ positions without moving. Unconnected origin uses current stage XYZ. Raster/snake use columns and rows; spiral/random use points. Random spans 0–180 times each spacing from the origin, matching enderscopy. Z stays at origin Z. Negative spacing reverses an axis. Maximum 10000 positions.'},
            {type:'positions_table_get',message0:'read positions table',output:'List',colour:'#6c83a5',tooltip:'Return a copy of the current positions table as a list.'},
            {...loop,type:'alert_message',message0:'alert %1 text %2 fade after %3 seconds background %4',args0:[{type:'input_value',name:'MESSAGE'},{type:'field_input',name:'TEXT',text:''},{type:'field_number',name:'DELAY',value:1,min:0,max:86400},{type:'field_alert_colour',name:'COLOR',colour:'#ffffff'}],colour:'#b6844c',tooltip:'Show the value followed by your text, wait the specified seconds, then fade out. The experiment continues immediately.'},
            {...loop,type:'global_set',message0:'set global %1 to %2',args0:[{type:'field_input',name:'NAME',text:'value'},{type:'input_value',name:'VALUE'}],colour:'#a65c81'},
            {type:'global_get',message0:'get global %1',args0:[{type:'field_input',name:'NAME',text:'value'}],output:null,colour:'#a65c81'},
            {type:'python_result',message0:'get result key %1',args0:[{type:'field_input',name:'KEY',text:'positions'}],output:null,colour:'#4b9474',tooltip:'Read a key from the latest Python or Fiji result dictionary. Supports numbers, strings, booleans, lists and stage positions.'},
            {type:'python_positions',message0:'positions from Python output',output:'List',colour:'#4b9474',tooltip:'Read the latest Python result.positions as a list of XYZ stage positions in micrometers. Use after Python processing; connect to set global or for each.'},
            {type:'current_image',message0:'current image',output:'Image',colour:'#4b9474',tooltip:'The latest acquired or Python-processed image. Store in a global to keep its reference for later display; image cache limits still apply.'},
            {...loop,type:'show_in_fiji',message0:'show in Fiji %1 title %2',args0:[{type:'input_value',name:'IMAGE',check:'Image'},{type:'field_input',name:'TITLE',text:'Blocks4Mic image'}],colour:'#4b9474',tooltip:'Display this image in the host Fiji. Connect current image or an image variable. Processing blocks keep their input hidden.'},
            {type:'value_time',message0:'current time (Unix seconds)',output:'Number',colour:'#a65c81',tooltip:'Current wall-clock time as seconds since January 1, 1970 UTC, including fractional seconds. Read fresh each time this block is evaluated.'},
            {type:'value_number',message0:'%1',args0:[{type:'field_number',name:'VALUE',value:0}],output:'Number',colour:'#a65c81'},
            {type:'value_string',message0:'text %1',args0:[{type:'field_input',name:'VALUE',text:''}],output:'String',colour:'#a65c81'},
            {type:'value_boolean',message0:'%1',args0:[{type:'field_dropdown',name:'VALUE',options:[['true','TRUE'],['false','FALSE']]}],output:'Boolean',colour:'#a65c81'},
            {type:'current_position',message0:'current position',output:'Position',colour:'#b6844c',tooltip:'Read the current XYZ stage coordinates in micrometers each time this block runs. Does not move the stage.'},
            {type:'value_position',message0:'position X %1 Y %2 Z %3 µm',args0:['X','Y','Z'].map(name => ({type:'input_value',name,check:'Number'})),output:'Position',colour:'#a65c81'},
            {type:'position_axis',message0:'%1 of position %2',args0:[{type:'field_dropdown',name:'AXIS',options:[['X','x'],['Y','y'],['Z','z']]},{type:'input_value',name:'POSITION',check:'Position'}],output:'Number',colour:'#a65c81'},
            {...loop,type:'list_append',message0:'append %1 to global list %2',args0:[{type:'input_value',name:'VALUE'},{type:'field_input',name:'NAME',text:'items'}],colour:'#a65c81'},
            {...loop,type:'loop_list',message0:'for each global %1 in list %2',args0:[{type:'field_input',name:'NAME',text:'item'},{type:'input_value',name:'LIST',check:'List'}],message1:'do %1',args1:[{type:'input_statement',name:'DO'}],colour:'#507cb5',tooltip:'Iterate over a snapshot of the list. The item global keeps its last value. This block does not move the stage.'},
            {...loop,type:'move_position',message0:'move to position %1',args0:[{type:'input_value',name:'POSITION',check:'Position'}],colour:'#b6844c',tooltip:'Move XYZ to this absolute position in micrometers.'},
            {type:'value_arithmetic',message0:'%1 %2 %3',args0:[{type:'input_value',name:'LEFT',check:'Number'},{type:'field_dropdown',name:'OP',options:[['+','add'],['−','subtract'],['×','multiply'],['÷','divide'],['remainder','modulo'],['power','power']]},{type:'input_value',name:'RIGHT',check:'Number'}],output:'Number',colour:'#718b49',inputsInline:true},
            {type:'value_logic',message0:'%1 %2 %3',args0:[{type:'input_value',name:'LEFT',check:'Boolean'},{type:'field_dropdown',name:'OP',options:[['AND','and'],['OR','or'],['XOR','xor']]},{type:'input_value',name:'RIGHT',check:'Boolean'}],output:'Boolean',colour:'#718b49',inputsInline:true},
            {type:'value_not',message0:'NOT %1',args0:[{type:'input_value',name:'VALUE',check:'Boolean'}],output:'Boolean',colour:'#718b49'},
            {type:'value_compare',message0:'%1 %2 %3',args0:[{type:'input_value',name:'LEFT'},{type:'field_dropdown',name:'OP',options:[['=','eq'],['≠','ne'],['<','lt'],['≤','le'],['>','gt'],['≥','ge']]},{type:'input_value',name:'RIGHT'}],output:'Boolean',colour:'#718b49'},
            {...loop,type:'conditional',message0:'if %1',args0:[{type:'input_value',name:'CONDITION',check:'Boolean'}],message1:'then %1',args1:[{type:'input_statement',name:'DO'}],message2:'else %1',args2:[{type:'input_statement',name:'ELSE'}],colour:'#718b49'},
            {...loop,type:'loop_forever',message0:'loop forever',message1:'do %1',args1:[{type:'input_statement',name:'DO'}],colour:'#507cb5',tooltip:'Repeat until Stop experiment or the Stop button is used.'},
            {type:'stop_experiment',message0:'stop experiment',previousStatement:null,colour:'#b65353',tooltip:'Stop the entire experiment and run loop cleanup.'},
            {...loop,type:'loop_time',message0:'loop over time %1 points every %2 seconds',args0:[
                {type:'field_number',name:'COUNT',value:2,min:1,max:100000,precision:1},
                {type:'field_number',name:'INTERVAL',value:5,min:0,max:86400}],
                message1:'do %1',args1:[{type:'input_statement',name:'DO'}],colour:'#507cb5',
                tooltip:'Repeat the nested blocks at scheduled intervals in seconds. Slow operations can lengthen intervals.'},
            {...loop,type:'loop_z',message0:'loop over Z %1 planes',args0:[{type:'field_number',name:'COUNT',value:3,min:1,max:10000,precision:1}],
                message1:'start %1 µm   step %2 µm   %3',args1:[
                    {type:'field_number',name:'START',value:-1},{type:'field_number',name:'STEP',value:1},
                    {type:'field_dropdown',name:'MODE',options:[['relative to current Z','relative'],['absolute Z','absolute']]}],
                message2:'do %1',args2:[{type:'input_statement',name:'DO'}],colour:'#36968d',
                tooltip:'Visit Z planes for an image stack. Acquire inside the loop. Starting Z is restored when the loop finishes or stops.'},
            {...loop,type:'loop_positions',message0:'loop over positions %1',args0:[{type:'field_dropdown',name:'SOURCE',options:[['from positions list','saved'],['from Python output','python'],['from variable','variable']]}],message1:'variable list %1',args1:[{type:'input_value',name:'LIST',check:'List'}],message2:'do %1',args2:[{type:'input_statement',name:'DO'}],colour:'#6c83a5',
                tooltip:'Visit XYZ rows from the positions table, latest Python result.positions, or a list variable connected to the variable list slot. Python positions must be stage coordinates tagged coordinate_system: stage_um. Original XYZ is restored after the loop.'},
            {...loop,type:'move_absolute',message0:'move XYZ absolute',message1:'X %1   Y %2   Z %3 µm',args1:[
                {type:'field_number',name:'X',value:0},{type:'field_number',name:'Y',value:0},{type:'field_number',name:'Z',value:0}],colour:'#b6844c',
                tooltip:'Move the configured XY and focus stages to these coordinates in micrometers; wait for movement to finish.'},
            {...loop,type:'move_relative',message0:'move XYZ relative',message1:'ΔX %1   ΔY %2   ΔZ %3 µm',args1:[
                {type:'field_number',name:'X',value:0},{type:'field_number',name:'Y',value:0},{type:'field_number',name:'Z',value:0}],colour:'#b6844c',
                tooltip:'Move the configured stages by these offsets in micrometers; wait for movement to finish.'},
            {...loop,type:'nd_builder',message0:'nD builder append %1',args0:[{type:'field_dropdown',name:'AXIS',options:[['C','C'],['Z','Z'],['T','T']]}],colour:'#308b9f',tooltip:'Append the current image along C, Z or T. Output is a NumPy XYCZT image. Resets on each run and each outer loop iteration.'},
            {...loop,type:'camera_acquire_current',message0:'acquire image   current exposure',
                message1:'save TIFF %1',args1:[{type:'field_checkbox',name:'SAVE',checked:true}],colour:'#308b9f',
                tooltip:'Acquire using the current camera exposure without changing it. Wait for stages and optionally save TIFF.'},
            {...loop,type:'camera_acquire',message0:'acquire image   exposure %1 ms',args0:[{type:'field_number',name:'EXPOSURE',value:50,min:.001,max:60000}],
                message1:'save TIFF %1',args1:[{type:'field_checkbox',name:'SAVE',checked:true}],colour:'#308b9f',
                tooltip:'Snap the Micro-Manager camera (or explicitly selected simulator), update the live view, and optionally save a TIFF with loop metadata.'}
        ]);
        Blockly.Blocks.value_list = {init:function() {
            this.appendDummyInput().appendField('list with').appendField(new Blockly.FieldNumber(0,0,100,1, count => {
                this.updateItems(Number(count)); return count;
            }), 'COUNT').appendField('items');
            this.setOutput(true, 'List'); this.setColour('#a65c81');
        }, updateItems:function(count) {
            for (let i = count; this.getInput('ITEM'+i); i++) this.removeInput('ITEM'+i);
            for (let i = 0; i < count; i++) if (!this.getInput('ITEM'+i)) this.appendValueInput('ITEM'+i).appendField('item '+(i+1));
        }};
        Blockly.Blocks.working_directory = {init:function() {
            const icon = 'data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24"><path fill="white" d="M3 5h7l2 2h9v13H3z"/></svg>');
            this.appendDummyInput().appendField('working directory').appendField(new Blockly.FieldTextInput(''), 'DIRECTORY')
                .appendField(new Blockly.FieldImage(icon,20,20,'Choose folder',() => chooseWorkingDirectory(this)), 'CHOOSE');
            this.setPreviousStatement(true); this.setNextStatement(true); this.setColour('#a65c81');
            this.setTooltip('Choose a folder for subsequent acquire-image TIFFs. Put under vars to apply to the whole experiment. Empty uses the default image folder.');
        }};
        Blockly.Blocks.python_processing = {init:function() {
            this.code = sampleCode;
            const icon = 'data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24"><path fill="white" d="M4 16v4h4L19 9l-4-4L4 16zm13-13 4 4 1-1c1-1-3-5-4-4z"/></svg>');
            this.appendDummyInput().appendField('Python').appendField(new Blockly.FieldTextInput('image processing'), 'LABEL').appendField(new Blockly.FieldImage(icon,20,20,'Edit Python code',() => openPython(this)));
            this.setPreviousStatement(true); this.setNextStatement(true); this.setColour('#4b9474');
            this.setTooltip('Click the label to rename this block. Click the pencil or right-click → Edit Python. The default code detects objects and outputs pixel positions and number_of_objects. Outputs are available to later Python blocks as inputs.');
        },saveExtraState:function(){return {code:this.code};},loadExtraState:function(value){this.code=value.code === undefined ? sampleCode : value.code;},
        customContextMenu:function(options){options.push({text:'Edit Python…',enabled:true,callback:() => openPython(this)});}};
        Blockly.Blocks.fiji_processing = {init:function() {
            this.code = fijiMacro;
            const icon = 'data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24"><path fill="white" d="M4 16v4h4L19 9l-4-4L4 16zm13-13 4 4 1-1c1-1-3-5-4-4z"/></svg>');
            this.appendDummyInput().appendField('Fiji').appendField(new Blockly.FieldTextInput('find maxima'), 'LABEL').appendField(new Blockly.FieldImage(icon,20,20,'Edit Fiji macro',() => openFiji(this)));
            this.setPreviousStatement(true); this.setNextStatement(true); this.setColour('#4b9474');
            this.setTooltip('Process the latest image invisibly in the host Fiji through shared memory. Assign a JSON dictionary string to results. Use show in Fiji to display an image explicitly.');
        },saveExtraState:function(){return {code:this.code};},loadExtraState:function(value){this.code=value.code === undefined ? fijiMacro : value.code;},
        customContextMenu:function(options){options.push({text:'Edit Fiji macro…',enabled:true,callback:() => openFiji(this)});}};
        for (const role of ['channel','objective']) {
            Blockly.Blocks['change_'+role] = {init:function() {
                this.appendDummyInput().appendField('change '+role).appendField(new Blockly.FieldDropdown(() => presetOptions(role)), 'PRESET');
                this.setPreviousStatement(true); this.setNextStatement(true); this.setColour('#8a6bb3');
                this.setTooltip('Apply the selected '+role+' preset and wait for it to settle. This setting remains active afterwards.');
            }};
        }
        Blockly.Blocks.device_property = {init:function() {
            this.appendDummyInput().appendField('device property').appendField(new Blockly.FieldDropdown(deviceOptions, device => {
                this.updateProperties(device); return device;
            }), 'DEVICE').appendField(new Blockly.FieldDropdown(() => propertyOptions(this.getFieldValue('DEVICE'))), 'PROPERTY')
                .appendField('value').appendField(new Blockly.FieldTextInput(''), 'VALUE');
            this.setPreviousStatement(true); this.setNextStatement(true); this.setColour('#8a6bb3');
            this.setTooltip('Set an editable Micro-Manager device property and wait for the device. Refresh devices to update choices.');
        },updateProperties:function(device) {
            const field = this.getField('PROPERTY');
            if (!field) return;
            const previous = field.getValue(), options = propertyOptions(device);
            field.setOptions(() => propertyOptions(device));
            if (options.some(option => option[1] === previous)) field.setValue(previous);
        }};
        Blockly.Blocks.loop_channels = {init:function() {
            this.appendDummyInput().appendField('loop over channels').appendField(new Blockly.FieldDropdown(groupOptions), 'GROUP');
            this.appendStatementInput('DO').appendField('do');
            this.setPreviousStatement(true); this.setNextStatement(true); this.setColour('#8a6bb3');
            this.setTooltip('Apply all presets from this Micro-Manager group in order, executing the nested blocks for each. Original preset is restored afterwards.');
        }};
    }
    const toolbox = {kind:'categoryToolbox',contents:[
        {kind:'category',name:'Variables',colour:'#a65c81',contents:['vars','working_directory','global_set','global_get','value_time','value_number','value_string','value_boolean','value_position','position_axis','value_list','list_append'].map(type => ({kind:'block',type}))},
        {kind:'category',name:'Operators',colour:'#718b49',contents:['value_arithmetic','value_compare','value_logic','value_not'].map(type => ({kind:'block',type}))},
        {kind:'category',name:'Conditions',colour:'#718b49',contents:['conditional','value_compare','stop_experiment','alert_message'].map(type => ({kind:'block',type}))},
        {kind:'category',name:'Microscopy loops',colour:'#507cb5',contents:[
            {kind:'block',type:'loop_forever'},{kind:'block',type:'loop_list'},{kind:'block',type:'loop_time'},{kind:'block',type:'loop_z'},
            {kind:'block',type:'loop_channels'},{kind:'block',type:'loop_positions'},{kind:'block',type:'change_objective'},{kind:'block',type:'change_channel'}]},
        {kind:'category',name:'Positions table',colour:'#6c83a5',contents:['pattern_generator','positions_table_add','positions_table_get'].map(type => ({kind:'block',type}))},
        {kind:'category',name:'Devices',colour:'#8a6bb3',contents:[{kind:'button',text:'Refresh devices',callbackKey:'REFRESH_DEVICES'},{kind:'block',type:'device_property'}]},
        {kind:'category',name:'Stage',colour:'#b6844c',contents:[
            {kind:'block',type:'current_position'},{kind:'block',type:'move_position'},{kind:'block',type:'move_relative'},{kind:'block',type:'move_absolute'}]},
        {kind:'category',name:'Camera',colour:'#308b9f',contents:[{kind:'block',type:'camera_acquire'},{kind:'block',type:'camera_acquire_current'},{kind:'block',type:'nd_builder'}]},
        {kind:'category',name:'Image processing',colour:'#4b9474',contents:[{kind:'block',type:'python_processing'},{kind:'block',type:'fiji_processing'},{kind:'block',type:'show_in_fiji',inputs:{IMAGE:{block:{type:'current_image'}}}},{kind:'block',type:'current_image'},{kind:'block',type:'python_result'}]},
        {kind:'store_category',name:'Store',colour:'#ff7900',contents:[]}
    ]};
    let storeEntries = [], storeLoaded = false, storeLoading = false, storeVisible = [];
    function storeCategoryName(path) {
        return path.split('/').map(part => part.replace(/-/g,' ').replace(/\b\w/g, c => c.toUpperCase())).join(' / ');
    }
    function renderStoreDetails() {
        const entry = storeVisible[Number(byId('store-blocks').value)];
        byId('store-add').disabled = !entry;
        byId('store-title').textContent = entry ? entry.title : 'Select a block';
        byId('store-author').textContent = entry ? `By ${entry.author} · version ${entry.version}` : '';
        byId('store-description').textContent = entry ? entry.description : '';
        byId('store-path').textContent = entry ? storeCategoryName(entry.category) : '';
        byId('store-code').textContent = entry ? (entry.block.extraState?.code || JSON.stringify(entry.block,null,2)) : '';
    }
    function renderStore() {
        const category = byId('store-category').value;
        const search = byId('store-search').value.toLowerCase();
        storeVisible = storeEntries.filter(entry => (!category || entry.category === category || entry.category.startsWith(category+'/')) &&
            `${entry.title} ${entry.author} ${entry.description} ${entry.category}`.toLowerCase().includes(search));
        byId('store-blocks').replaceChildren();
        storeVisible.forEach((entry,index) => {
            const option = document.createElement('option'); option.value = String(index); option.textContent = entry.title;
            byId('store-blocks').append(option);
        });
        if (storeVisible.length) byId('store-blocks').selectedIndex = 0;
        renderStoreDetails();
    }
    function refreshStore() {
        if (storeLoading) return;
        storeLoading = true;
        byId('store-status').textContent = 'Loading blocks from GitHub…';
        byId('store-refresh').disabled = true;
        desktop.readStore();
    }
    function openStore() {
        if (!byId('store-dialog').open) byId('store-dialog').showModal();
        if (!storeLoaded) refreshStore();
    }
    function receiveStore(event) {
        storeLoading = false; byId('store-refresh').disabled = false;
        if (!event.ok) { byId('store-status').textContent = 'Could not load the store: '+event.error+'. Check your connection and try Refresh.'; return; }
        storeLoaded = true; storeEntries = event.blocks;
        const categories = new Set();
        storeEntries.forEach(entry => {
            const parts = entry.category.split('/');
            parts.forEach((_,index) => categories.add(parts.slice(0,index+1).join('/')));
        });
        byId('store-category').replaceChildren();
        const all = document.createElement('option'); all.value = ''; all.textContent = 'All categories'; byId('store-category').append(all);
        [...categories].sort().forEach(path => {
            const option = document.createElement('option'); option.value = path; option.textContent = storeCategoryName(path); byId('store-category').append(option);
        });
        byId('store-status').textContent = `${storeEntries.length} blocks available.` + (event.errors.length ? ' Some entries could not be loaded: '+event.errors.join('; ') : '');
        renderStore();
    }
    let pendingStoreEntry = null;
    function confirmStoreBlock() {
        const entry = storeVisible[Number(byId('store-blocks').value)];
        if (!entry) return;
        pendingStoreEntry = entry;
        byId('store-confirm-block').textContent = `${entry.title} — ${entry.author}`;
        byId('store-confirm-dialog').showModal();
    }
    function addStoreBlock(entry) {
        if (!entry) return;
        function prepare(block) {
            if (!Blockly.Blocks[block.type]) throw new Error('This block needs a newer Blocks4Mic version: '+block.type);
            delete block.id;
            if (['python_processing','fiji_processing'].includes(block.type) && block.fields) delete block.fields.TIMEOUT;
            Object.values(block.inputs || {}).forEach(input => { if (input.block) prepare(input.block); if (input.shadow) prepare(input.shadow); });
            if (block.next?.block) prepare(block.next.block);
        }
        try {
            const definition = clone(entry.block); prepare(definition);
            definition.data = JSON.stringify({store:{id:entry.id,title:entry.title,author:entry.author,description:entry.description,version:entry.version,repository:entry.repository,path:entry.path}});
            let selected = Blockly.getSelected();
            if (!selected || selected.workspace !== workspace) {
                const heads = workspace.getTopBlocks(false).filter(block => block.type === 'experiment');
                if (heads.length === 1) {
                    selected = heads[0];
                    while (selected.getNextBlock()) selected = selected.getNextBlock();
                }
            }
            Blockly.Events.setGroup(true);
            let block;
            try {
                block = Blockly.serialization.blocks.append(definition, workspace);
                if (selected?.workspace === workspace && selected.nextConnection && !selected.nextConnection.isConnected() && block.previousConnection) {
                    selected.nextConnection.connect(block.previousConnection);
                } else {
                    const metrics = workspace.getMetrics(); block.moveBy(metrics.viewLeft+40, metrics.viewTop+40);
                }
                block.select();
            } finally { Blockly.Events.setGroup(false); }
            byId('store-dialog').close(); workspace.centerOnBlock(block.id); autosave();
            message('Added '+entry.title+'. Its code is available in the processing editor.');
        } catch (error) { byId('store-status').textContent = error.message; }
    }

    function exampleWorkspace() {
        const acquire = {type:'camera_acquire',fields:{EXPOSURE:50,SAVE:true},next:{block:{type:'python_processing'}}};
        const z = {type:'loop_z',fields:{COUNT:3,START:-1,STEP:1,MODE:'relative'},inputs:{DO:{block:acquire}}};
        const channels = {type:'loop_channels',fields:{GROUP:groupOptions()[0][1]},inputs:{DO:{block:z}}};
        const positions = {type:'loop_positions',inputs:{DO:{block:channels}}};
        const time = {type:'loop_time',fields:{COUNT:2,INTERVAL:3},inputs:{DO:{block:positions}}};
        return {blocks:{languageVersion:0,blocks:[{type:'experiment',x:55,y:35,next:{block:time}}]}};
    }
    function compileProgram() {
        const top = workspace.getTopBlocks(true).filter(block => block.isEnabled());
        const experiment = top.filter(block => block.type === 'experiment');
        const variables = top.filter(block => block.type === 'vars');
        if (experiment.length !== 1 || variables.length > 1 || top.length !== experiment.length + variables.length)
            throw new Error('Use one experiment and at most one vars head. Connect all enabled blocks to these heads.');
        function expression(block, depth = 0) {
            if (!block || !block.isEnabled()) throw new Error('Connect a value to every variable and condition input.');
            if (depth > 20) throw new Error('Expression nesting exceeds 20 levels.');
            const value = block.getFieldValue('VALUE');
            switch (block.type) {
            case 'pattern_generator': return {type:'pattern',pattern:block.getFieldValue('PATTERN'),origin:block.getInputTargetBlock('ORIGIN') ? expression(block.getInputTargetBlock('ORIGIN'),depth+1) : {type:'current_position'},...Object.fromEntries(['COLS','ROWS','COUNT','SEED','STEP_X','STEP_Y'].map(key => [key.toLowerCase(),Number(block.getFieldValue(key))]))};
            case 'value_position': return {type:'position',...Object.fromEntries(['X','Y','Z'].map(axis => [axis.toLowerCase(),expression(block.getInputTargetBlock(axis),depth+1)]))};
            case 'position_axis': return {type:'axis',axis:block.getFieldValue('AXIS'),position:expression(block.getInputTargetBlock('POSITION'),depth+1)};
            case 'value_list': return {type:'list',items:Array.from({length:Number(block.getFieldValue('COUNT'))},(_,i) => expression(block.getInputTargetBlock('ITEM'+i),depth+1))};
            case 'current_position': return {type:'current_position'};
            case 'current_image': return {type:'current_image'};
            case 'positions_table_get': return {type:'table_positions'};
            case 'python_result': return {type:'python_result',key:block.getFieldValue('KEY')};
            case 'python_positions': return {type:'python_positions'};
            case 'value_time': return {type:'current_time'};
            case 'value_number': return {type:'literal',value:Number(value)};
            case 'value_string': return {type:'literal',value};
            case 'value_boolean': return {type:'literal',value:value === 'TRUE'};
            case 'global_get': return {type:'get',name:block.getFieldValue('NAME').trim()};
            case 'value_not': return {type:'not',value:expression(block.getInputTargetBlock('VALUE'),depth+1)};
            case 'value_arithmetic': case 'value_logic': return {type:block.type === 'value_arithmetic' ? 'arithmetic' : 'logic',op:block.getFieldValue('OP'),left:expression(block.getInputTargetBlock('LEFT'),depth+1),right:expression(block.getInputTargetBlock('RIGHT'),depth+1)};
            case 'value_compare': return {type:'compare',op:block.getFieldValue('OP'),left:expression(block.getInputTargetBlock('LEFT'), depth+1),right:expression(block.getInputTargetBlock('RIGHT'), depth+1)};
            default: throw new Error('Unsupported value block: '+block.type);
            }
        }
        function sequence(first) {
            const nodes = [];
            for (let block = first; block; block = block.getNextBlock()) {
                if (!block.isEnabled()) continue;
                const number = name => Number(block.getFieldValue(name));
                let node = {id:block.id};
                switch (block.type) {
                case 'working_directory': node = {...node,type:'working_directory',directory:block.getFieldValue('DIRECTORY')}; break;
                case 'positions_table_add': node = {...node,type:'table_add',value:expression(block.getInputTargetBlock('VALUE')),clear:block.getFieldValue('CLEAR') === 'TRUE'}; break;
                case 'alert_message': node = {...node,type:'alert',message:block.getInputTargetBlock('MESSAGE') ? expression(block.getInputTargetBlock('MESSAGE')) : {type:'literal',value:''},text:block.getFieldValue('TEXT'),delay:number('DELAY'),color:block.getFieldValue('COLOR')}; break;
                case 'loop_forever': node = {...node,type:'forever',body:sequence(block.getInputTargetBlock('DO'))}; break;
                case 'stop_experiment': node = {...node,type:'stop'}; break;
                case 'loop_list': node = {...node,type:'foreach',name:block.getFieldValue('NAME').trim(),list:expression(block.getInputTargetBlock('LIST')),body:sequence(block.getInputTargetBlock('DO'))}; break;
                case 'list_append': node = {...node,type:'append',name:block.getFieldValue('NAME').trim(),value:expression(block.getInputTargetBlock('VALUE'))}; break;
                case 'move_position': node = {...node,type:'move_position',position:expression(block.getInputTargetBlock('POSITION'))}; break;
                case 'global_set': node = {...node,type:'set',name:block.getFieldValue('NAME').trim(),value:expression(block.getInputTargetBlock('VALUE'))}; break;
                case 'conditional': node = {...node,type:'if',condition:expression(block.getInputTargetBlock('CONDITION')),body:sequence(block.getInputTargetBlock('DO')),otherwise:sequence(block.getInputTargetBlock('ELSE'))}; break;
                case 'loop_time': node = {...node,type:'time',count:number('COUNT'),interval:number('INTERVAL')}; break;
                case 'loop_z': node = {...node,type:'z',count:number('COUNT'),start:number('START'),step:number('STEP'),mode:block.getFieldValue('MODE')}; break;
                case 'device_property': {
                    const device = block.getFieldValue('DEVICE'), property = block.getFieldValue('PROPERTY');
                    if (!(deviceCatalog()[device] || []).includes(property)) throw new Error('Refresh devices and choose a device property.');
                    node = {...node,type:'property',device,property,value:block.getFieldValue('VALUE')}; break;
                }
                case 'change_channel': case 'change_objective': {
                    const role = block.type === 'change_channel' ? 'channel' : 'objective';
                    const group = presetGroup(role), preset = block.getFieldValue('PRESET');
                    if (!group || !(catalog()[group] || []).includes(preset)) throw new Error('Read Micro-Manager presets and choose a '+role+' preset.');
                    node = {...node,type:'preset',role,group,preset}; break;
                }
                case 'loop_channels': {
                    const group = block.getFieldValue('GROUP');
                    if (!catalog()[group]) throw new Error('Read Micro-Manager presets before using the channels loop.');
                    node = {...node,type:'channels',group,channels:selected(group)};
                    break;
                }
                case 'loop_positions': {
                    const source = block.getFieldValue('SOURCE');
                    node = {...node,type:'positions',positions_source:source === 'saved' ? 'table' : source};
                    if (source === 'variable') node.list = expression(block.getInputTargetBlock('LIST'));
                    break;
                }
                case 'python_processing': node = {...node,type:'python',code:block.code}; break;
                case 'fiji_processing': node = {...node,type:'fiji',code:block.code}; break;
                case 'show_in_fiji': node = {...node,type:'show_fiji',image:expression(block.getInputTargetBlock('IMAGE')),title:block.getFieldValue('TITLE')}; break;
                case 'move_absolute': case 'move_relative': node = {...node,type:'move',mode:block.type === 'move_absolute' ? 'absolute' : 'relative',x:number('X'),y:number('Y'),z:number('Z')}; break;
                case 'nd_builder': node = {...node,type:'nd_builder',axis:block.getFieldValue('AXIS')}; break;
                case 'camera_acquire_current': node = {...node,type:'acquire',save:block.getFieldValue('SAVE') === 'TRUE'}; break;
                case 'camera_acquire': node = {...node,type:'acquire',exposure:number('EXPOSURE'),save:block.getFieldValue('SAVE') === 'TRUE'}; break;
                default: throw new Error('Unsupported block: '+block.type);
                }
                if (['time','z','channels','positions'].includes(node.type)) node.body = sequence(block.getInputTargetBlock('DO'));
                nodes.push(node);
            }
            return nodes;
        }
        return [...(variables.length ? sequence(variables[0].getNextBlock()) : []), ...sequence(experiment[0].getNextBlock())];
    }
    function getProject() {
        return {version:1,source:state.source,workspace:Blockly.serialization.workspaces.save(workspace),
            positions:clone(state.positions),device_catalogs:clone(state.device_catalogs || {}),catalogs:clone(state.catalogs),selections:clone(state.selections)};
    }
    function autosave() {
        if (loading || !workspace) return;
        clearTimeout(saveTimer);
        byId('autosave').textContent = 'Saving…';
        saveTimer = setTimeout(() => desktop.saveProject(JSON.stringify(getProject()), response => {
            const result = JSON.parse(response);
            byId('autosave').textContent = result.ok ? 'Autosaved locally' : 'Save failed';
            if (!result.ok) message(result.error);
        }), 350);
    }
    function renderSource() {
        byId('camera-source').textContent = state.source === 'simulate' ? 'Simulated camera' : 'Micro-Manager camera';
        byId('camera-source').classList.toggle('simulated', state.source === 'simulate');
        const labels = {checking:'Micro-Manager · checking…',online:'● Micro-Manager online',offline:'○ Micro-Manager offline · launch',starting:'◌ Micro-Manager starting…',unavailable:'○ Micro-Manager bridge unavailable'};
        byId('source').textContent = labels[mmConnection.state] || labels.offline;
        byId('source').className = 'source mm-'+mmConnection.state;
        byId('source').title = mmConnection.message;
        byId('source').disabled = ['checking','starting','online'].includes(mmConnection.state);
        byId('presets').textContent = state.source === 'simulate' ? '↻ Simulated presets' : '↻ Read MM presets';
        byId('channel-hint').textContent = state.source === 'simulate' ? 'Simulated presets · click to activate' : 'Channel and Objective · click to activate';
    }
    function renderChannels() {
        const container = byId('channels');
        container.replaceChildren();
        const groups = Object.entries(catalog()).filter(([group]) => ['channel','objective'].includes(group.toLowerCase()) || group === channelGroups[state.source]);
        if (!groups.length) {
            const empty = document.createElement('div'); empty.className = 'empty';
            empty.textContent = 'Click “Read MM presets” to load Channel and Objective groups from Micro-Manager.';
            container.append(empty); return;
        }
        for (const [group,presets] of groups) {
            const row = document.createElement('div'); row.className = 'channel-group';
            const label = document.createElement('strong'); label.textContent = group; row.append(label);
            for (const preset of presets) {
                const button = document.createElement('button');
                button.type = 'button'; button.textContent = preset;
                button.dataset.group = group; button.dataset.preset = preset;
                const active = (activePresets[state.source] || {})[group] === preset;
                button.classList.toggle('active', active);
                button.setAttribute('aria-pressed', String(active));
                button.disabled = experimentRunning || presetPending || navigationRunning;
                button.addEventListener('click', () => {
                    presetPending = true; renderChannels();
                    desktop.activatePreset(group, preset);
                });
                row.append(button);
            }
            container.append(row);
        }
    }
    function renderPositions() {
        const container = byId('positions'); container.replaceChildren();
        state.positions.forEach((position,index) => {
            const row = document.createElement('tr');
            for (const key of ['name','x','y','z']) {
                const cell = document.createElement('td'); const input = document.createElement('input');
                input.value = position[key]; input.type = key === 'name' ? 'text' : 'number';
                input.setAttribute('aria-label', `Position ${index+1} ${key}`);
                if (key !== 'name') input.step = 'any';
                input.addEventListener('change', () => {
                    if (key !== 'name' && (input.value === '' || !Number.isFinite(Number(input.value)))) { input.value = position[key]; return; }
                    position[key] = key === 'name' ? input.value : Number(input.value); autosave();
                });
                cell.append(input); row.append(cell);
            }
            const cell = document.createElement('td'); const remove = document.createElement('button');
            remove.textContent = '×'; remove.title = 'Remove position';
            remove.addEventListener('click', () => { state.positions.splice(index,1); renderPositions(); autosave(); });
            cell.append(remove); row.append(cell); container.append(row);
        });
    }
    function loadProject(project) {
        loading = true;
        state = clone(project);
        let removedCalibration = 0;
        function migrate(value) {
            if (!value || typeof value !== 'object') return value;
            if (Array.isArray(value)) return value.map(migrate).filter(item => item !== null);
            if (value.type === 'pixel_calibration') {
                removedCalibration++;
                return migrate(value.next?.block || null);
            }
            const result = {};
            for (const [key, child] of Object.entries(value)) {
                const cleaned = migrate(child);
                if ((key === 'block' && cleaned === null) || (key === 'next' && !cleaned?.block)) continue;
                result[key] = cleaned;
            }
            if (['python_processing','fiji_processing'].includes(result.type) && result.fields) delete result.fields.TIMEOUT;
            return result;
        }
        if (state.workspace) state.workspace = migrate(state.workspace);
        state.catalogs ||= {simulate:{Channel:['DAPI','FITC']},snap:{}};
        state.selections ||= {}; state.positions ||= []; state.device_catalogs ||= {};
        renderSource(); renderChannels(); renderPositions();
        Blockly.Events.disable();
        try {
            workspace.clear();
            Blockly.serialization.workspaces.load(state.workspace || exampleWorkspace(), workspace);
            const start = workspace.getAllBlocks(false).find(block => block.type === 'experiment');
            if (start) start.setDeletable(false);
        } finally { Blockly.Events.enable(); loading = false; }
        if (removedCalibration) message('Removed the old calibration block. Configure Pixel Size Calibration and its affine transform in Micro-Manager.');
        cancelAnimationFrame(fitFrame);
        fitFrame = requestAnimationFrame(() => {
            Blockly.svgResize(workspace);
            workspace.zoomToFit();
        });
    }
    function onEvent(text) {
        const event = JSON.parse(text);
        if (event.kind === 'store') { receiveStore(event); return; }
        if (event.kind === 'mm_connection') {
            const becameOnline = mmConnection.state !== 'online' && event.state === 'online';
            mmConnection = {state:event.state,message:event.message}; renderSource();
            if (becameOnline && state.source === 'snap') desktop.readDevices();
        } else if (event.kind === 'positions_table') {
            state.positions = clone(event.positions); renderPositions(); autosave();
        } else if (event.kind === 'alert') {
            const toast = document.createElement('div');
            toast.className = 'experiment-alert';
            toast.setAttribute('role', 'status');
            toast.textContent = event.message;
            toast.style.backgroundColor = event.color || '#ffffff';
            const color = (event.color || '#ffffff').slice(1);
            const rgb = [0,2,4].map(i => parseInt(color.slice(i,i+2),16));
            toast.style.color = rgb[0]*.299 + rgb[1]*.587 + rgb[2]*.114 < 140 ? '#ffffff' : '#26394a';
            const delay = event.delay === undefined ? 1 : event.delay;
            toast.style.animationDelay = delay+'s';
            const container = byId('experiment-alerts');
            if (container.children.length >= 5) container.firstElementChild.remove();
            container.append(toast);
            setTimeout(() => toast.remove(), (delay+.3)*1000);
        } else if (event.kind === 'status') {
            const status = event.status;
            navigationRunning = Boolean(event.navigation && event.navigation.running);
            const wasRunning = experimentRunning;
            experimentRunning = status.running;
            for (const button of byId('channels').querySelectorAll('button')) button.disabled = experimentRunning || presetPending || navigationRunning;
            if (wasRunning && !experimentRunning) desktop.readPresets();
            byId('run').disabled = status.running || Boolean(event.live) || navigationRunning;
            byId('new-workflow').disabled = status.running || Boolean(event.live) || navigationRunning;
            byId('stop').disabled = !status.running && !event.live && !navigationRunning;
            byId('presets').disabled = status.running || navigationRunning;
            byId('capture').disabled = status.running || navigationRunning;
            byId('outputs').disabled = !status.output_summary;
            const label = event.live && !status.running ? 'Live view' : ({idle:'Ready',running:'Running',stopping:'Stopping…',completed:'Completed',cancelled:'Stopped',error:'Error'}[status.status] || status.status);
            byId('status').textContent = label;
            byId('status-dot').className = 'status-dot '+(status.status === 'error' ? 'error' : status.running || event.live ? 'running' : '');
            const c = status.context || {};
            const dimensions = [c.time_index !== undefined ? `T ${c.time_index+1}` : '',c.position_name || '',c.channel || '',c.z_um !== undefined ? `Z ${c.z_um} µm` : ''].filter(Boolean).join(' · ');
            byId('detail').textContent = status.error || (status.frames ? `${status.frames} images${dimensions ? ' · '+dimensions : ''}${status.output_summary && status.output_summary.number_of_objects !== null ? ' · '+status.output_summary.number_of_objects+' objects' : ''}` : 'Nest loops, then place acquire inside them.');
            byId('detail').title = status.saved_path || status.error || '';
            if (workspace) workspace.highlightBlock(status.running || status.status === 'error' ? status.block_id : null);
        } else if (event.kind === 'source') {
            state.source = event.source; renderSource(); renderChannels(); refreshDeviceBlocks(); desktop.readDevices(); autosave();
        } else if (event.kind === 'devices') {
            state.device_catalogs ||= {};
            state.device_catalogs[event.source] = event.result.devices;
            if (event.source === state.source) refreshDeviceBlocks();
            autosave();
        } else if (event.kind === 'presets' || event.kind === 'preset_applied') {
            presetPending = false;
            activePresets[event.source] = event.result.active || {};
            channelGroups[event.source] = event.result.preferred;
            state.catalogs[event.source] = event.result.groups;
            // Keep valid selections; new groups initially include all their presets.
            const selections = state.selections[event.source] || {};
            for (const [group,presets] of Object.entries(event.result.groups)) {
                if (selections[group] !== undefined) selections[group] = selections[group].filter(preset => presets.includes(preset));
            }
            state.selections[event.source] = selections;
            if (event.source === state.source) {
                renderChannels();
                const preferred = event.result.preferred;
                const first = catalog()[preferred] ? preferred : Object.keys(catalog())[0] || '';
                for (const block of workspace.getAllBlocks(false)) {
                    if (['change_channel','change_objective'].includes(block.type)) {
                        const role = block.type === 'change_channel' ? 'channel' : 'objective';
                        const options = presetOptions(role);
                        if (!options.some(option => option[1] === block.getFieldValue('PRESET'))) block.setFieldValue(options[0][1], 'PRESET');
                    }
                    if (block.type === 'loop_channels' && !catalog()[block.getFieldValue('GROUP')]) block.setFieldValue(first,'GROUP');
                }
                if (!Object.keys(catalog()).length) message('No configuration presets are defined in Micro-Manager.');
            }
            autosave();
        } else if (event.kind === 'position') {
            if (event.source !== state.source) { message('Camera source changed while reading the position. Read it again.'); return; }
            state.positions.push({name:`Position ${state.positions.length+1}`,...event.result}); renderPositions(); autosave();
        } else if (event.kind === 'project') { loadProject(event.project); autosave(); }
        else if (event.kind === 'error') { presetPending = false; renderChannels(); message(event.message); }
    }
    function chooseWorkingDirectory(block) {
        desktop.chooseWorkingDirectory(block.getFieldValue('DIRECTORY'), text => {
            const response = JSON.parse(text);
            if (!response.ok) { message(response.error); return; }
            if (!response.cancelled && workspace.getBlockById(block.id) === block) block.setFieldValue(response.directory, 'DIRECTORY');
        });
    }
    // Keep a native textarea for selection, accessibility, and plain-text editing.
    // Render tokens as text nodes so script contents never become HTML.
    function highlightPython() {
        const input = byId('python-code'), output = byId('python-highlight');
        const keywords = new Set('False None True and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield match case'.split(' '));
        const builtins = new Set('abs all any bool dict enumerate float int len list max min print range reversed round set sorted str sum tuple zip'.split(' '));
        const tokens = /#[^\n]*|(?:[rRuUbBfF]{0,2})(?:"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|"(?:\\[^]|[^"\\\n])*(?:"|(?=\n)|$)|'(?:\\[^]|[^'\\\n])*(?:'|(?=\n)|$))|\b(?:0[xX][\da-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|\d[\d_]*(?:\.[\d_]*)?(?:[eE][+-]?[\d_]+)?j?)\b|\b[A-Za-z_]\w*\b/g;
        const fragment = document.createDocumentFragment();
        let end = 0, token;
        while ((token = tokens.exec(input.value)) !== null) {
            fragment.append(document.createTextNode(input.value.slice(end, token.index)));
            const value = token[0];
            const kind = value.startsWith('#') ? 'comment' : /^[rRuUbBfF]{0,2}["']/.test(value) ? 'string' : /^\d/.test(value) ? 'number' : keywords.has(value) ? 'keyword' : builtins.has(value) ? 'builtin' : '';
            const node = document.createElement('span');
            if (kind) node.className = `py-${kind}`;
            node.textContent = value;
            fragment.append(node);
            end = token.index + value.length;
        }
        fragment.append(document.createTextNode(input.value.slice(end) + '\n'));
        output.replaceChildren(fragment);
        output.scrollTop = input.scrollTop;
        output.scrollLeft = input.scrollLeft;
    }
    function openFiji(block) {
        editingFijiBlock = block;
        byId('fiji-code').value = block.code === undefined ? fijiMacro : block.code;
        byId('fiji-dialog').showModal();
        byId('fiji-code').focus();
    }
    function openPython(block) {
        editingBlock = block;
        byId('python-code').value = block.code || sampleCode;
        byId('python-code').scrollTop = byId('python-code').scrollLeft = 0;
        highlightPython();
        byId('python-dialog').showModal();
        byId('python-code').focus();
    }
    function handleResponse(text) { const response = JSON.parse(text); if (!response.ok) message(response.error); }
    function init(boot) {
        state = boot.project;
        sampleCode = boot.sample_code;
        fijiMacro = boot.fiji_macro;
        state.catalogs ||= {}; state.selections ||= {};
        defineBlocks();
        const theme = Blockly.Theme.defineTheme('enderblocks', {base:Blockly.Themes.Classic,
            componentStyles:{workspaceBackgroundColour:'#fbfdfe',toolboxBackgroundColour:'#f9fbfd',toolboxForegroundColour:'#40586d',flyoutBackgroundColour:'#edf2f6',flyoutForegroundColour:'#40586d',scrollbarColour:'#a9bbc9',insertionMarkerColour:'#147d70',insertionMarkerOpacity:.3},
            fontStyle:{family:'Segoe UI, Arial, sans-serif',size:12}});
        class StoreCategory extends Blockly.ToolboxCategory {
            init() {
                super.init();
                this.getDiv().addEventListener('keydown', event => {
                    if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault(); event.stopPropagation(); openStore();
                    }
                });
            }
            // Focus restoration and hover can select a category without an
            // intentional activation. Only a click or Enter/Space opens Store.
            onClick() { setTimeout(openStore,0); }
        }
        Blockly.registry.register(Blockly.registry.Type.TOOLBOX_ITEM, 'store_category', StoreCategory);
        workspace = Blockly.inject('blockly',{toolbox,theme,renderer:'zelos',media:'vendor/media/',sounds:false,
            grid:{spacing:24,length:2,colour:'#dce6ed',snap:false},trashcan:true,
            zoom:{controls:true,wheel:false,startScale:.85,maxScale:1.5,minScale:.001},
            move:{scrollbars:true,drag:true,wheel:true}});
        byId('store-close').addEventListener('click', () => byId('store-dialog').close());
        byId('store-dialog').addEventListener('close', () => workspace.getToolbox().clearSelection());
        byId('store-refresh').addEventListener('click', refreshStore);
        byId('store-category').addEventListener('change', renderStore);
        byId('store-search').addEventListener('input', renderStore);
        byId('store-blocks').addEventListener('change', renderStoreDetails);
        byId('store-add').addEventListener('click', confirmStoreBlock);
        byId('store-confirm-cancel').addEventListener('click', () => byId('store-confirm-dialog').close());
        byId('store-confirm-dialog').addEventListener('close', () => { if (!byId('store-confirm-dialog').open) pendingStoreEntry = null; });
        byId('store-confirm-add').addEventListener('click', () => {
            const entry = pendingStoreEntry;
            pendingStoreEntry = null;
            byId('store-confirm-dialog').close();
            addStoreBlock(entry);
        });
        workspace.registerButtonCallback('REFRESH_DEVICES', () => desktop.readDevices());
        loadProject(boot.project);
        desktop.readDevices();
        byId('source').addEventListener('click', () => {
            if (mmConnection.state === 'offline') {
                mmConnection = {state:'starting',message:'Launching Micro-Manager…'}; renderSource(); desktop.launchMicroManager();
            } else desktop.checkMicroManager();
        });
        desktop.checkMicroManager();
        workspace.addChangeListener(event => { if (!event.isUiEvent) autosave(); });
        new ResizeObserver(() => Blockly.svgResize(workspace)).observe(byId('blockly'));
        byId('run').addEventListener('click', () => {
            try { autosave(); desktop.runProgram(JSON.stringify({program:compileProgram(),positions:clone(state.positions)}),handleResponse); }
            catch (error) { message(error.message); }
        });
        byId('outputs').addEventListener('click', () => desktop.readOutputs(text => {
            const response = JSON.parse(text);
            byId('outputs-json').textContent = JSON.stringify(response.outputs,null,2);
            byId('outputs-dialog').showModal();
        }));
        byId('outputs-close').addEventListener('click', () => byId('outputs-dialog').close());
        byId('outputs-save').addEventListener('click', () => desktop.exportOutputs(handleResponse));
        byId('python-close').addEventListener('click', () => byId('python-dialog').close());
        byId('fiji-close').addEventListener('click', () => byId('fiji-dialog').close());
        byId('fiji-sample').addEventListener('click', () => { byId('fiji-code').value = fijiMacro; });
        byId('fiji-apply').addEventListener('click', () => {
            if (editingFijiBlock && workspace.getBlockById(editingFijiBlock.id)) {
                const old = editingFijiBlock.code;
                editingFijiBlock.code = byId('fiji-code').value;
                Blockly.Events.fire(new Blockly.Events.BlockChange(editingFijiBlock,'mutation',null,JSON.stringify({code:old}),JSON.stringify({code:editingFijiBlock.code})));
                autosave();
            }
            byId('fiji-dialog').close();
        });
        byId('fiji-code').addEventListener('keydown', event => {
            if (event.key === 'Tab') {
                event.preventDefault();
                event.target.setRangeText('    ',event.target.selectionStart,event.target.selectionEnd,'end');
            }
        });
        byId('python-sample').addEventListener('click', () => { byId('python-code').value = sampleCode; highlightPython(); });
        byId('python-code').addEventListener('input', highlightPython);
        byId('python-code').addEventListener('scroll', () => {
            byId('python-highlight').scrollTop = byId('python-code').scrollTop;
            byId('python-highlight').scrollLeft = byId('python-code').scrollLeft;
        });
        byId('python-apply').addEventListener('click', () => {
            if (editingBlock && workspace.getBlockById(editingBlock.id)) {
                const old = editingBlock.code;
                editingBlock.code = byId('python-code').value;
                Blockly.Events.fire(new Blockly.Events.BlockChange(editingBlock,'mutation',null,JSON.stringify({code:old}),JSON.stringify({code:editingBlock.code})));
                autosave();
            }
            byId('python-dialog').close();
        });
        byId('python-code').addEventListener('keydown', event => {
            if (event.key === 'Tab') {
                event.preventDefault(); const input = event.target;
                const start = input.selectionStart, end = input.selectionEnd;
                input.setRangeText('    ',start,end,'end');
                highlightPython();
            }
        });
        byId('stop').addEventListener('click', () => desktop.stopProgram(handleResponse));
        byId('presets').addEventListener('click', () => desktop.readPresets());
        byId('capture').addEventListener('click', () => desktop.capturePosition());
        byId('add-position').addEventListener('click', () => {
            state.positions.push({name:`Position ${state.positions.length+1}`,x:0,y:0,z:0}); renderPositions(); autosave();
        });
        byId('new-workflow').addEventListener('click', () => {
            const hasContent = workspace.getAllBlocks(false).some(block => block.type !== 'experiment') || state.positions.length;
            if (hasContent && !confirm('Start a new workflow? Use Save as… first to keep the current workflow.')) return;
            clearTimeout(saveTimer);
            desktop.newWorkflow(JSON.stringify(getProject()), handleResponse);
        });
        byId('images').addEventListener('click', () => {
            const heads = workspace.getTopBlocks(true).filter(block => ['vars','experiment'].includes(block.type));
            heads.sort((a,b) => Number(b.type === 'vars') - Number(a.type === 'vars'));
            const directoryBlock = heads.flatMap(head => head.getDescendants(false)).find(block => {
                if (block.type !== 'working_directory') return false;
                for (let parent = block; parent; parent = parent.getParent()) if (!parent.isEnabled()) return false;
                return true;
            });
            desktop.openImages(directoryBlock ? directoryBlock.getFieldValue('DIRECTORY') : '', handleResponse);
        });
        byId('save').addEventListener('click', () => desktop.exportProject(JSON.stringify(getProject()),handleResponse));
        byId('open').addEventListener('click', () => desktop.openProject(handleResponse));
        byId('example').addEventListener('click', () => {
            if (workspace.getUndoStack().length && !confirm('Replace the workspace with the nested-loop example? Save as a project first to keep your current blocks.')) return;
            state.workspace = null; loadProject(getProjectWithExample()); autosave();
        });
        function getProjectWithExample() { return {...getProject(),workspace:exampleWorkspace()}; }
        desktop.event.connect(onEvent);
        window.enderblocks = {workspace,openStore,compileProgram,getProject,loadProject,openPython,openFiji,get source(){return state.source;},ready:true};
        byId('stop').disabled = true;
        autosave();
        console.log('Blocks4Mic Blockly workspace ready');
    }
    if (typeof QWebChannel === 'undefined') { message('Launch Blocks4Mic with the Python desktop app.'); return; }
    new QWebChannel(qt.webChannelTransport, channel => {
        desktop = channel.objects.desktop;
        desktop.bootstrap(text => {
            try { const boot = JSON.parse(text); init(boot); }
            catch (error) { message('Could not load the editor: '+error.message); console.error(error.stack); }
        });
    });
})();
