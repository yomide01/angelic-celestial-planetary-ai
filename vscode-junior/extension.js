// Junior's bridge into VS Code.
//
// Each VS Code window starts a small HTTP server on 127.0.0.1 (a random free port, this laptop only) and writes
// {port, token, pid, folders} to ~/.junior/vscode/<pid>.json. Junior reads that file and calls the server with
// the token; anything without the token is refused. Nothing is sent anywhere else.
//
// What Junior can do here: list the workspace, open a file at a line, read the Problems list (diagnostics from
// the language servers), replace text or lines in a file and save it, save all, run a command in a visible
// "Junior" terminal, and show a message.
const vscode = require('vscode');
const http = require('http');
const crypto = require('crypto');
const fs = require('fs');
const os = require('os');
const path = require('path');

const DIR = path.join(os.homedir(), '.junior', 'vscode');
let server = null;
let infoFile = null;
let serverToken = null;
let status = null;

function folders() {
  return (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath);
}

function insideWorkspace(targetPath) {
  const resolved = path.resolve(targetPath);
  const low = resolved.toLowerCase();
  // Never edit system folders or Junior's own secrets/config via VS Code bridge
  if (/[\\/]\.env($|\.)/i.test(low) || /[\\/]config\.ya?ml$/i.test(low)) return false;
  return folders().some(root => {
    const r = path.resolve(root);
    return low === r.toLowerCase() || low.startsWith(r.toLowerCase() + path.sep);
  });
}

function tokenMatches(given, expected) {
  if (typeof given !== 'string' || typeof expected !== 'string') return false;
  const a = Buffer.from(given, 'utf8');
  const b = Buffer.from(expected, 'utf8');
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}

function writeInfo(port, token) {
  fs.mkdirSync(DIR, { recursive: true });
  infoFile = path.join(DIR, `${process.pid}.json`);
  fs.writeFileSync(infoFile, JSON.stringify({ port, token, pid: process.pid, folders: folders(),
                                               version: vscode.version, started: Date.now() }));
}

const SEVERITY = ['error', 'warning', 'info', 'hint'];

function diagList(uriFilter) {
  const out = [];
  for (const [uri, diags] of vscode.languages.getDiagnostics()) {
    if (uri.scheme !== 'file') continue;
    if (uriFilter && !uri.fsPath.toLowerCase().startsWith(uriFilter.toLowerCase())) continue;
    for (const d of diags) {
      out.push({ file: uri.fsPath, line: d.range.start.line + 1, col: d.range.start.character + 1,
                 severity: SEVERITY[d.severity] || 'info', message: d.message, source: d.source || '',
                 code: typeof d.code === 'object' ? String(d.code.value) : String(d.code ?? '') });
    }
  }
  return out;
}

async function openAt(file, line, col) {
  const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(file));
  const pos = new vscode.Position(Math.max(0, (line || 1) - 1), Math.max(0, (col || 1) - 1));
  await vscode.window.showTextDocument(doc, { selection: new vscode.Range(pos, pos), preview: false });
  return doc;
}

