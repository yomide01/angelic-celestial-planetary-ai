"""Google Workspace: Gmail, Calendar, Drive, Docs and Sheets, with permanent access after one sign-in.

Access uses Google's official OAuth: you approve it once in your browser and Angelic keeps a refresh token
(data/google_token.json, on this laptop only) so it stays connected. The one-time setup needs a free
"OAuth client" from your own Google Cloud project - see the `connect` action for the steps.
"""
from __future__ import annotations

import base64
import datetime
import glob
import io
import os
import re
import shutil
from email.message import EmailMessage
from pathlib import Path

from ..config import DATA
from ..util import truncate
from . import tool

CLIENT = DATA / "google_client.json"
TOKEN = DATA / "google_token.json"
SCOPES = ["https://www.googleapis.com/auth/gmail.modify",
          "https://www.googleapis.com/auth/calendar",
          "https://www.googleapis.com/auth/drive",
          "https://www.googleapis.com/auth/documents",
          "https://www.googleapis.com/auth/spreadsheets"]
DOWNLOADS = Path(os.path.expanduser("~")) / "Downloads" / "Angelic"
SETUP = (
    "To connect Google (one time, about 5 minutes, free):\n"
    "1. Open https://console.cloud.google.com/projectcreate and create a project called \"Angelic Celestial Planetary AI\".\n"
    "2. Turn on the APIs: https://console.cloud.google.com/flows/enableapi?apiid=gmail.googleapis.com,"
    "calendar-json.googleapis.com,drive.googleapis.com,docs.googleapis.com,sheets.googleapis.com\n"
    "3. Google Auth Platform > Branding: app name \"Angelic Celestial Planetary AI\", your email. Audience: External, add your own "
    "Gmail as a test user, then press \"Publish app\" (so the connection never expires after 7 days).\n"
    "4. Clients > Create client > Desktop app > Create > Download JSON (it lands in Downloads).\n"
    "5. Tell Angelic \"connect Google\" again: it finds that file, opens Google's sign-in, and you approve.")
_services: dict = {}


def _find_client() -> bool:
    if CLIENT.exists():
        return True
    for f in sorted(glob.glob(str(Path(os.path.expanduser("~")) / "Downloads" / "client_secret_*.json")),
                    key=os.path.getmtime, reverse=True):
        shutil.copy(f, CLIENT)
        return True
    return False


def _creds():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    if not TOKEN.exists():
        return None
    c = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if not c.valid and c.expired and c.refresh_token:
        c.refresh(Request())
        TOKEN.write_text(c.to_json(), encoding="utf-8")
    return c if c.valid else None


def svc(name: str, version: str):
    key = (name, version)
    if key not in _services:
        c = _creds()
        if c is None:
            raise RuntimeError("Google isn't connected yet. Say \"connect Google\".")
        from googleapiclient.discovery import build
        _services[key] = build(name, version, credentials=c, cache_discovery=False)
    return _services[key]


def _connect():
    if not _find_client():
        return SETUP
    from google_auth_oauthlib.flow import InstalledAppFlow
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT), SCOPES)
    c = flow.run_local_server(port=0, open_browser=True, timeout_seconds=300,
                              success_message="Angelic Celestial Planetary AI is connected to your Google account. You can close this tab.",
                              access_type="offline", prompt="consent")
    TOKEN.write_text(c.to_json(), encoding="utf-8")
    _services.clear()
    me = svc("gmail", "v1").users().getProfile(userId="me").execute()
    return f"Connected to Google as {me.get('emailAddress')}. Gmail, Calendar, Drive, Docs and Sheets are ready."


def _header(msg, name):
    return next((h["value"] for h in msg.get("payload", {}).get("headers", []) if h["name"].lower() == name), "")


def _body(payload) -> str:
    if payload.get("body", {}).get("data") and payload.get("mimeType", "").startswith("text/plain"):
        return base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", "replace")
    for part in payload.get("parts", []) or []:
        t = _body(part)
        if t:
            return t
    if payload.get("body", {}).get("data"):
        html = base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", "replace")
        return re.sub(r"<[^>]+>", " ", html)
    return ""


