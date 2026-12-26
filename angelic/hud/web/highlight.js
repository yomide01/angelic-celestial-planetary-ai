// Syntax colours, line by line. Each line is read from the state the line before it ended in, so the editor only has to
// read again what changed and what is on screen. tokens(line, state, lang) -> [[class, text], ...], and the next state.
'use strict';
const Highlight = (() => {
  const words = (s) => new Set(s.split(' '));
  const NUM = String.raw`\b(?:0[xX][\da-fA-F_]+|0[bB][01_]+|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?)\w*`;
  const WORD = String.raw`[A-Za-z_$@\u00C0-\uFFFF][\w$\u00C0-\uFFFF]*`;
  const DQ = String.raw`"(?:\\.|[^"\\])*"?`, SQ = String.raw`'(?:\\.|[^'\\])*'?`;
  // a rule: [pattern, class, what to do next: '+x' go into x, '-' go back out, '=x' change to x]
  const cBlock = { cmt: [[String.raw`\*\/`, 'c', '-']] };
  const cLike = (extra = []) => ({ main: [[String.raw`\/\/.*`, 'c'], [String.raw`\/\*`, 'c', '+cmt'], ...extra, [DQ, 's'], [SQ, 's'], [NUM, 'n'], [WORD, 'w']], ...cBlock });
  const jsMain = [
    [String.raw`\/\/.*`, 'c'], [String.raw`\/\*`, 'c', '+cmt'], ['`', 's', '+tpl'], [DQ, 's'], [SQ, 's'],
    [String.raw`\/(?<=(?:^|[(,=:\[!&|?{};+\-*%~^>]|\b(?:return|typeof|case|in|of))\s*\/)(?![*\/])(?:\\.|\[(?:\\.|[^\]\\])*\]|[^\/\\\[])+\/[a-z]*`, 'x'],
    [String.raw`<\/?(?<=(?:^|[\s(>{?:&|,=])<\/?)[A-Za-z][\w.-]*(?=[\s\/>]|$)`, 't'], [NUM, 'n'], [WORD, 'w'],
  ];
  const js = {
    main: jsMain, ...cBlock,
    tpl: [[String.raw`\\.`, 'x'], ['`', 's', '-'], [String.raw`\$\{`, 'x', '+tplx']],
    tplx: [[String.raw`\{`, '', '+tplx'], [String.raw`\}`, 'x', '-'], ...jsMain],
  };
  const css = {
    main: [[String.raw`\/\*`, 'c', '+cmt'], [String.raw`\/\/(?<=^\s*\/\/).*`, 'c'], [DQ, 's'], [SQ, 's'], [String.raw`@[\w-]+`, 'k'], [String.raw`#[\da-fA-F]{3,8}\b(?=[^{]*(?:;|$))`, 'n'],
      [String.raw`--[\w-]+`, 'a'], [String.raw`[\w-]+(?=\s*:(?![\w:-]+[^;]*\{))`, 'a'], [String.raw`-?\b\d[\d.]*(?:%|[a-z]+)?`, 'n'],
      [String.raw`(?<=:[^;{]*)\b[a-zA-Z][\w-]*(?=\()`, 'f'], [String.raw`[.#&][A-Za-z_][\w-]*`, 'y'], [String.raw`!important\b`, 'k']],
    ...cBlock,
  };
  const attrs = [[DQ, 's'], [SQ, 's'], [String.raw`[@:\w-]+(?==)`, 'a']];
  const html = {
    main: [['<!--', 'c', '+hc'], [String.raw`<script\b`, 't', '+tsj'], [String.raw`<style\b`, 't', '+tss'], [String.raw`<![A-Za-z][^>]*>?`, 'c'],
      [String.raw`<\/?[A-Za-z][\w:.-]*`, 't', '+tag'], [String.raw`&#?\w+;`, 'n']],
    hc: [['-->', 'c', '-']], tag: [...attrs, [String.raw`\/?>`, 't', '-']],
    tsj: [...attrs, ['>', 't', '=sjs']], tss: [...attrs, ['>', 't', '=scss']],
    sjs: [[String.raw`<\/script\s*>?`, 't', '-'], ...jsMain], scss: [[String.raw`<\/style\s*>?`, 't', '-'], ...css.main],
    cmt: cBlock.cmt, tpl: js.tpl, tplx: js.tplx,
  };
  const py = {
    main: [['#.*', 'c'], [String.raw`(?:\b[rRbBfFuU]{1,2})?"""`, 's', '+d3'], [String.raw`(?:\b[rRbBfFuU]{1,2})?'''`, 's', '+s3'], [String.raw`(?:\b[rRbBfFuU]{1,2})?` + DQ, 's'],
      [String.raw`(?:\b[rRbBfFuU]{1,2})?` + SQ, 's'], [String.raw`@[\w.]+(?<=^\s*@[\w.]+)`, 'y'], [NUM, 'n'], [WORD, 'w']],
    d3: [[String.raw`\\.`, 'x'], ['"""', 's', '-']], s3: [[String.raw`\\.`, 'x'], ["'''", 's', '-']],
  };
  const hash = (extra = []) => ({ main: [[String.raw`#(?<=(?:^|\s)#).*`, 'c'], ...extra, [DQ, 's'], [SQ, 's'], [NUM, 'n'], [WORD, 'w']] });
  const LANGS = {
    python: { modes: py, name: 'Python', line: '#', k: words('and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield match case'), l: words('True False None self cls'), y: words('int str float bool list dict set tuple bytes object Exception ValueError TypeError KeyError OSError') },
    javascript: { modes: js, name: 'JavaScript', line: '//', k: words('async await break case catch class const continue debugger default delete do else export extends finally for from function get if import in instanceof let new of return set static super switch throw try typeof var void while with yield as'), l: words('true false null undefined this NaN Infinity') },
    typescript: { modes: js, name: 'TypeScript', line: '//', k: words('abstract any as async await break case catch class const continue declare default delete do else enum export extends finally for from function get if implements import in infer instanceof interface is keyof let namespace new of private protected public readonly return satisfies set static super switch throw try type typeof var void while yield'), l: words('true false null undefined this'), y: words('string number boolean unknown never object Promise Record Partial Array') },
    json: { modes: { main: [[String.raw`"(?:\\.|[^"\\])*"(?=\s*:)`, 'a'], [DQ, 's'], [String.raw`\/\/.*`, 'c'], ['-?' + NUM, 'n'], [WORD, 'w']] }, name: 'JSON', line: '//', k: words(''), l: words('true false null') },
    html: { modes: html, name: 'HTML', k: null, block: ['<!-- ', ' -->'] }, css: { modes: css, name: 'CSS', block: ['/* ', ' */'], k: words('') },
    sql: { modes: { main: [['--.*', 'c'], [String.raw`\/\*`, 'c', '+cmt'], [SQ, 's'], [DQ, 's'], [NUM, 'n'], [WORD, 'w']], ...cBlock }, name: 'SQL', line: '--', any: true, k: words('select from where insert into values update set delete create table drop alter add primary key foreign references not null unique default index on join left right inner outer full cross group by order having limit offset as and or in is like between union all distinct case when then else end exists if begin commit rollback view trigger with returning'), y: words('int integer text varchar char real float decimal numeric date timestamp boolean blob serial bigint') },
    java: { modes: cLike([['@\\w+', 'y']]), name: 'Java', line: '//', k: words('abstract assert break case catch class const continue default do else enum extends final finally for if implements import instanceof interface native new package private protected public return static super switch synchronized this throw throws try void volatile while var record'), l: words('true false null'), y: words('int long short byte char float double boolean String Object') },
    c: { modes: cLike([[String.raw`#\s*\w+(?<=^\s*#\s*\w+)`, 'k']]), name: 'C / C++', line: '//', k: words('auto break case catch class const constexpr continue default delete do else enum explicit extern for friend goto if inline namespace new noexcept operator override private protected public register return sizeof static struct switch template this throw try typedef typename union using virtual volatile while'), l: words('true false nullptr NULL'), y: words('int long short char float double bool void unsigned signed size_t string vector uint8_t uint32_t int32_t int64_t') },
    mql: { modes: cLike([[String.raw`#\s*\w+(?<=^\s*#\s*\w+)`, 'k']]), name: 'MQL', line: '//', k: words('input sinput extern break case class const continue default delete do else enum export for if new operator override private protected public return static struct switch template this typename union virtual void while'), l: words('true false NULL EMPTY_VALUE INVALID_HANDLE _Symbol _Period _Digits _Point'), y: words('int uint long ulong short ushort char uchar float double bool string datetime color MqlTradeRequest MqlTradeResult MqlTick MqlRates CTrade') },
    csharp: { modes: cLike([[String.raw`[$@]{1,2}"(?:""|\\.|[^"\\])*"?`, 's']]), name: 'C#', line: '//', k: words('abstract as async await base break case catch class const continue default delegate do else enum event explicit extern finally fixed for foreach get goto if implicit in interface internal is lock namespace new operator out override params private protected public readonly record ref return sealed set sizeof static struct switch throw try typeof using var virtual volatile where while yield'), l: words('true false null this'), y: words('int long short byte char float double decimal bool string object void Task List') },
    go: { modes: cLike([['`[^`]*`?', 's']]), name: 'Go', line: '//', k: words('break case chan const continue default defer else fallthrough for func go goto if import interface map package range return select struct switch type var'), l: words('true false nil iota'), y: words('int int64 string bool byte rune float64 error any uint') },
    rust: { modes: cLike([[String.raw`#!?\[[^\]]*\]`, 'y'], [String.raw`'\w+\b(?!')`, 'y']]), name: 'Rust', line: '//', k: words('as async await break const continue crate dyn else enum extern fn for if impl in let loop match mod move mut pub ref return static struct super trait type unsafe use where while'), l: words('true false self Self None Some Ok Err'), y: words('i32 i64 u8 u32 u64 usize f64 bool str String Vec Option Result') },
    php: { modes: { ...cLike([['#.*', 'c'], [String.raw`\$\w+`, 'a'], [String.raw`<\?php|\?>`, 'k']]) }, name: 'PHP', line: '//', k: words('abstract and as break case catch class const continue default do echo else elseif extends final finally for foreach function global if implements include instanceof interface isset namespace new or print private protected public require require_once return static switch throw trait try unset use var while'), l: words('true false null') },
    powershell: { modes: { main: [['<#', 'c', '+pc'], ['#.*', 'c'], [String.raw`"(?:${'`'}.|""|[^"${'`'}])*"?`, 's'], [String.raw`'(?:''|[^'])*'?`, 's'], [String.raw`\$(?:env:)?[\w?]+`, 'a'], [String.raw`(?<=\s)-[A-Za-z]\w*`, 'y'], [String.raw`\b[A-Z][A-Za-z]+-[A-Z]\w+`, 'f'], [NUM, 'n'], [WORD, 'w']], pc: [['#>', 'c', '-']] }, name: 'PowerShell', line: '#', any: true, k: words('begin break catch class continue do else elseif end exit filter finally for foreach function if in param process return switch throw trap try until while') },
    shell: { modes: hash([[String.raw`\$(?:\{[^}]*\}|\w+|[@#?*$!])`, 'a'], [String.raw`(?<=\s)--?[A-Za-z][\w-]*`, 'y']]), name: 'Shell', line: '#', k: words('case do done elif else esac exit export fi for function if in local return then until while') },
    batch: { modes: { main: [[String.raw`(?:^|(?<=^\s*@?))(?:rem\b|::).*`, 'c'], [DQ, 's'], [String.raw`%[^%\s]+%|%~?\w+`, 'a'], [WORD, 'w']] }, name: 'Batch', line: 'rem', any: true, k: words('call cd echo else exit for goto if in not pause set setlocal shift start do exist') },
    yaml: { modes: hash([[String.raw`[\w.\/-]+(?=:(?:\s|$))`, 'a'], [String.raw`^---.*`, 'k']]), name: 'YAML', line: '#', k: words(''), l: words('true false null yes no on off') },
    ini: { modes: hash([[String.raw`^\s*\[.*\]`, 'k'], [String.raw`^\s*;.*`, 'c'], [String.raw`^\s*[\w.-]+(?=\s*=)`, 'a']]), name: 'Settings', line: '#', k: words(''), l: words('true false') },
    markdown: { modes: { main: [[String.raw`^\s*(?:${'`'}{3,}|~~~).*`, 's', '+mf'], [String.raw`^#{1,6}\s.*`, 'k'], ['`[^`]+`', 's'], [String.raw`\*\*[^*]+\*\*`, 'y'], [String.raw`\[[^\]]*\]\([^)]*\)`, 'f'], [String.raw`^\s*(?:[-*+]|\d+\.)\s`, 'n'], [String.raw`^>.*`, 'c']], mf: [[String.raw`^\s*(?:${'`'}{3,}|~~~)\s*$`, 's', '-']] }, name: 'Markdown', block: ['<!-- ', ' -->'], k: words('') },
    text: { modes: { main: [] }, name: 'Plain text', k: words('') },
  };
  const EXT = { py: 'python', pyw: 'python', js: 'javascript', mjs: 'javascript', cjs: 'javascript', jsx: 'javascript', ts: 'typescript', tsx: 'typescript', json: 'json', webmanifest: 'json', html: 'html', htm: 'html', vue: 'html',
    svelte: 'html', svg: 'html', xml: 'html', css: 'css', scss: 'css', less: 'css', sql: 'sql', java: 'java', kt: 'java', c: 'c', h: 'c', cpp: 'c', hpp: 'c', cc: 'c', cs: 'csharp', go: 'go', rs: 'rust', php: 'php', ps1: 'powershell', psm1: 'powershell',
    sh: 'shell', bash: 'shell', bat: 'batch', cmd: 'batch', yml: 'yaml', yaml: 'yaml', toml: 'ini', ini: 'ini', cfg: 'ini', env: 'ini', conf: 'ini', gitignore: 'shell', dockerfile: 'shell', makefile: 'shell', md: 'markdown', mq5: 'mql', mq4: 'mql', mqh: 'mql' };
  const ALSO = { python3: 'python', node: 'javascript', console: 'shell', 'c++': 'c', 'c#': 'csharp', golang: 'go', rust: 'rust', pwsh: 'powershell', mql5: 'mql', mql4: 'mql', zsh: 'shell', jsonc: 'json', plaintext: 'text' };

  function languageOf(path) { const n = path.split('/').pop().toLowerCase(); return EXT[n.split('.').pop()] || (n.startsWith('.env') ? 'ini' : 'text'); }
  function languageNamed(name) { const n = (name || '').toLowerCase(); return LANGS[n] ? n : ALSO[n] || EXT[n] || 'text'; }

  function mode(lang, name) {
    const m = lang.modes[name];
    if (m && !m.re) { m.re = new RegExp(m.length ? m.map((r) => `(${r[0]})`).join('|') : '(?!)', lang.any ? 'gi' : 'g'); }
    return m;
  }
  const INSIDE = { cmt: 'c', hc: 'c', pc: 'c', tpl: 's', d3: 's', s3: 's', mf: 's' };     // the colour of the plain text in it

  // state: '' at the start of a file, else the modes it is inside, like 'main|tpl|tplx'
  function tokens(line, state, langName) {
    const lang = LANGS[langName] || LANGS.text, out = [];
    let st = state || 'main', name = st.slice(st.lastIndexOf('|') + 1), m = mode(lang, name), at = 0;
    const put = (c, t) => { const p = out[out.length - 1]; if (p && p[0] === c) p[1] += t; else out.push([c, t]); };
    if (line.length > 3000) return { list: [['', line]], state: st };
    for (;;) {
      m.re.lastIndex = at;
      const hit = m.re.exec(line);
      if (!hit) break;
      if (hit[0] === '') { if (at >= line.length) break; put(INSIDE[name] || '', line[at]); at++; continue; }
      if (hit.index > at) put(INSIDE[name] || '', line.slice(at, hit.index));
      let g = 1; while (hit[g] === undefined) g++;
      const rule = m[g - 1], end = hit.index + hit[0].length;
      let cls = rule[1];
      if (cls === 'w') {
        const w = lang.any ? hit[0].toLowerCase() : hit[0];
        cls = lang.k && lang.k.has(w) ? 'k' : lang.l && lang.l.has(w) ? 'l' : lang.y && lang.y.has(w) ? 'y' : line[end] === '(' ? 'f' : /^[A-Z][a-z]\w*$/.test(w) && !lang.any ? 'y' : '';
        if (!lang.k && LANGS.javascript.k.has(w)) cls = 'k';           // a script inside a web page
      }
      put(cls, hit[0]);
      at = end;
      if (rule[2]) {
        const to = rule[2];
        if (to === '-') st = st.includes('|') ? st.slice(0, st.lastIndexOf('|')) : 'main';
        else if (to[0] === '=') st = st.slice(0, st.lastIndexOf('|') + 1) + to.slice(1);
        else if (st.length < 200) st += '|' + to.slice(1);
        name = st.slice(st.lastIndexOf('|') + 1); m = mode(lang, name);
      }
    }
    if (at < line.length) put(INSIDE[name] || '', line.slice(at));
    return { list: out, state: st };
  }
  // a finished block (chat): one span per piece, as text
  function block(text, langName) {
    const f = document.createDocumentFragment();
    let st = '';
    text.split('\n').forEach((line, i) => {
      if (i) f.append('\n');
      const r = tokens(line, st, langName); st = r.state;
      for (const [c, t] of r.list) f.append(c ? el(`span.h${c}`, null, t) : t);
    });
    return f;
  }
  return { tokens, block, languageOf, languageNamed, info: (n) => LANGS[n] || LANGS.text };
})();
if (typeof module !== 'undefined') module.exports = Highlight;