const handlers = {
  async info() {
    const ed = vscode.window.activeTextEditor;
    return { folders: folders(), version: vscode.version,
             active: ed ? { file: ed.document.uri.fsPath, line: ed.selection.active.line + 1,
                            dirty: ed.document.isDirty } : null,
             dirty: vscode.workspace.textDocuments.filter(d => d.isDirty).map(d => d.uri.fsPath) };
  },
  async open({ file, line, col }) {
    await openAt(file, line, col);
    return { opened: file, line: line || 1 };
  },
  async diagnostics({ file, wait }) {
    if (file) {       // show the file (without taking focus): language servers check what's open in an editor
      const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(file));
      await vscode.window.showTextDocument(doc, { preview: true, preserveFocus: true });
    }
    // language servers report a moment after a file opens: wait until something arrives (or the time is up)
    const end = Date.now() + Math.min(Number(wait) || 0, 15000);
    let found = diagList(file || '');
    while (!found.length && Date.now() < end) {
      await new Promise(r => setTimeout(r, 250));
      found = diagList(file || '');
    }
    return { problems: found, trusted: vscode.workspace.isTrusted };
  },
  async edit({ file, find, replace, start_line, end_line, text }) {
    if (!file || !insideWorkspace(file)) throw new Error('refused: file is outside the open workspace or protected');
    const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(file));
    const we = new vscode.WorkspaceEdit();
    if (typeof find === 'string' && find.length) {
      const body = doc.getText();
      const at = body.indexOf(find);
      if (at < 0) throw new Error('the text to replace was not found in the file');
      if (body.indexOf(find, at + 1) >= 0) throw new Error('the text to replace appears more than once; give more of it');
      we.replace(doc.uri, new vscode.Range(doc.positionAt(at), doc.positionAt(at + find.length)), replace ?? '');
    } else if (start_line) {
      const s = Math.max(0, start_line - 1);
      const e = Math.min(doc.lineCount - 1, Math.max(s, (end_line || start_line) - 1));
      we.replace(doc.uri, new vscode.Range(s, 0, e, doc.lineAt(e).text.length), text ?? '');
    } else {
      throw new Error('give find/replace or start_line/end_line/text');
    }
    if (!(await vscode.workspace.applyEdit(we))) throw new Error('VS Code refused the edit');
    await doc.save();
    await vscode.window.showTextDocument(doc, { preview: false });
    return { saved: file, lines: doc.lineCount };
  },
  async save_all() {
    return { saved: await vscode.workspace.saveAll(false) };
  },
  async terminal({ command, cwd }) {
    if (!vscode.workspace.isTrusted) throw new Error('refused: terminal commands are disabled in untrusted workspaces');
    let t = vscode.window.terminals.find(x => x.name === 'Junior');
    if (!t) t = vscode.window.createTerminal({ name: 'Junior', cwd: cwd || folders()[0] });
    t.show(true);
    t.sendText(command, true);
    return { sent: command };
  },
  async message({ text }) {
    vscode.window.showInformationMessage(`Junior: ${text}`);
    return { shown: true };
  },
};

function serve() {
  const token = crypto.randomBytes(24).toString('hex');
  serverToken = token;
  server = http.createServer((req, res) => {
    const reply = (code, obj) => {
      res.writeHead(code, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify(obj));
    };
    if (req.method !== 'POST' || !tokenMatches(req.headers['x-junior-token'], token)) return reply(403, { error: 'forbidden' });
    const name = (req.url || '/').replace(/^\//, '');
    const fn = handlers[name];
    if (!fn) return reply(404, { error: `unknown action ${name}` });
    let body = '';
    let aborted = false;
    req.on('data', c => {
      body += c;
      if (body.length > 5e6) { aborted = true; req.destroy(); }
    });
    req.on('end', async () => {
      if (aborted) return;
      try {
        reply(200, { ok: true, result: await fn(body ? JSON.parse(body) : {}) });
      } catch (e) {
        reply(200, { ok: false, error: String(e && e.message || e) });
      }
    });
  });
  server.listen(0, '127.0.0.1', () => {
    writeInfo(server.address().port, token);
    status.text = '$(radio-tower) Junior';
    status.tooltip = 'AAT Junior can work in this window';
    status.show();
  });
}

function activate(context) {
  status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 0);
  status.command = 'junior.status';
  context.subscriptions.push(status);
  context.subscriptions.push(vscode.commands.registerCommand('junior.status', () => {
    const addr = server && server.address();
    vscode.window.showInformationMessage(addr ? `Junior is connected (port ${addr.port}).`
                                              : 'Junior is not connected.');
  }));
  context.subscriptions.push(vscode.workspace.onDidChangeWorkspaceFolders(() => {
    const addr = server && server.address();
    if (addr && serverToken) writeInfo(addr.port, serverToken);
  }));
  serve();
}

function deactivate() {
  try { if (infoFile) fs.unlinkSync(infoFile); } catch (e) { /* already gone */ }
  if (server) server.close();
}

module.exports = { activate, deactivate };
