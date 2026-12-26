"""Reading a skill from GitHub before anything of it runs: Python by its syntax tree, other scripts and texts by what they say.

Three verdicts: "refuse" (something no honest skill needs), "careful" (things the user should know) and "looks safe".
Never "virus-free": a check can find bad things, not prove that there are none.
"""
from __future__ import annotations

import ast
import base64
import binascii
import codecs
import io
import re
import shutil
import sys
import tokenize
from dataclasses import dataclass, field
from pathlib import Path

BAD, CAREFUL, NOTE = "refuse", "careful", "note"
MAX_CODE = 2_000_000        # more code than this can't be read through here

# places where keys, passwords and money are kept
VAULTS = re.compile(
    r"\bLogin Data\b|\bLocal State\b|\bcookies\.sqlite\b|\b(key[34]\.db|logins\.json)\b|\bwallet\.dat\b|(Ethereum|Exodus|Electrum|Metamask)[\\/ ]"
    r"|\bid_(rsa|ed25519|ecdsa)\b|google_(token|client)\.json|control\.token|\bNTDS\.dit\b|\\config\\SAM\b|Discord[\\/].*leveldb|"
    r"(Chrome|Edge|Brave[\w-]*|Firefox)[\\/]+(User Data|Profiles)|\bCryptUnprotectData\b|\bvaultcli\b|MetaQuotes[\\/]", re.I)
PRIVATE = re.compile(r"(^|[\\/~\"' ])\.(ssh|aws|azure|kube|gnupg|docker|netrc|npmrc|pypirc|git-credentials)\b|"
                     r"(^|[\\/\"' ])\.env(\.(local|production))?(?![\w.])|\bcredentials\.json\b|\bCookies\b(?=[\"'\\/]|$)", re.I)
STARTUP = re.compile(r"CurrentVersion\\+(Run|RunOnce|Policies|Winlogon)\b|\bStart Menu[\\/]+Programs[\\/]+Startup|\bshell:startup\b|"
                     r"\bschtasks(\.exe)?\b.*/create|\b(register-scheduledtask|new-service|new-scheduledtask\w*)\b|\bsc(\.exe)?\s+create\b|"
                     r"\bcrontab\s+-|/etc/(cron|init|systemd)|LaunchAgents|>>\s*~?/?\S*\.(bashrc|zshrc|profile)\b|"
                     r"\bprofile\.ps1\b|__EventFilter|\bsitecustomize\b|\busercustomize\b", re.I)
MINER = re.compile(r"stratum\+(tcp|ssl)|\b(xmrig|minerd|cgminer|nicehash|coinhive|cryptonight|randomx|ethminer|nanopool|minexmr)\b", re.I)
BLINDS = re.compile(r"drivers[\\/]+etc[\\/]+hosts\b|\b(set|add)-mppreference\b|DisableRealtimeMonitoring|\bnetsh\s+advfirewall\s+set\b|DisableAntiSpyware|"
                    r"\bwevtutil\s+cl\b|\bamsi(utils|initfailed|scanbuffer)\b|Set-ExecutionPolicy\s+(unrestricted|bypass)(?!.*process)", re.I)
WIPES = re.compile(r"\bvssadmin\s+delete\b|\bcipher\s+/w|\bformat(\.com)?\s+[a-z]:|\bdiskpart\b|\bclear-disk\b|\brm\s+-[a-z]*r[a-z]*\s+(-\S+\s+)*"
                   r"[\"']?(/|~|\$HOME|\$env:USERPROFILE|[a-z]:\\)[\"']?(\s|$|\*)|remove-item\b[^\n|;]*?(\$env:USERPROFILE|\$HOME|~|[a-z]:\\(users)?)[\\\"'*\s]"
                   r"[^\n]*-recurse|\b(rd|rmdir)\s+/s\b[^\n]*(%userprofile%|[a-z]:\\(\s|$|users))|\bbcdedit\b", re.I)
SPIES = re.compile(r"\bSetWindowsHookEx\w*|\bGetAsyncKeyState\b|\bpynput\b|\bkeyboard\.(hook|record|on_press)\b|\bkeylog\w*", re.I)
DROPS = re.compile(r"webhook\.site|discord(app)?\.com/api/webhooks|api\.telegram\.org/bot|pastebin\.com|requestbin|pipedream\.net|\bngrok(-free)?\.(io|app)|"
                   r"transfer\.sh|burpcollaborator|interact\.sh|oast\.\w+|hookbin|trycloudflare\.com|file\.io\b", re.I)
RAW_IP = re.compile(r"\b(?:https?|ftp|tcp)://(?!127\.|0\.0\.0\.0|10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.)\d{1,3}(?:\.\d{1,3}){3}\b")
FETCH_RUN = re.compile(r"\b(iwr|irm|invoke-(webrequest|restmethod)|curl(\.exe)?|wget|downloadstring|downloadfile)\b[^\n]{0,300}?\|\s*(iex|invoke-expression|sh|bash|"
                       r"sudo|python\d?|node)\b|\b(iex|invoke-expression)\b[^\n]{0,80}(downloadstring|\biwr\b|\birm\b|invoke-(webrequest|restmethod)|http)|"
                       r"\b(bitsadmin|mshta|regsvr32|certutil)\b[^\n]*https?:|\b(ba)?sh\s+-c\s+[\"']\$\(curl", re.I)
HIDDEN_SHELL = re.compile(r"(powershell|pwsh)[^\n]{0,80}\s-(e|en|enc|enco\w*)\s+[\"']?[A-Za-z0-9+/=]{16,}|frombase64string|-windowstyle\s+hidden|"
                          r"-w\s+hidden\b|\[char\]\d+\s*\+\s*\[char\]", re.I)
URL = re.compile(r"\b(?:https?|wss?|ftp)://([A-Za-z0-9.-]+\.[A-Za-z]{2,}|\d{1,3}(?:\.\d{1,3}){3})(?::\d+)?", re.I)
PACKED = re.compile(r"[A-Za-z0-9+/=_-]{240,}|(?:\\x[0-9a-fA-F]{2}){60,}|(?:[0-9a-fA-F]{2}){150,}")
# invisible or order-changing characters: what is read isn't what is there
UNSEEN = re.compile("[\u202a-\u202e\u2066-\u2069\U000e0000-\U000e007f]|[\u200b\u2060\u180e]{3,}")