def _when(s: str) -> dict:
    s = s.strip()
    if len(s) == 10:
        return {"date": s}
    dt = datetime.datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.astimezone()
    return {"dateTime": dt.isoformat()}


def _send_question(a, ctx):
    act = a.get("action")
    if act in ("gmail_send", "gmail_reply"):          # who gets it and what it says: a page or a mail may have put words in it
        to, about = a.get("to") or "", a.get("subject") or ""
        if act == "gmail_reply":
            try:
                orig = svc("gmail", "v1").users().messages().get(userId="me", id=a.get("id") or "", format="metadata",
                                                                 metadataHeaders=["From", "Subject", "Reply-To"]).execute()
                to, about = _header(orig, "reply-to") or _header(orig, "from"), "Re: " + _header(orig, "subject")
            except Exception:
                to = "(couldn't look up who)"
        copy = f", copy to {a['cc']}" if a.get("cc") else ""
        return f"Email {to}{copy}: \"{about[:100]}\"?\n\n{truncate(str(a.get('body') or '').strip(), 500)}"
    return None


def _safe_name(name: str) -> str:
    """A file in Drive can be called anything, also a path into another folder: here it is only ever a name."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name or "").strip(" .")[:150] or "download"
    return "_" + name if re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name, re.I) else name


def _headers(g, ids: list[str]) -> list[dict]:
    """Sender, subject and date of several emails with one request per ten (Gmail limits how many run at once)."""
    got: dict[str, dict] = {}

    def keep(rid, msg, err):
        if err is None:
            got[rid] = msg
    for n in range(0, len(ids), 10):
        batch = svc("gmail", "v1").new_batch_http_request(callback=keep)
        for i in ids[n:n + 10]:
            batch.add(g.messages().get(userId="me", id=i, format="metadata",
                                       metadataHeaders=["From", "Subject", "Date"]), request_id=i)
        batch.execute()
    return [got[i] for i in ids if i in got]


@tool("google",
      "Google Workspace (Gmail, Calendar, Drive, Docs, Sheets). connect / status. gmail_search (query in Gmail "
      "syntax, e.g. 'is:unread newer_than:2d'), gmail_read (id), gmail_send (to, subject, body, cc), gmail_reply "
      "(id, body), gmail_draft (to, subject, body). calendar_list (days ahead, default 7), calendar_create "
      "(summary, start, end as ISO 'YYYY-MM-DDTHH:MM' or 'YYYY-MM-DD', description, attendees comma list). "
      "drive_search (query words), drive_download (id), drive_upload (path). docs_create (title, body), "
      "docs_read (id). sheets_create (title), sheets_read (id, range e.g. Sheet1!A1:D20), sheets_append (id, "
      "range, rows as JSON list of lists).",
      {"action": {"type": "string", "enum": ["connect", "status", "gmail_search", "gmail_read", "gmail_send",
                                             "gmail_reply", "gmail_draft", "calendar_list", "calendar_create",
                                             "drive_search", "drive_download", "drive_upload", "docs_create",
                                             "docs_read", "sheets_create", "sheets_read", "sheets_append"]},
       "query": {"type": "string"}, "id": {"type": "string"}, "to": {"type": "string"}, "cc": {"type": "string"},
       "subject": {"type": "string"}, "body": {"type": "string"}, "days": {"type": "integer"},
       "summary": {"type": "string"}, "start": {"type": "string"}, "end": {"type": "string"},
       "description": {"type": "string"}, "attendees": {"type": "string"}, "path": {"type": "string"},
       "title": {"type": "string"}, "range": {"type": "string"}, "rows": {"type": "string"},
       "max": {"type": "integer"}},
      ["action"], group="google", confirm=_send_question)
def google(ctx, action: str, query: str = "", id: str = "", to: str = "", cc: str = "", subject: str = "",
           body: str = "", days: int = 7, summary: str = "", start: str = "", end: str = "", description: str = "",
           attendees: str = "", path: str = "", title: str = "", range: str = "Sheet1", rows: str = "[]",
           max: int = 10):
    if action == "connect":
        return _connect()
    if action == "status":
        if _creds() is None:
            return "Not connected. " + ("Say \"connect Google\" to sign in." if _find_client() else SETUP)
        me = svc("gmail", "v1").users().getProfile(userId="me").execute()
        return f"Connected as {me.get('emailAddress')} ({me.get('messagesTotal')} emails)."
    if action.startswith("gmail"):
        g = svc("gmail", "v1").users()
        if action == "gmail_search":
            res = g.messages().list(userId="me", q=query or "in:inbox", maxResults=min(max or 10, 25)).execute()
            out = []
            for m in _headers(g, [m["id"] for m in res.get("messages", [])]):
                out.append(f"[{m['id']}] {_header(m, 'date')[:22]} | {_header(m, 'from')[:40]} | "
                           f"{_header(m, 'subject')[:80]} | {m.get('snippet', '')[:110]}")
            return "\n".join(out) or "No emails match."
        if action == "gmail_read":
            msg = g.messages().get(userId="me", id=id, format="full").execute()
            return (f"From: {_header(msg, 'from')}\nTo: {_header(msg, 'to')}\nDate: {_header(msg, 'date')}\n"
                    f"Subject: {_header(msg, 'subject')}\n\n{truncate(_body(msg['payload']).strip(), 6000)}")
        em = EmailMessage()
        thread = None
        if action == "gmail_reply":
            orig = g.messages().get(userId="me", id=id, format="metadata",
                                    metadataHeaders=["From", "Subject", "Message-ID", "Reply-To"]).execute()
            to = _header(orig, "reply-to") or _header(orig, "from")
            subj = _header(orig, "subject")
            subject = subj if subj.lower().startswith("re:") else f"Re: {subj}"
            em["In-Reply-To"] = em["References"] = _header(orig, "message-id")
            thread = orig.get("threadId")
        em["To"], em["Subject"] = to, subject
        if cc:
            em["Cc"] = cc
        em.set_content(body)
        raw = {"raw": base64.urlsafe_b64encode(em.as_bytes()).decode()}
        if thread:
            raw["threadId"] = thread
        if action == "gmail_draft":
            d = g.drafts().create(userId="me", body={"message": raw}).execute()
            return f"Draft saved (id {d['id']}) to {to}: {subject}"
        s = g.messages().send(userId="me", body=raw).execute()
        return f"Sent to {to}: {subject} (id {s['id']})"
    if action.startswith("calendar"):
        cal = svc("calendar", "v3")
        if action == "calendar_list":
            now = datetime.datetime.now(datetime.timezone.utc)
            ev = cal.events().list(calendarId="primary", timeMin=now.isoformat(),
                                   timeMax=(now + datetime.timedelta(days=days or 7)).isoformat(),
                                   singleEvents=True, orderBy="startTime", maxResults=50).execute()
            return "\n".join(f"{(e['start'].get('dateTime') or e['start'].get('date'))[:16]} {e.get('summary', '(no title)')}"
                             f"{' @ ' + e['location'] if e.get('location') else ''}" for e in ev.get("items", [])) \
                or f"Nothing in the next {days} days."
        if not start:
            return "Error: calendar_create needs a start date/time (e.g. '2026-12-26T09:00:00')."
        if not end and len(start) > 10:
            try:
                end = (datetime.datetime.fromisoformat(start) + datetime.timedelta(hours=1)).isoformat()
            except ValueError as e:
                return f"Error: invalid start time {start!r}: {e}"
        try:
            e = {"summary": summary, "description": description, "start": _when(start), "end": _when(end or start)}
        except ValueError as e:
            return f"Error: invalid calendar date/time: {e}"
        if attendees:
            e["attendees"] = [{"email": a.strip()} for a in attendees.split(",") if a.strip()]
        made = cal.events().insert(calendarId="primary", body=e, sendUpdates="all" if attendees else "none").execute()
        return f"Added to your calendar: {summary} ({start}). {made.get('htmlLink')}"
    if action.startswith("drive"):
        d = svc("drive", "v3")
        if action == "drive_search":
            q = query.replace("\\", "\\\\").replace("'", "\\'")
            res = d.files().list(q=f"(name contains '{q}' or fullText contains '{q}') and trashed=false",
                                 pageSize=min(max or 15, 30), fields="files(id,name,mimeType,modifiedTime,webViewLink)",
                                 orderBy="modifiedTime desc").execute()
            return "\n".join(f"[{f['id']}] {f['name']} ({f['mimeType'].split('.')[-1]}, {f['modifiedTime'][:10]})"
                             for f in res.get("files", [])) or "No files match."
        if action == "drive_download":
            from googleapiclient.http import MediaIoBaseDownload
            meta = d.files().get(fileId=id, fields="name,mimeType").execute()
            exports = {"document": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"),
                       "spreadsheet": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"),
                       "presentation": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", ".pptx")}
            kind = meta["mimeType"].split(".")[-1]
            if kind in exports:
                req = d.files().export_media(fileId=id, mimeType=exports[kind][0])
                name = meta["name"] + exports[kind][1]
            else:
                req, name = d.files().get_media(fileId=id), meta["name"]
            DOWNLOADS.mkdir(parents=True, exist_ok=True)
            from .documents import free_name
            target = free_name(DOWNLOADS / _safe_name(name))      # nothing already there is written over
            part = target.with_name(target.name + ".part")
            try:
                with io.FileIO(part, "wb") as fh:
                    dl = MediaIoBaseDownload(fh, req)
                    done = False
                    while not done:
                        _, done = dl.next_chunk()
                part.replace(target)
            finally:
                part.unlink(missing_ok=True)
            return f"Downloaded to {target}"
        if action == "drive_upload":
            from googleapiclient.http import MediaFileUpload
            from ..core.policy import protected, secret_file
            from .files import resolve
            p = resolve(path)
            if not p.is_file():
                return f"Error: there is no file at {p}."
            low = str(p).lower()
            from ..core.redact import key_file
            if secret_file(p) or key_file(p) or protected(p) or any(s in low for s in ("\\.ssh\\", "\\.aws\\", "\\.gnupg\\", "\\login data", "\\cookies")):
                return "Not run: that is a private/protected system or credential file; it stays on this laptop."
            f = d.files().create(body={"name": p.name}, media_body=MediaFileUpload(str(p), resumable=True),
                                 fields="id,webViewLink").execute()
            return f"Uploaded {p.name} to Drive: {f.get('webViewLink')}"
    if action.startswith("docs"):
        docs = svc("docs", "v1")
        if action == "docs_create":
            doc = docs.documents().create(body={"title": title or "Untitled"}).execute()
            if body:
                docs.documents().batchUpdate(documentId=doc["documentId"], body={"requests": [
                    {"insertText": {"location": {"index": 1}, "text": body}}]}).execute()
            return f"Created Google Doc '{title}': https://docs.google.com/document/d/{doc['documentId']}/edit"
        doc = docs.documents().get(documentId=id).execute()
        text = "".join(r.get("textRun", {}).get("content", "") for el in doc.get("body", {}).get("content", [])
                       for r in el.get("paragraph", {}).get("elements", []))
        return f"{doc.get('title')}\n\n{truncate(text, 8000)}"
    if action.startswith("sheets"):
        sh = svc("sheets", "v4").spreadsheets()
        if action == "sheets_create":
            s = sh.create(body={"properties": {"title": title or "Untitled"}}).execute()
            return f"Created sheet '{title}': {s['spreadsheetUrl']}"
        if action == "sheets_read":
            v = sh.values().get(spreadsheetId=id, range=range).execute().get("values", [])
            return "\n".join(" | ".join(map(str, r)) for r in v[:200]) or "Empty."
        import json
        try:
            vals = json.loads(rows) if isinstance(rows, str) else rows
        except json.JSONDecodeError as e:
            return f"Error: rows must be valid JSON (e.g. [[\"a\", \"b\"]]): {e}"
        r = sh.values().append(spreadsheetId=id, range=range, valueInputOption="USER_ENTERED",
                               body={"values": vals}).execute()
        return f"Added {r.get('updates', {}).get('updatedRows', 0)} rows."
    return "Unknown action."
