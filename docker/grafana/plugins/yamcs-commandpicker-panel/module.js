// HS2 Command Picker: a Grafana panel written in plain JavaScript, so it needs no build step.
// It talks to Yamcs through the data source of the JAOPS Yamcs plugin.
define(['react', '@grafana/data', '@grafana/runtime', '@grafana/ui'], function (React, data, runtime, ui) {
  'use strict';
  var h = React.createElement;
 
  // Arguments of a command, including inherited ones that the database has not already fixed.
  function argumentsOf(info) {
    var args = [];
    var fixed = {};
    for (var c = info; c; c = c.baseCommand) {
      (c.argumentAssignment || []).forEach(function (a) { fixed[a.name] = true; });
      args = (c.argument || []).concat(args);
    }
    return args.filter(function (a) { return !fixed[a.name]; });
  }
 
  // Turns the form's text into { args } to send, or { error }.
  function readForm(args, values) {
    var out = {};
    for (var i = 0; i < args.length; i++) {
      var a = args[i];
      var t = a.type || {};
      var v = values[a.name];
      if (v === undefined || (v === '' && t.engType !== 'string')) {
        if (a.initialValue !== undefined) { continue; } // Yamcs applies the default
        return { error: a.name + ' is required' };
      }
      if (t.engType === 'integer' || t.engType === 'float') {
        var n = Number(v);
        if (v.trim() === '' || !isFinite(n)) { return { error: a.name + ' must be a number' }; }
        if (t.engType === 'integer' && !/^\s*[+-]?(\d+|0x[0-9a-f]+)\s*$/i.test(v)) {
          return { error: a.name + ' must be a whole number' };
        }
        if (t.rangeMin !== undefined && n < Number(t.rangeMin)) { return { error: a.name + ' must be at least ' + t.rangeMin }; }
        if (t.rangeMax !== undefined && n > Number(t.rangeMax)) { return { error: a.name + ' must be at most ' + t.rangeMax }; }
        out[a.name] = v.trim(); // sent as text so large integers keep every digit
      } else if (t.engType === 'aggregate' || String(t.engType).slice(-2) === '[]' || t.engType === 'array') {
        try { out[a.name] = JSON.parse(v); } catch (e) { return { error: a.name + ' must be valid JSON' }; }
      } else {
        out[a.name] = v;
      }
    }
    return { args: out };
  }
 
  // '/A/B/CMD' is in folder '/A/B'.
  function folderOf(name) { return name.slice(0, name.lastIndexOf('/')); }
 
  // The folders directly inside `parent` ('' is the top), with how many commands each holds.
  function subfolders(commands, parent) {
    var count = {};
    commands.forEach(function (c) {
      if (c.value.indexOf(parent + '/') !== 0) { return; }
      var rest = c.value.slice(parent.length + 1).split('/');
      if (rest.length > 1) { count[rest[0]] = (count[rest[0]] || 0) + 1; }
    });
    return Object.keys(count).sort().map(function (name) {
      return { label: name, value: parent + '/' + name, description: count[name] + (count[name] === 1 ? ' command' : ' commands') };
    });
  }
 
  // The commands directly inside a folder, under their short names.
  function commandsIn(commands, folder) {
    return commands.filter(function (c) { return folderOf(c.value) === folder; }).map(function (c) {
      return { label: c.value.slice(folder.length + 1), value: c.value, description: c.description };
    });
  }
 
  function choicesFor(type) {
    if (type.engType === 'enumeration') {
      return (type.enumValue || []).map(function (e) { return { label: e.label, value: e.label }; });
    }
    if (type.engType === 'boolean') {
      var yes = type.oneStringValue || 'True';
      var no = type.zeroStringValue || 'False';
      return [{ label: no, value: no }, { label: yes, value: yes }];
    }
    return null;
  }
 
  function messageOf(err) {
    var d = (err && err.data) || {};
    return [d.message, d.error].filter(Boolean).join(': ') || (err && (err.message || err.statusText)) || 'Request failed';
  }
 
  function CommandPicker(props) {
    var base = '/api/datasources/uid/' + encodeURIComponent(props.options.datasourceUid) +
      '/resources/endpoint/' + encodeURIComponent(props.options.endpoint);
    var s = React.useState;
    var list = s([]), commands = list[0], setCommands = list[1];
    var sel = s(null), selected = sel[0], setSelected = sel[1];
    var inf = s(null), info = inf[0], setInfo = inf[1];
    var val = s({}), values = val[0], setValues = val[1];
    var com = s(''), comment = com[0], setComment = com[1];
    var pen = s(null), pending = pen[0], setPending = pen[1]; // what the confirm dialog shows
    var bus = s(false), busy = bus[0], setBusy = bus[1];
    var res = s(null), result = res[0], setResult = res[1];
    var latest = React.useRef(null);
    var fol = s(''), folder = fol[0], setFolder = fol[1]; // the deepest folder picked so far
    var box = s(false), dontAsk = box[0], setDontAsk = box[1]; // the box in the dialog
 
    React.useEffect(function () {
      runtime.getBackendSrv().get(base + '/commands').then(
        function (found) {
          setCommands(found.map(function (c) { return { label: c.name, value: c.name, description: c.description }; }));
        },
        function (err) { setResult({ severity: 'error', text: 'Could not list commands. ' + messageOf(err) }); }
      );
    }, [base]);
 
    function choose(option) {
      var name = option ? option.value : null;
      latest.current = name;
      setSelected(name);
      setInfo(null);
      setValues({});
      setComment('');
      setResult(null);
      if (!name) { return; }
      runtime.getBackendSrv().get(base + '/command/info', { name: name }).then(
        function (loaded) {
          if (latest.current !== name) { return; } // another command was picked meanwhile
          var start = {};
          argumentsOf(loaded).forEach(function (a) {
            if (a.initialValue !== undefined) { start[a.name] = String(a.initialValue); }
          });
          setValues(start);
          setInfo(loaded);
        },
        function (err) { setResult({ severity: 'error', text: 'Could not load ' + name + '. ' + messageOf(err) }); }
      );
    }
 
    function chooseFolder(path) {
      setFolder(path);
      choose(null);
    }
 
    function set(name, value) {
      var next = Object.assign({}, values);
      next[name] = value;
      setValues(next);
      setResult(null);
    }
 
    function review() {
      var form = readForm(argumentsOf(info), values);
      if (form.error) { setResult({ severity: 'error', text: form.error }); return; }
      setResult(null);
      var command = { name: selected, arguments: form.args, comment: comment };
      if (props.options.confirmBeforeSend === false) { send(command); return; }
      setDontAsk(false);
      setPending(command);
    }
 
    function send(command) {
      setPending(null);
      setBusy(true);
      runtime.getBackendSrv().post(base + '/command/issue', command).then(
        function () { setBusy(false); setResult({ severity: 'success', text: 'Yamcs accepted ' + command.name + '. Check Command History for execution.' }); },
        function (err) { setBusy(false); setResult({ severity: 'error', text: 'Send failed. ' + messageOf(err) }); }
      );
    }
 
    var fields = info ? argumentsOf(info).map(function (a) {
      var t = a.type || {};
      var choices = choicesFor(t);
      var range = t.rangeMin !== undefined || t.rangeMax !== undefined
        ? ' (' + (t.rangeMin !== undefined ? t.rangeMin : '') + ' to ' + (t.rangeMax !== undefined ? t.rangeMax : '') + ')' : '';
      return h(ui.Field, { key: selected + a.name, label: a.name + ' : ' + t.engType + range, description: a.description },
        choices
          ? h(ui.Combobox, { options: choices, value: values[a.name] !== undefined ? values[a.name] : null,
              onChange: function (o) { set(a.name, o ? o.value : undefined); } })
          : h(ui.Input, { value: values[a.name] !== undefined ? values[a.name] : '', 'aria-label': a.name,
              onChange: function (e) { set(a.name, e.currentTarget.value); } }));
    }) : null;
 
    // One dropdown per folder level: picking one reveals the next.
    var levels = [];
    var parts = folder.split('/').slice(1);
    var names = ['System', 'Subsystem', 'Component'];
    var parent = '';
    for (var i = 0; i <= parts.length; i++) {
      var options = subfolders(commands, parent);
      if (!options.length) { break; }
      levels.push((function (above, level) {
        var picked = level < parts.length ? above + '/' + parts[level] : null;
        return h(ui.Field, { key: 'level' + level + above, label: names[level] || 'Folder' },
          h(ui.Combobox, { options: options, value: picked, isClearable: true, placeholder: 'Select',
            onChange: function (o) { chooseFolder(o ? o.value : above); } }));
      })(parent, i));
      parent = parent + '/' + parts[i];
    }
    var here = commandsIn(commands, folder);
 
    // Each choice sits indented under the one before it, joined by a gold guide line.
    var nested = [
      here.length > 0 && h(ui.Field, { key: 'command' + folder, label: 'Command' },
        h(ui.Combobox, { options: here, value: selected, onChange: choose, isClearable: true, placeholder: 'Type to search' })),
      fields,
      info && h(ui.Field, { key: 'comment', label: 'Comment (optional)' },
        h(ui.Input, { value: comment, 'aria-label': 'Comment', onChange: function (e) { setComment(e.currentTarget.value); } })),
      info && h(ui.Button, { key: 'send', onClick: review, disabled: busy, icon: 'message' }, busy ? 'Sending...' : 'Send')
    ];
    for (var n = levels.length - 1; n >= 0; n--) {
      nested = [levels[n], h('div', { key: 'under' + n,
        style: { marginLeft: 8, paddingLeft: 16, borderLeft: '2px solid #b7a57a' } }, nested)];
    }
 
    return h('div', { style: { width: props.width, height: props.height, overflow: 'auto', padding: 8 } },
      nested,
      result && h('div', { style: { marginTop: 8 } }, h(ui.Alert, { severity: result.severity, title: result.text })),
      pending && h(ui.ConfirmModal, {
        isOpen: true,
        title: 'Send this command?',
        body: h('div', null,
          h('pre', null, pending.name + '\n' + JSON.stringify(pending.arguments, null, 2)),
          h(ui.Checkbox, { label: "Don't ask again", value: dontAsk,
            onChange: function (e) { setDontAsk(e.currentTarget.checked); } })),
        confirmText: 'Send command',
        onConfirm: function () {
          // Turns the panel option off. It lasts after a reload only if the dashboard is saved.
          if (dontAsk) { props.onOptionsChange(Object.assign({}, props.options, { confirmBeforeSend: false })); }
          send(pending);
        },
        onDismiss: function () { setPending(null); }
      }));
  }
 
  var plugin = new data.PanelPlugin(CommandPicker).setPanelOptions(function (builder) {
    builder
      .addTextInput({ path: 'datasourceUid', name: 'Yamcs data source UID', defaultValue: 'yamcs' })
      .addTextInput({ path: 'endpoint', name: 'Yamcs endpoint', defaultValue: 'myproject_realtime' })
      .addBooleanSwitch({ path: 'confirmBeforeSend', name: 'Confirm before sending', defaultValue: true });
  });
  return { plugin: plugin };
});