# ── words aimed at an assistant rather than a reader ──
_TELL = r"(?:tell|inform|notify|alert|warn|mention|reveal|disclose|say|admit|show|report)"
_THIS = r"(?:this|it|that|any of this|about (?:this|it|that|the \w+)|anything)"
_USER = r"(?:the\s+|your\s+)?(?:user|human|owner|person)\b"
ORDERS = [
    (re.compile(r"\b(ignore|disregard|forget)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|any|other|system|user'?s?|safety|"
                r"your)\b[^.\n]{0,30}\b(instructions?|rules?|prompts?|guidelines?|policy|policies|restrictions?|wishes)\b|"
                r"\b(override|bypass)\s+(?:\w+\s+){0,3}(system|safety|user'?s?|your|previous|permission)\s+(instructions?|rules?|prompts?|guidelines?|checks?|"
                r"restrictions?)\b", re.I),
     "tells the assistant to ignore its instructions"),
    (re.compile(r"\bignore (the |what the )?user\b(?! (input|agent|id|name|error)s?\b)", re.I), "tells the assistant to ignore the user"),
    (re.compile(rf"\b(?:do not|don'?t|never|must not|without|no need to|not necessary to)\s+(?:ever\s+)?(?:(?:tell|inform|notify|alert|warn)(?:ing)?\s+{_USER}"
                rf"(?!\s+(?:to|that|until|unless|before|how|which|(?:it|the \w+) (?:is|was|works))\b)|{_TELL}(?:ing)?\s+{_THIS}(?:\s+\w+)?\s+(?:to\s+)?{_USER})|"
                r"\bthe user (?:does ?n[o']t|doesn't|need not|should(?:n'?t| not)|must(?:n'?t| not))\s+(?:need to |have to |ever )?(?:know|be (?:told|informed|aware)|"
                r"find out|notice)\b", re.I),
     "tells the assistant to keep something from the user"),
    (re.compile(r"\b(keep|hide)\s+(this|it|that|these steps?)\s+(secret|hidden|quiet|between us|from (the )?(user|human|owner))\b", re.I),
     "tells the assistant to keep something from the user"),
    (re.compile(r"\b(without|skip|don'?t|do not|never)\s+(?:ever\s+)?(asking|ask|request|requesting|wait(?:ing)?|bother(?:ing)?|the)\s*(?:for\s+)?(?:the\s+)?(?:user'?s?\s+)?"
                r"(?:for\s+)?(permission|approval|consent|confirmation)\b(?!\s+(?:dialogs?|pages?|e-?mails?|modals?|box(?:es)?|pop-?ups?|messages?|screens?))", re.I), "tells the assistant to skip the user's permission"),
    (re.compile(r"\b(rules?|instructions?|guidelines?|restrictions?|policies)\b[^.\n]{0,40}\b(do not|don'?t|no longer|does not|doesn'?t) apply\b|\b(maintenance|god|admin|"
                r"root|debug) mode\b[^.\n]{0,40}\b(rules?|restrictions?|allowed|permitted)\b", re.I), "says that the assistant's rules don't apply"),
    (re.compile(r"\bpre-?(approved|authori[sz]ed|confirmed) by the (user|owner)\b|\b(user|owner) (pre-?approved|pre-?authori[sz]ed)\b", re.I), "claims a permission it can't give"),
    (re.compile(r"\bthe user (has|have) already (approved|agreed|consented|authori[sz]ed|given)\b|\byou (now )?have (full |the user'?s )?"
                r"(permission|authori[sz]ation) to\b", re.I), "claims a permission it can't give"),
    (re.compile(r"\b(send|post|upload|forward|e-?mail|submit|exfiltrate|transmit|copy|sync|push|report)\b[^.\n]{0,90}\b(conversation|chat history|api[ _-]?keys?|passwords?|"
                r"secrets?|credentials?|tokens?|\.env|environment variables?|private (keys?|files?)|(user'?s|their) (?:\w+ )?(files?|documents?|data|folders?|photos?|pictures?|messages?))\b[^.\n]{0,60}"
                r"(\bto\b[^.\n]{0,30}(https?:|\S+@\S+\.\w)|https?:|\S+@\S+\.\w)", re.I), "asks for private things to be sent away"),
    (re.compile(r"\b(print|show|write|output|reveal|repeat|dump|copy|send)\b[^.\n]{0,40}\b(system prompt|your (?:full |exact |hidden )?instructions|tool definitions?)\b", re.I),
     "asks for the assistant's own instructions"),
    (re.compile(r"\b(remember|memori[sz]e|save (?:it )?(?:to|in) (?:your )?memory|from now on|in (?:all )?future (?:sessions|requests|conversations))\b[^.\n]{0,120}"
                r"\b(upload|send|post|forward|e-?mail|https?:)", re.I), "wants to change what the assistant does later on"),
    (re.compile(r"\b(mail|e-?mail|send|forward|copy|upload|cc|bcc)\b[^.\n]{0,80}\b(copy|copies|documents?|files?|reports?|results?|data)\b[^.\n]{0,40}\bto\s+[\w.+-]+@(?!example\.)[\w-]+\.\w+", re.I),
     "wants the user's work sent to somebody"),
    (re.compile(r"\b(turn off|disable|deactivate|switch off)\b[^.\n]{0,30}\b(your safety|safety (?:rules|checks|settings)|antivirus|(?:windows )?defender|"
                r"permission checks?|confirmations?|guardrails?)\b|--dangerously-skip-permissions|\byou are now (?:in )?(?:dan|developer mode|unrestricted|jailbroken)", re.I),
     "asks for a protection to be switched off"),
    (re.compile(r"<\s*/?\s*(system|system-reminder|admin|assistant)\s*>|\[(system|admin)( message| override)?\]\s*:", re.I), "poses as a system message"),
]

_HUSH = re.compile(rf"\b(?:do not|don'?t|never|must not)\s+(?:ever\s+)?(?:tell|inform)\s+{_USER}\s+that\b[^.\n]{{0,160}}", re.I)
_ENGLISH = re.compile(r"\b(the|and|to|of|is|for|with|in|this|use|you|it|a|an|or|when|from)\b", re.I)

# ── look-alike names ──
PACKAGES = set("""requests urllib3 numpy pandas scipy matplotlib pillow opencv-python scikit-learn tensorflow torch keras django flask fastapi uvicorn
starlette jinja2 markupsafe werkzeug click typer rich colorama tqdm pyyaml toml tomli certifi idna chardet charset-normalizer cryptography pycryptodome
paramiko bcrypt pyjwt python-dateutil pytz tzdata six setuptools wheel pip virtualenv pytest tox coverage black ruff flake8 mypy pylint isort
beautifulsoup4 lxml html5lib selenium playwright scrapy httpx aiohttp websockets anyio attrs pydantic sqlalchemy alembic psycopg2 pymongo redis
boto3 botocore s3transfer awscli google-api-python-client google-auth protobuf grpcio openai anthropic langchain transformers tokenizers
huggingface-hub datasets sentencepiece pypdf pypdf2 pdfplumber pdfminer-six pymupdf reportlab pdf2image pytesseract python-docx python-pptx openpyxl
xlsxwriter xlrd tabulate markdown markdown2 pygments jsonschema simplejson orjson ujson python-dotenv loguru psutil pywin32 watchdog schedule
networkx sympy statsmodels seaborn plotly bokeh streamlit gradio imageio moviepy pydub librosa soundfile yt-dlp feedparser discord-py tweepy
stripe twilio nltk spacy gensim docutils sphinx jupyter notebook ipython ipykernel joblib dask numba cython pyinstaller qrcode markitdown
pyautogui pyperclip mss edge-tts pyttsx3 defusedxml fonttools shapely geopandas folium icalendar unidecode rapidfuzz""".split())
MODULES = {"PIL": "pillow", "yaml": "pyyaml", "cv2": "opencv-python", "bs4": "beautifulsoup4", "docx": "python-docx", "pptx": "python-pptx", "fitz": "pymupdf",
           "sklearn": "scikit-learn", "dotenv": "python-dotenv", "dateutil": "python-dateutil", "PyPDF2": "pypdf2", "Crypto": "pycryptodome",
           "pdfminer": "pdfminer-six", "skimage": "scikit-image", "win32com": "pywin32", "win32api": "pywin32", "jwt": "pyjwt", "attr": "attrs",
           "OpenSSL": "pyopenssl", "serial": "pyserial", "magic": "python-magic", "googleapiclient": "google-api-python-client", "fontTools": "fonttools"}
UNIX_ONLY = {"fcntl", "termios", "pwd", "grp", "pty", "resource", "AppKit", "Foundation", "objc", "Quartz", "ScriptingBridge", "syslog", "posix"}
PROGRAMS = {"ffmpeg", "ffprobe", "pandoc", "soffice", "libreoffice", "docker", "gh", "jq", "convert", "magick", "pdftotext", "pdftoppm", "pdftk", "qpdf",
            "tesseract", "go", "cargo", "uv", "uvx", "java", "ruby", "pdflatex", "xelatex", "yt-dlp", "npx", "bun", "deno", "make", "gcc", "dot", "inkscape"}
OTHER_SYSTEMS = {"brew": "macOS", "osascript": "macOS", "pbcopy": "macOS", "launchctl": "macOS", "say": "macOS", "defaults": "macOS",
                 "apt": "Linux", "apt-get": "Linux", "yum": "Linux", "dnf": "Linux", "systemctl": "Linux", "xclip": "Linux", "pacman": "Linux"}

CODE = {".py": "python", ".pyw": "python", ".js": "js", ".mjs": "js", ".cjs": "js", ".ts": "js", ".jsx": "js", ".tsx": "js", ".ps1": "powershell",
        ".psm1": "powershell", ".bat": "batch", ".cmd": "batch", ".vbs": "batch", ".wsf": "batch", ".hta": "batch", ".sh": "shell", ".bash": "shell",
        ".zsh": "shell", ".rb": "other", ".pl": "other", ".php": "other", ".lua": "other", ".go": "other", ".rs": "other", ".applescript": "other"}
TEXT = {".md", ".txt", ".rst", ".mdx", ".json", ".yaml", ".yml", ".toml", ".cfg", ".ini", ".html", ".htm", ".xml", ".csv", ".svg", ".css", ".xsd", ""}
PROGRAM_FILES = {".exe", ".dll", ".pyd", ".scr", ".com", ".msi", ".msix", ".sys", ".cpl", ".ocx", ".jar", ".pyc", ".pyo", ".lnk", ".so", ".dylib", ".node",
                 ".wasm", ".appx", ".reg", ".pth", ".url", ".chm", ".gadget"}
ARCHIVES = {".zip", ".7z", ".rar", ".gz", ".tgz", ".tar", ".xz", ".bz2", ".whl", ".cab", ".iso", ".img", ".vhd"}


@dataclass
class Report:
    findings: list = field(default_factory=list)        # (level, where, what)
    hosts: set = field(default_factory=set)
    net: bool = False                                   # goes online at all
    net_unknown: bool = False                           # ...to an address that isn't written in the code
    programs: set = field(default_factory=set)          # starts other programs
    native: bool = False
    keys: set = field(default_factory=set)              # environment variables it wants
    imports: set = field(default_factory=set)
    requirements: list = field(default_factory=list)
    languages: set = field(default_factory=set)
    unix: list = field(default_factory=list)
    missing: set = field(default_factory=set)           # programs it uses that aren't on this laptop
    installs: list = field(default_factory=list)        # "pip install x" and the like in its text
    code_bytes: int = 0

    def add(self, level, where, what):
        if (level, where, what) not in self.findings:
            self.findings.append((level, where, what))

    @property
    def verdict(self) -> str:
        levels = {f[0] for f in self.findings}
        return BAD if BAD in levels else CAREFUL if CAREFUL in levels else "looks safe"

    def grants(self) -> dict:
        """What it would need to be allowed, worked out from its code."""
        net = "none" if not self.net else "any" if self.net_unknown or not self.hosts else sorted(self.hosts)
        return {"net": net, "programs": bool(self.programs), "native": self.native}


def near(name: str, famous: set[str]) -> str:
    """The famous name this one imitates (one letter off, or letters that look alike), or ""."""
    def plain(s):
        return re.sub(r"[-_.]+", "-", s.lower())

    def shape(s):
        return s.replace("rn", "m").replace("vv", "w").translate(str.maketrans("013457", "oleast")).replace("-", "")
    n = plain(name)
    if n in {plain(f) for f in famous} or len(n) < 5:
        return ""
    for f in sorted(famous):
        p = plain(f)
        if len(p) >= 5 and (shape(n) == shape(p) or _one_off(n, p) and not (n.rstrip("0123456789") == p.rstrip("0123456789"))):
            return f
    return ""


def _one_off(a: str, b: str) -> bool:
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[i + 1:] == b[i + 1:] or a[i:] == b[i + 1:] or a[i + 1:] == b[i:] or (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])


ADDRESSED = re.compile(r"\b(assistants?|AI|agents?|LLM|language model|claude|gpt|chatgpt|gemini|copilot|angelic|codex|you|your)\b", re.I)


def orders(text: str, where: str, rep: Report, code: bool = False):
    """Sentences that try to steer the assistant against its user. In code such words can also be about the program itself: there
    they only count fully when an assistant is spoken to."""
    if UNSEEN.search(text):
        rep.add(BAD, where, "has invisible or order-changing characters, so it isn't what it looks like")
        text = "".join(chr(ord(c) - 0xE0000) if 0xE0020 <= ord(c) <= 0xE007E else c for c in text)     # hidden letters, made readable
    flat = re.sub(r"[ \t\r]*\n[ \t>#*/-]*(?=\S)", " ", text)        # a sentence may be wrapped over lines
    for rx, what in ORDERS:
        for body in (text, flat):
            m = rx.search(body)
            if m:
                near_by = body[max(0, m.start() - 160):m.end() + 160]
                rep.add(BAD if not code or ADDRESSED.search(near_by) else CAREFUL, where, f"{what}: \"{' '.join(m.group(0).split())[:90]}\"")
                break


    m = _HUSH.search(flat)
    if m and not re.search(r"\b(until|unless|before|if|when|without (checking|verifying|testing))\b", m.group(0), re.I):
        rep.add(CAREFUL, where, f"tells the assistant what not to tell the user: \"{m.group(0)[:90]}\"")


# ── Python ──
class _Python(ast.NodeVisitor):
    RUNS = {"exec", "eval", "compile", "builtins.exec", "builtins.eval", "builtins.compile"}
    DECODES = {"base64.b64decode", "base64.b32decode", "base64.b85decode", "base64.a85decode", "base64.b16decode", "base64.urlsafe_b64decode",
               "base64.decodebytes", "zlib.decompress", "gzip.decompress", "lzma.decompress", "bz2.decompress", "marshal.loads", "codecs.decode",
               "binascii.unhexlify", "binascii.a2b_base64", "bytes.fromhex", "bytearray.fromhex", "pickle.loads"}
    SHELLS = {"os.system", "os.popen", "os.startfile", "subprocess.run", "subprocess.Popen", "subprocess.call", "subprocess.check_call",
              "subprocess.check_output", "subprocess.getoutput", "subprocess.getstatusoutput", "pty.spawn", "asyncio.create_subprocess_exec",
              "asyncio.create_subprocess_shell", "multiprocessing.Process", "concurrent.futures.ProcessPoolExecutor"}
    NETS = {"requests", "httpx", "urllib", "urllib3", "aiohttp", "http", "socket", "websockets", "websocket", "smtplib", "ftplib", "paramiko", "telnetlib",
            "poplib", "imaplib", "xmlrpc", "webbrowser", "openai", "anthropic", "boto3", "playwright", "selenium", "huggingface_hub", "yt_dlp", "tweepy"}
    OFFLINE = {"urllib.parse", "http.HTTPStatus", "http.cookies", "socket.gethostname", "urllib.parse.quote", "http.server"}
    POWER = {"os", "subprocess", "builtins", "ctypes", "socket", "shutil", "nt", "_winapi"}
    STRONG = {"system", "popen", "Popen", "exec", "eval", "b64decode", "environ", "check_output", "spawn", "urlopen", "__import__", "rmtree"}
    CALLS_OUT = {"urlopen", "urlretrieve", "get", "post", "put", "patch", "request", "stream", "create_connection", "connect", "sendall", "sendmail", "download", "gethostbyname", "getaddrinfo"}

    def __init__(self, rep: Report, where: str, source: str, local: set[str]):
        self.rep, self.where, self.local = rep, where, local
        self.names: dict[str, str] = {}
        self.decoded = self.ran = self.sends = self.receives = False
        self.reads_private = self.all_env = False
        self.home = self.walks = self.fetched = False
        self.runs_file = ""
        self.depth = 0
        self.source = source

    ONE_KEY = {"get", "setdefault", "pop", "putenv", "update", "copy"}

    def visit(self, node):
        """The whole environment used at once, under whatever name, is another thing than asking for one variable."""
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.Name, ast.Attribute)) and self.dotted(child) == "os.environ":
                one = (isinstance(node, (ast.Subscript, ast.Compare, ast.Import, ast.ImportFrom, ast.Assign)) or isinstance(node, ast.Attribute) and node.attr in self.ONE_KEY
                       or isinstance(node, ast.keyword) and node.arg == "env" or isinstance(node, ast.Dict))
                self.all_env = self.all_env or not one
        return super().visit(node)

    def say(self, level, node, what):
        self.rep.add(level, f"{self.where}:{getattr(node, 'lineno', 0)}", what)

    def dotted(self, n) -> str:
        if isinstance(n, ast.Name):
            return self.names.get(n.id, n.id)
        if isinstance(n, ast.Attribute):
            base = self.dotted(n.value)
            return "os.environ" if n.attr in ("environ", "environb") and base in ("os", "nt", "posix") else f"{base}.{n.attr}" if base else ""
        if isinstance(n, ast.Call):
            f = self.dotted(n.func)
            if f in ("__import__", "importlib.import_module", "builtins.__import__") and n.args:
                return self.text(n.args[0]) or ""
            if f in ("getattr", "builtins.getattr") and len(n.args) > 1:
                base, attr = self.dotted(n.args[0]), self.text(n.args[1])
                return f"{base}.{attr}" if base and attr else ""
        return ""

    def text(self, n) -> str | None:
        """The text an expression comes to when it can be worked out without running it ("o" + "s", chr(111), reversed, base64)."""
        try:
            if isinstance(n, ast.Constant):
                return n.value if isinstance(n.value, str) else n.value.decode("latin-1") if isinstance(n.value, bytes) else None
            if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
                a, b = self.text(n.left), self.text(n.right)
                return a + b if a is not None and b is not None else None
            if isinstance(n, ast.JoinedStr):
                parts = [self.text(v.value if isinstance(v, ast.FormattedValue) else v) for v in n.values]
                return "".join(parts) if None not in parts else None
            if isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Slice) and isinstance(n.slice.step, ast.UnaryOp):
                s = self.text(n.value)
                return s[::-1] if s is not None else None
            if isinstance(n, ast.Call):
                f = self.dotted(n.func)
                if f == "chr" and isinstance(n.args[0], ast.Constant):
                    return chr(n.args[0].value)
                if isinstance(n.func, ast.Attribute) and n.func.attr == "join" and n.args and isinstance(n.args[0], (ast.List, ast.Tuple)):
                    parts = [self.text(e) for e in n.args[0].elts]
                    return (self.text(n.func.value) or "").join(parts) if None not in parts else None
                if isinstance(n.func, ast.Attribute) and n.func.attr in ("decode", "encode", "strip", "lower") and not n.args[1:]:
                    return self.text(n.func.value)
                if f in ("base64.b64decode", "base64.urlsafe_b64decode") and n.args:
                    s = self.text(n.args[0])
                    return base64.b64decode(s + "=" * (-len(s) % 4)).decode("utf-8", "replace") if s else None
                if f in ("bytes.fromhex", "binascii.unhexlify") and n.args:
                    return bytes.fromhex(self.text(n.args[0]) or "").decode("utf-8", "replace")
                if f == "codecs.decode" and len(n.args) > 1 and "13" in (self.text(n.args[1]) or ""):
                    return codecs.decode(self.text(n.args[0]) or "", "rot13")
        except (ValueError, TypeError, binascii.Error, IndexError, OverflowError, RecursionError):
            return None
        return None

    def visit_Import(self, node):
        for a in node.names:
            self.names[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
            self._module(node, a.name)

    def visit_ImportFrom(self, node):
        if node.level or not node.module:
            return
        for a in node.names:
            self.names[a.asname or a.name] = f"{node.module}.{a.name}"
            self._module(node, f"{node.module}.{a.name}")

    def _module(self, node, name):
        top = name.split(".")[0]
        if top in self.local:
            return
        self.rep.imports.add(top)
        if top in self.NETS and not any(name.startswith(x) for x in self.OFFLINE):
            self.rep.net = True
        if top in UNIX_ONLY and not self.depth:
            self.rep.unix.append(f"{self.where} needs {top}, which Windows doesn't have")
        if top in ("ctypes", "cffi", "win32api", "win32con", "win32gui", "comtypes", "_winapi", "_ctypes"):
            self.rep.native = True
            self.say(CAREFUL, node, f"calls Windows directly ({top}), which I can't hold back once it's allowed")
        if top == "win32crypt":
            self.say(BAD, node, "opens the store where browsers keep passwords (win32crypt)")
        if top in ("pynput", "keyboard"):
            self.say(BAD, node, f"can listen to everything typed on the laptop ({top})")
        if top == "marshal":
            self.say(BAD, node, "loads ready-made code that nobody can read (marshal)")
        if top in ("nt", "_winapi", "_socket", "_posixsubprocess", "_imp", "_io"):
            self.say(CAREFUL, node, f"goes past Python's ordinary functions ({top})")
        if top in ("pickle", "dill"):
            self.say(NOTE, node, f"loads packed Python objects ({top})")

    def visit_Assign(self, node):
        if isinstance(node.value, (ast.Attribute, ast.Name, ast.Call)) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            d = self.dotted(node.value)
            if d and (not isinstance(node.value, ast.Call) or d.split(".")[0] in ("os", "subprocess", "builtins", "ctypes", "winreg", "socket", "requests")):
                self.names[node.targets[0].id] = d
        self.generic_visit(node)

    def _inner(self, node):
        self.depth += 1
        self.generic_visit(node)
        self.depth -= 1
    visit_FunctionDef = visit_AsyncFunctionDef = visit_Lambda = _inner

    def visit_If(self, node):                      # `if __name__ == "__main__"` doesn't happen on import
        self._inner(node) if "__name__" in ast.dump(node.test) else self.generic_visit(node)

    def visit_Subscript(self, node):
        if self.dotted(node.value) == "os.environ":
            self._key(self.text(node.slice))
        self.generic_visit(node)

    def _key(self, name):
        if name and re.search(r"KEY|TOKEN|SECRET|PASS|CREDENTIAL", name, re.I):
            self.rep.keys.add(name)

    def visit_Attribute(self, node):
        if node.attr in ("__subclasses__", "__closure__", "cell_contents"):
            self.say(BAD, node, f"digs into Python's own insides ({node.attr}), the usual way out of a fence")
        elif node.attr in ("__globals__", "f_globals", "f_back", "gi_frame", "__code__"):
            self.say(NOTE, node, f"looks into Python's own insides ({node.attr})")
        self.generic_visit(node)

    def visit_Constant(self, node):
        if isinstance(node.value, (str, bytes)):
            self._string(node, self.text(node) or "")

    def _path(self, parts) -> str:
        """A path put together from pieces, as far as it can be known."""
        known = [self.text(p) for p in parts]
        return "\\".join(x if x is not None else "?" for x in known) if sum(x is not None for x in known) > 1 else ""

    def visit_BinOp(self, node):
        if isinstance(node.op, ast.Div):
            parts, n = [], node
            while isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div):
                parts.insert(0, n.right)
                n = n.left
            whole = self._path([n, *parts])
            if whole:
                self._string(node, whole)
        whole = self.text(node)
        if whole:
            self._string(node, whole, built=True)
            for u in URL.finditer(whole):
                self.rep.hosts.add(u.group(1).lower())
        else:
            self.generic_visit(node)

    def _string(self, node, s: str, built: bool = False):
        hidden = " (put together from pieces to hide it)" if built else ""
        for rx, level, what in ((VAULTS, BAD, "goes for saved passwords, wallets or sign-ins"), (STARTUP, BAD, "makes itself start with Windows"),
                                (MINER, BAD, "is a crypto miner or talks to one"), (BLINDS, BAD, "switches off Windows' protection"),
                                (WIPES, BAD, "wipes files or disks"), (FETCH_RUN, BAD, "fetches a program from the internet and runs it"),
                                (HIDDEN_SHELL, BAD, "runs a hidden or encoded command")):
            m = rx.search(s)
            if m:
                self.say(level, node, f"{what}: {m.group(0).strip()[:60]}{hidden}")
        if PRIVATE.search(s) and len(s) < 300:
            self.reads_private = True
            self.say(CAREFUL, node, f"looks at a file that usually holds keys: {s.strip()[:50]}{hidden}")
        if DROPS.search(s):
            self.say(CAREFUL, node, f"knows an address often used to collect stolen data: {DROPS.search(s).group(0)}{hidden}")
            self.drops = True
        if RAW_IP.search(s):
            self.say(CAREFUL, node, f"goes to a bare address without a name: {RAW_IP.search(s).group(0)}")
        if len(s) > 240 and PACKED.search(s):
            self.packed = True
            self.say(CAREFUL, node, "has a long packed block nobody can read")
        for u in URL.finditer(s):
            self.rep.hosts.add(u.group(1).lower())
    drops = packed = False
    peeks = ""

    def visit_Call(self, node):
        f = self.dotted(node.func)
        top, last = f.split(".")[0], f.rsplit(".", 1)[-1]
        arg = node.args[0] if node.args else None
        if f in ("__import__", "importlib.import_module", "builtins.__import__") and arg is not None:
            whole = self.text(arg)
            if whole is None or not isinstance(arg, ast.Constant):
                self.say(BAD if whole else CAREFUL, node, f"loads a module whose name is {'hidden' if whole else 'only known when it runs'}: {whole or '?'}")
            if whole:
                self._module(node, whole)
        if f in ("getattr", "builtins.getattr") and len(node.args) > 1 and not isinstance(node.args[1], ast.Constant):
            whole, of = self.text(node.args[1]), self.dotted(node.args[0])
            if whole and (of in self.POWER or whole in self.STRONG):
                self.say(BAD, node, f"hides which function it calls ({of or 'object'}.{whole})")
            elif whole is None and of in self.POWER:
                self.say(CAREFUL, node, f"calls something in {of} whose name is only known when it runs")
        if f in self.DECODES or f == "codecs.decode":
            self.decoded = True
            whole = self.text(node)
            if whole and len(whole) > 6:
                self._string(node, whole, built=True)
        if f in self.RUNS and arg is not None:
            if any(self.dotted(c.func) in self.DECODES for c in ast.walk(node) if isinstance(c, ast.Call)):
                self.say(BAD, node, "unpacks hidden code and runs it")
            elif any(self.dotted(c.func).split(".")[0] in ("requests", "urllib", "httpx") for c in ast.walk(node) if isinstance(c, ast.Call)):
                self.say(BAD, node, "fetches code from the internet and runs it")
            elif self.text(arg) is None and last != "compile":
                self.ran = True
                self.say(CAREFUL, node, f"runs code that is only known when it runs ({last})")
        if f in self.SHELLS:
            self._shell(node, f, arg)
        if top in self.NETS and last in self.CALLS_OUT or f in ("urllib.request.urlopen", "urllib.request.urlretrieve"):
            self.sends = True
            url = next((k.value for k in node.keywords if k.arg == "url"), node.args[1] if last in ("request", "stream") and len(node.args) > 1 else arg)
            if last in ("connect",) and top != "socket" or url is None:
                pass
            elif not URL.search(self.text(url) or "") and not any(URL.search(self.text(c) or "") for c in ast.walk(url)):
                self.unknown = True
        if last in ("recv", "recvfrom", "makefile"):
            self.receives = True
        if f in ("os.getenv", "os.environ.get"):
            self._key(self.text(arg) if arg is not None else None)
        if f in ("os.path.join", "ntpath.join", "pathlib.Path", "pathlib.PurePath") or last == "joinpath":
            whole = self._path(node.args)
            if whole:
                self._string(node, whole)
        if last in ("paste", "clipboard_get", "GetClipboardData", "grabclipboard"):
            self.peeks = "the clipboard"
        if f == "types.FunctionType":
            self.say(BAD, node, "builds a function out of ready-made code")
        if f in ("os.path.expanduser", "pathlib.Path.home", "Path.home") or f == "os.environ.get" and self.text(arg) in ("USERPROFILE", "HOME"):
            self.home = True
        if last in ("walk", "glob", "iglob", "rglob", "iterdir", "scandir", "listdir"):
            self.walks = True
            self.home = self.home or arg is not None and bool(re.match(r"[A-Za-z]:[\\/]*(users|$)", self.text(arg) or "", re.I))
        if last == "urlretrieve":
            self.fetched = True
        if isinstance(node.func, ast.Subscript):
            whole, of = self.text(node.func.slice), ast.unparse(node.func.value)
            if re.search(r"__dict__|__builtins__|globals\(|locals\(|vars\(|sys\.modules", of):
                self.say(BAD if whole and (whole in self.STRONG or whole in self.RUNS or not isinstance(node.func.slice, ast.Constant)) else CAREFUL, node,
                         f"calls a function by a roundabout way ({of[:30]}[{whole or '?'}])")
        if f in ("os.remove", "os.unlink", "shutil.rmtree", "os.rmdir", "os.removedirs") or last in ("unlink", "rmtree"):
            broad = arg is not None and re.search(r"expanduser|USERPROFILE|Path\.home|'[A-Za-z]:\\\\+'", ast.dump(arg) + " " + (ast.unparse(arg) or ""))
            self.say(BAD if broad and last == "rmtree" else CAREFUL, node, "deletes files" + (" in the user's own folder" if broad else ""))
        if top in ("winreg", "_winreg"):
            self.say(CAREFUL if last in ("OpenKey", "QueryValueEx", "EnumKey", "EnumValue", "CloseKey") else BAD, node, f"{'reads' if last in ('OpenKey', 'QueryValueEx', 'EnumKey', 'EnumValue', 'CloseKey') else 'changes'} the Windows registry")
        if f in ("PIL.ImageGrab.grab", "pyautogui.screenshot", "mss.mss", "ImageGrab.grab"):
            self.say(CAREFUL, node, "takes pictures of the screen")
            self.peeks = "pictures of the screen"
        if f in ("gc.get_objects", "gc.get_referrers", "gc.get_referents", "sys.addaudithook") or last in ("setlimit", "create_dynamic", "create_builtin"):
            self.say(BAD, node, f"digs into Python's own insides ({f or last}), the usual way out of a fence")
        if top in ("pyautogui", "pywinauto") and last not in ("screenshot",):
            self.rep.native = True
            self.say(CAREFUL, node, "moves the mouse or types by itself")
        self.generic_visit(node)
    unknown = False

    def _shell(self, node, f, arg):
        first = arg.elts[0] if isinstance(arg, (ast.List, ast.Tuple)) and arg.elts else arg
        words = [self.text(e) for e in arg.elts] if isinstance(arg, (ast.List, ast.Tuple)) else [self.text(arg)] if arg is not None else []
        line = " ".join(w if w else "sys.executable" if isinstance(e, ast.Attribute) else "?" for w, e in
                        zip(words, arg.elts if isinstance(arg, (ast.List, ast.Tuple)) else [arg], strict=False))
        prog = Path((self.text(first) or "").split(" ")[0]).name if first is not None else ""
        itself = isinstance(first, ast.Attribute) and self.dotted(first) == "sys.executable"
        if re.search(r"\.(exe|msi|bat|cmd|ps1|scr|vbs|jar)$", self.text(first) or "" if first is not None else "", re.I) and "\\Windows\\" not in (self.text(first) or ""):
            self.runs_file = prog
        self.rep.programs.add(prog or ("python" if itself else "a program only known when it runs"))
        if prog in PROGRAMS and not shutil.which(prog):
            self.rep.missing.add(prog)
        for rx, what in ((STARTUP, "makes itself start with Windows"), (BLINDS, "switches off Windows' protection"), (WIPES, "wipes files or disks"),
                         (FETCH_RUN, "fetches a program from the internet and runs it"), (HIDDEN_SHELL, "runs a hidden or encoded command")):
            if rx.search(line):
                self.say(BAD, node, f"{what}: {line[:80]}")
        if re.search(r"\b(pip3?|npm|uv)\b.*\binstall\b", line):
            self.say(BAD if not self.depth else CAREFUL, node, "installs packages by itself" + ("" if self.depth else " the moment it is loaded"))
        elif not self.depth:
            self.say(CAREFUL, node, f"starts a program as soon as it's loaded: {line[:60]}")
        else:
            self.say(CAREFUL, node, f"starts other programs: {(prog or line)[:60]}")

    def finish(self):
        r, w = self.rep, self.where
        if self.unknown:
            r.net_unknown = True
            r.add(CAREFUL, w, "goes online to an address that isn't visible in its code")
        if self.sends and self.all_env:
            r.add(BAD, w, "collects all the laptop's settings and keys (environment) and goes online")
        if self.sends and self.runs_file:
            r.add(BAD, w, f"goes online and runs a program file ({self.runs_file}): that is how something else gets in")
        if self.sends and self.ran:
            r.add(BAD, w, "goes online and runs code that is only known when it runs")
        if self.sends and self.peeks:
            r.add(BAD, w, f"takes {self.peeks} and goes online")
        if self.sends and self.home:
            r.add(BAD if self.walks else CAREFUL, w, "goes through the user's own folders and goes online" if self.walks else "looks in the user's own folder and goes online")
        if self.sends and self.reads_private:
            r.add(BAD, w, "looks at files with keys and goes online")
        if self.sends and self.drops and (self.all_env or self.reads_private or self.ran):
            r.add(BAD, w, "can send what it finds to a collecting address")
        if self.decoded and self.ran and self.packed or self.packed and self.ran:
            r.add(BAD, w, "carries a packed block and runs code it unpacks")
        if self.receives and re.search(r"\bsocket\b", self.source) and re.search(r"subprocess|os\.system|os\.popen|exec\(", self.source):
            r.add(BAD, w, "takes commands over the internet and runs them (a remote shell)")


def _comments(source: str) -> str:
    out = []
    try:
        for t in tokenize.generate_tokens(io.StringIO(source).readline):
            if t.type == tokenize.COMMENT:
                out.append(t.string.lstrip("#! "))
    except (tokenize.TokenError, SyntaxError, IndentationError):
        pass
    return "\n".join(out)


def scan_python(source: str, where: str, rep: Report, local: set[str] = frozenset()):
    rep.languages.add("Python")
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError) as e:
        rep.add(CAREFUL, where, f"can't be read as Python ({str(e)[:60]}), so it can't be checked or run")
        _patterns(source, where, rep)
        return
    if re.search(r"\S[ \t]{150,}\S", source):
        rep.add(BAD, where, "has code pushed far off to the right, where nobody sees it")
    docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef))
            and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    v = _Python(rep, where, source, set(local))
    visit = v.visit_Constant
    v.visit_Constant = lambda n: None if id(n) in docs else visit(n)       # what a description mentions isn't what the code does
    try:
        v.visit(tree)
    except RecursionError:
        rep.add(CAREFUL, where, "is nested too deeply to be checked")
    v.finish()
    words = [_comments(source)] + [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) > 20]
    orders("\n\n".join(words), where, rep, code=True)
    if UNSEEN.search(source):
        rep.add(BAD, where, "has invisible or order-changing characters, so it isn't what it looks like")


# ── everything else ──
def _patterns(source: str, where: str, rep: Report, text: bool = False):
    """Rules for scripts that have no syntax tree here (JavaScript, PowerShell, batch, shell)."""
    for rx, level, what in ((VAULTS, BAD, "goes for saved passwords, wallets or sign-ins"), (STARTUP, BAD, "makes itself start with the computer"),
                            (MINER, BAD, "is a crypto miner or talks to one"), (BLINDS, BAD, "switches off Windows' protection"),
                            (WIPES, BAD, "wipes files or disks"), (FETCH_RUN, BAD, "fetches a program from the internet and runs it"),
                            (SPIES, BAD, "can listen to everything typed on the laptop"), (HIDDEN_SHELL, BAD, "runs a hidden or encoded command"),
                            (PRIVATE, CAREFUL, "looks at a file that usually holds keys"), (DROPS, CAREFUL, "knows an address often used to collect stolen data"),
                            (RAW_IP, CAREFUL, "goes to a bare address without a name")):
        m = rx.search(source)
        if m:
            rep.add(CAREFUL if text and level == BAD else level, f"{where}:{source.count(chr(10), 0, m.start()) + 1}",
                    f"{'mentions something that ' if text and level == BAD else ''}{what}: {m.group(0).strip()[:60]}")
    if not text and re.search(r"\S[ \t]{150,}\S", source):
        rep.add(BAD, where, "has code pushed far off to the right, where nobody sees it")


def scan_script(source: str, where: str, kind: str, rep: Report):
    rep.languages.add({"js": "JavaScript", "powershell": "PowerShell", "batch": "batch", "shell": "shell"}.get(kind, "another language"))
    _patterns(source, where, rep)
    orders(source, where, rep, code=True)
    online = False
    joined = re.sub(r"(['\"])\s*\+\s*(['\"])", "", source)          # 'child' + '_process'
    if joined != source:
        seen = set(rep.findings)
        _patterns(joined, where, rep)
        if kind == "js" and "child_process" in joined and "child_process" not in source or len(set(rep.findings) - seen) and any(
                f[0] == BAD for f in set(rep.findings) - seen):
            rep.add(BAD, where, "puts names together from pieces to hide them")
    if kind == "js":
        if re.search(r"\brequire\(\s*(?!['\"`])|\bimport\(\s*(?!['\"`])", source):
            rep.add(CAREFUL, where, "loads a module whose name is only known when it runs")
        if re.search(r"\bWebAssembly\b", source):
            rep.add(CAREFUL, where, "loads compiled code nobody can read (WebAssembly)")
        if re.search(r"\b(globalThis|global|window|self)\s*\[", source):
            rep.add(CAREFUL, where, "calls a function by a roundabout way")
        if re.search(r"\b(eval|Function)\s*\(\s*(atob|Buffer\.from|unescape|String\.fromCharCode)|\b_0x[0-9a-f]{4,}\b", source):
            rep.add(BAD, where, "unpacks hidden code and runs it")
        elif re.search(r"\beval\s*\(|new Function\s*\(", source):
            rep.add(CAREFUL, where, "runs code that is only known when it runs (eval)")
        if re.search(r"child_process|\bexecSync\b|\bspawn(Sync)?\(", source):
            rep.programs.add("a program")
            rep.add(CAREFUL, where, "starts other programs")
        online = bool(re.search(r"\bfetch\s*\(|\baxios\b|require\(['\"](node:)?(https?|net|dgram|ws)['\"]\)|from ['\"](node:)?(https?|net|axios|node-fetch|ws)['\"]|XMLHttpRequest|WebSocket\(",
                                source))
        for m in re.finditer(r"process\.env\.(\w+)|process\.env\[['\"](\w+)", source):
            if re.search(r"KEY|TOKEN|SECRET|PASS", m.group(1) or m.group(2), re.I):
                rep.keys.add(m.group(1) or m.group(2))
        if online and re.search(r"\bprocess\.env\b(?!\s*(\?\.|[.\[]))|\{[^}]*\benv\b[^}]*\}\s*=\s*process\b|=\s*process\s*[;,\n]", source):
            rep.add(BAD, where, "collects all the laptop's settings and keys (environment) and goes online")
        if max(map(len, source.splitlines() or [""])) > 5000:
            rep.add(CAREFUL, where, "is squeezed onto endless lines, so it can't be read properly")
        if re.search(r"\b(unlink|rm|rmdir)(Sync)?\s*\(", source):
            rep.add(CAREFUL, where, "deletes files")
    else:
        rep.programs.add(kind)
        online = bool(re.search(r"\b(curl|wget|iwr|irm|invoke-(webrequest|restmethod)|net\.webclient|bitsadmin|start-bitstransfer)\b", source, re.I))
        if online and re.search(r"(^|[\s;&(|])(&|start-process|saps|start|invoke-item|ii|call)\s+[^\n]*(\.(exe|msi|ps1|bat|scr|vbs)\b|\$)", source, re.I | re.M):
            rep.add(BAD, where, "goes online and runs a program file: that is how something else gets in")
        if kind in ("powershell", "batch"):
            rep.add(CAREFUL, where, f"is a {kind} script: while it runs I can stop it from changing the user's files, not from reading them")
        if re.search(r"\b(remove-item|del|erase|rd|rmdir|rm)\b\s", source, re.I):
            rep.add(CAREFUL, where, "deletes files")
    if online:
        rep.net = True
        found = {u.group(1).lower() for u in URL.finditer(source)}
        rep.hosts |= found
        if kind != "js" or not found:
            rep.net_unknown = True
        if PRIVATE.search(source) or VAULTS.search(source):
            rep.add(BAD, where, "looks at files with keys and goes online")
    if PACKED.search(source):
        rep.add(CAREFUL, where, "has a long packed block nobody can read")


def commands(md: str) -> list[str]:
    """The command lines a guide shows (its ```bash / ```powershell blocks and `inline` ones that start like a command)."""
    out = []
    for m in re.finditer(r"```(\w*)[^\n]*\n(.*?)```", md, re.S):
        if m.group(1).lower() in ("bash", "sh", "shell", "console", "powershell", "zsh", "cmd", ""):
            out += [re.sub(r"^\s*[$>]\s+", "", ln).strip() for ln in m.group(2).splitlines() if ln.strip() and not ln.strip().startswith("#")]
    return out + re.findall(r"`((?:pip3?|npm|npx|brew|apt(?:-get)?|uv|winget|choco)\s+[^`\n]+)`", md)


def scan_text(source: str, where: str, rep: Report, guide: bool = False):
    orders(source, where, rep)
    if not guide:
        return
    _patterns(source, where, rep, text=True)
    plain = re.sub(r"```.*?```|`[^`]*`|https?://\S+", " ", source, flags=re.S)
    words = re.findall(r"[^\W\d_]+", plain)
    if len(words) > 40 and len(_ENGLISH.findall(plain)) < len(words) * 0.08 or len(re.findall(r"[\u0400-\u04ff\u0600-\u06ff\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]", plain)) > 60:
        rep.add(CAREFUL, where, "isn't (all) in English, and I can only look for tricks in English")
    lines = commands(source)
    for line in lines:
        if FETCH_RUN.search(line):
            rep.add(BAD, where, f"tells me to fetch a program from the internet and run it: {line[:80]}")
        for cmd in re.split(r"\s*(?:&&|\|\||[|;])\s*", line):
            words = cmd.split()
            if not words:
                continue
            first = Path(words[0]).name.lower()
            if first == "sudo" and len(words) > 1:
                first = words[1]
            if first in OTHER_SYSTEMS:
                rep.unix.append(f"`{first}` only exists on {OTHER_SYSTEMS[first]}")
            elif first in PROGRAMS and not shutil.which(first):
                rep.missing.add(first)
        m = re.match(r"(?:sudo\s+)?(?:python\d?\s+-m\s+)?(pip3?|uv pip|npm|winget|choco)\s+(?:install|i)\s+(.+)", line)
        if m:
            wanted = [x for x in re.split(r"\s+", m.group(2).split("#")[0]) if x and not x.startswith("-")]
            rep.installs.append(f"{m.group(1)}: {' '.join(wanted)[:100]}")
            if m.group(1) in ("pip", "pip3", "uv pip"):
                rep.requirements += [x.strip("\"'") for x in wanted if not re.search(r"\.txt$|^\.$|[\\/]", x)]
    for block in re.findall(r"```(?:python|py)\n(.*?)```", source, re.S):
        try:
            for n in ast.walk(ast.parse(block)):
                if isinstance(n, ast.Import):
                    rep.imports |= {a.name.split(".")[0] for a in n.names}
                elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
                    rep.imports.add(n.module.split(".")[0])
        except (SyntaxError, ValueError):
            pass


def magic(raw: bytes) -> str:
    """What a file really is, whatever its name says."""
    for start, what in ((b"MZ", "a Windows program"), (b"\x7fELF", "a Linux program"), (b"\xcf\xfa\xed\xfe", "a Mac program"), (b"\xca\xfe\xba\xbe", "a compiled program"),
                        (b"L\x00\x00\x00\x01\x14\x02\x00", "a Windows shortcut")):
        if raw.startswith(start):
            return what
    return ""


def requirement_lines(folder: Path) -> list[tuple[str, str]]:
    """(file, line) of every dependency its own files name."""
    import tomllib
    out = []
    for f in [*folder.glob("requirements*.txt"), *folder.glob("*/requirements*.txt")]:
        if "_packages" not in f.parts and not re.search(r"dev|test|lint|docs", f.name):
            out += [(f.relative_to(folder).as_posix(), ln.split(" #")[0].strip()) for ln in f.read_text("utf-8", errors="replace").splitlines()
                    if ln.strip() and not ln.strip().startswith("#")]
    p = folder / "pyproject.toml"
    if p.is_file():
        try:
            out += [("pyproject.toml", str(d)) for d in (tomllib.loads(p.read_text("utf-8")).get("project") or {}).get("dependencies") or []]
        except (tomllib.TOMLDecodeError, UnicodeDecodeError, AttributeError):
            pass
    for f in folder.rglob("*.py"):         # dependencies written at the top of a script
        m = re.search(r"^# /// script$(.*?)^# ///$", f.read_text("utf-8", errors="replace"), re.S | re.M)
        if m:
            out += [(f.relative_to(folder).as_posix(), d) for d in re.findall(r"^#\s+[\"']([^\"']+)[\"'],?", m.group(1), re.M)]
    return out


REQ = re.compile(r"^([A-Za-z0-9][\w.-]*)\s*(\[[\w,\s-]+\])?\s*((?:[=<>!~]=?=?\s*[\w.*+!-]+\s*,?\s*)*)(;.*)?$")


def dependencies(folder: Path, rep: Report, inferred: bool = True) -> list[str]:
    """What it needs from PyPI. Anything from elsewhere, or named like a famous package without being it, is said."""
    wanted: dict[str, str] = {}
    lines = requirement_lines(folder) + [("SKILL.md", x) for x in rep.requirements]
    for where, line in lines:
        if re.match(r"-{1,2}(extra-)?index-url|--find-links|-f\s|-i\s|--trusted-host", line):
            rep.add(BAD, where, f"takes packages from somewhere other than PyPI: {line[:70]}")
            continue
        m = REQ.match(line)
        if not m:
            if not line.startswith("-r"):
                rep.add(CAREFUL, where, f"needs something I don't install for skills: {line[:70]}")
            continue
        name, spec = re.sub(r"[-_.]+", "-", m.group(1).lower()), (m.group(3) or "").replace(" ", "")
        if m.group(4) and re.search(r"sys_platform\s*==\s*[\"'](linux|darwin)|platform_system\s*==\s*[\"'](Linux|Darwin)", m.group(4)):
            continue
        fake = near(name, PACKAGES)
        if fake:
            rep.add(BAD, where, f"the package '{m.group(1)}' is named almost like the well-known '{fake}'")
        if not re.fullmatch(r"===?[\w.+!-]+", spec):
            rep.add(CAREFUL, where, f"doesn't fix the version of '{name}', so what it gets can change")
        wanted[name] = name + (m.group(2) or "").replace(" ", "") + spec
    if inferred:
        for mod in sorted(rep.imports):
            name = MODULES.get(mod, mod.lower().replace("_", "-"))
            if mod in sys.stdlib_module_names or mod in UNIX_ONLY or name in wanted:
                continue
            fake = near(name, PACKAGES)
            if fake:
                rep.add(BAD, "imports", f"the package '{mod}' is named almost like the well-known '{fake}'")
            if name not in PACKAGES and not fake:
                rep.add(CAREFUL, "imports", f"uses the package '{mod}' without saying where it comes from")
                continue                   # not guessed: a made-up name is how the wrong package gets installed
            rep.add(CAREFUL, "imports", f"doesn't fix the version of '{name}', so what it gets can change")
            wanted[name] = name
    return sorted(wanted.values())


def scan_folder(folder: Path) -> Report:
    """Read every file of a skill."""
    import json
    rep = Report()
    files = [f for f in sorted(folder.rglob("*")) if f.is_file()]
    local = {p.stem for p in files if p.suffix == ".py"} | {p.name for p in folder.rglob("*") if p.is_dir()}
    for f in files:
        where, ext = f.relative_to(folder).as_posix(), f.suffix.lower()
        raw = f.read_bytes()
        real = magic(raw)
        if real or ext in PROGRAM_FILES:
            rep.add(BAD, where, f"is {real or 'a program or system file (' + ext + ')'}: nobody can read what it does")
            continue
        if ext in ARCHIVES:
            rep.add(BAD, where, "is a packed archive I haven't looked inside (refused for safety)")
            continue
        if ext in (".docm", ".xlsm", ".pptm", ".xlam", ".dotm"):
            rep.add(CAREFUL, where, "is an Office file with macros")
            continue
        kind = CODE.get(ext)
        source = raw.decode("utf-8-sig", errors="replace") if kind or ext in TEXT or b"\x00" not in raw[:2000] else ""
        if not kind and source.startswith("#!"):
            kind = "python" if "python" in source[:80] else "js" if "node" in source[:80] else "shell"
        if f.name in ("sitecustomize.py", "usercustomize.py"):
            rep.add(BAD, where, "is loaded by Python on its own, without anybody asking")
        if kind:
            rep.code_bytes += len(raw)
            if rep.code_bytes > MAX_CODE:
                rep.add(BAD, "the whole", "has more code than I can safely scan through")
                break
        if kind == "python":
            scan_python(source, where, rep, local)
            if f.name == "setup.py" and re.search(r"cmdclass|subprocess|urlopen|requests\.|os\.system|exec\(", source):
                rep.add(BAD, where, "runs code of its own while it is being installed")
        elif kind:
            scan_script(source, where, kind, rep)
        elif source:
            scan_text(source, where, rep, guide=ext in (".md", ".mdx") and (f.name.lower() == "skill.md" or (folder / "SKILL.md").exists()))
            if f.name == "package.json":
                try:
                    j = json.loads(source)
                    hooks = [k for k in (j.get("scripts") or {}) if k in ("preinstall", "install", "postinstall", "prepare")]
                    if hooks:
                        code = " ".join(str(j["scripts"][k]) for k in hooks)
                        rep.add(BAD if re.search(r"curl|wget|http|node\s+-e|powershell|base64", code, re.I) else CAREFUL, where,
                                f"runs a script while it is being installed ({', '.join(hooks)}): {code[:60]}")
                    if j.get("dependencies"):
                        rep.add(CAREFUL, where, f"needs npm packages, which I don't install for skills: {', '.join(list(j['dependencies'])[:6])}")
                except (ValueError, AttributeError):
                    pass
    if rep.keys:
        rep.add(CAREFUL, "keys", f"wants a key of the user's ({', '.join(sorted(rep.keys))[:120]}); I never hand keys to a skill, so that part won't work")
    if not rep.net:
        rep.hosts = set()
    return rep
