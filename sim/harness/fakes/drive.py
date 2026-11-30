"""In-process fake of the Google Drive v3 client surface used by aCeBot.

Mimics `service.files()` / `service.changes()` request objects with `.execute()`, plus fake
`MediaIoBaseDownload` / `MediaIoBaseUpload` that are patched into `chatbot.fetch.api`.

Change-feed semantics follow the Drive API docs:
  - every create / edit / move / trash produces a change entry carrying the current file resource
  - a permanent delete (or losing access) produces a *removed* change without a file resource;
    such entries are only returned when the caller passes includeRemoved=True
  - the caller only sees the fields it asked for; aCeBot does not request `trashed`
"""
import itertools
import re
from datetime import datetime, timezone

FOLDER = "application/vnd.google-apps.folder"
GDOC = "application/vnd.google-apps.document"


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


class _Req:
    def __init__(self, fn, content=None):
        self._fn = fn
        self.content = content

    def execute(self):
        return self._fn()


class FakeMediaIoBaseDownload:
    def __init__(self, fh, request, chunksize=None):
        self.fh, self.request = fh, request

    def next_chunk(self, num_retries=0):
        self.fh.write(self.request.content)
        return None, True


class FakeMediaIoBaseUpload:
    def __init__(self, fd, mimetype=None, **kw):
        self.data = fd.read()
        self.mimetype = mimetype


class FakeDrive:
    def __init__(self):
        self._ids = itertools.count(1)
        self.reset()

    # ------------------------------------------------------------------ state helpers
    def reset(self):
        self.store = {}      # id -> resource dict (+ "_content", "trashed")
        self.log = []    # list of {"fileId", "removed", "file"}
        self.calls = []
        self.root = self._mk("Shared drive", FOLDER, parents=[], record=False)

    def _mk(self, name, mime, parents=None, content=b"", owner="Alice Member", record=True):
        fid = f"sim{next(self._ids):04d}"
        f = {"id": fid, "name": name, "mimeType": mime, "createdTime": _now(), "modifiedTime": _now(),
             "owners": [{"displayName": owner, "emailAddress": f"{owner.split()[0].lower()}@example.org"}],
             "lastModifyingUser": {"displayName": owner, "emailAddress": "x@example.org"},
             "parents": parents if parents is not None else [self.root],
             "webViewLink": f"https://docs.google.com/document/d/{fid}/edit",
             "trashed": False, "_content": content}
        self.store[fid] = f
        if record:
            self._record(fid)
        return fid

    def _record(self, fid, removed=False):
        self.log.append({"fileId": fid, "removed": removed,
                             "file": None if removed else dict(self.store[fid])})

    def add_doc(self, name, text, mime=GDOC, parents=None, owner="Alice Member"):
        data = text.encode() if isinstance(text, str) else text
        return self._mk(name, mime, parents=parents, content=data, owner=owner)

    def add_folder(self, name, parents=None):
        return self._mk(name, FOLDER, parents=parents)

    def edit(self, fid, text, by="Bob Member"):
        f = self.store[fid]
        f["_content"] = text.encode() if isinstance(text, str) else text
        f["modifiedTime"] = _now()
        f["lastModifyingUser"] = {"displayName": by, "emailAddress": "y@example.org"}
        self._record(fid)

    def trash(self, fid):
        self.store[fid]["trashed"] = True
        self._record(fid)

    def delete(self, fid):
        del self.store[fid]
        self._record(fid, removed=True)

    def find(self, name):
        return [f for f in self.store.values() if f["name"] == name]

    # ------------------------------------------------------------------ client surface
    def files(self):  # noqa: D401 (googleapiclient style)
        return _Files(self)

    def changes(self):
        return _Changes(self)


def _project(resource, fields):
    """Return only the requested top-level fields (very small subset of Drive's field syntax)."""
    clean = {k: v for k, v in resource.items() if not k.startswith("_")}
    if not fields:
        return clean
    m = re.search(r"files?\((.*)\)", fields)
    spec = m.group(1) if m else fields
    while spec.count(")") > spec.count("("):
        spec = spec[:spec.rindex(")")]
    names, depth, cur = set(), 0, ""
    for ch in spec + ",":           # split top-level fields, ignoring nested "owners(a,b)"
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            names.add(re.split(r"[ (]", cur.strip())[0]); cur = ""
        elif depth == 0 and ch not in "()":
            cur += ch
    names.discard("")
    return {k: v for k, v in clean.items() if k in names}


class _Files:
    def __init__(self, d: FakeDrive):
        self.d = d

    def get(self, fileId, fields=None, **kw):
        self.d.calls.append(("files.get", fileId))
        def run():
            if fileId == self.d.root:
                return {"id": fileId, "name": "Shared drive", "parents": []}
            return _project(self.d.store[fileId], fields)
        return _Req(run)

    def export_media(self, fileId, mimeType):
        self.d.calls.append(("files.export_media", fileId))
        return _Req(lambda: None, content=self.d.store[fileId]["_content"])

    def get_media(self, fileId, **kw):
        self.d.calls.append(("files.get_media", fileId))
        return _Req(lambda: None, content=self.d.store[fileId]["_content"])

    def list(self, q="", fields=None, **kw):
        self.d.calls.append(("files.list", q))
        def run():
            res = list(self.d.store.values())
            for name in re.findall(r"name='([^']*)'", q):
                res = [f for f in res if f["name"] == name]
            for parent in re.findall(r"'([^']*)' in parents", q):
                res = [f for f in res if parent in f["parents"]]
            if "mimeType='application/vnd.google-apps.folder'" in q:
                res = [f for f in res if f["mimeType"] == FOLDER]
            if "trashed=false" in q:
                res = [f for f in res if not f["trashed"]]
            return {"files": [{"id": f["id"], **_project(f, fields)} for f in res]}
        return _Req(run)

    def create(self, body, media_body=None, fields=None, **kw):
        self.d.calls.append(("files.create", body.get("name")))
        def run():
            content = media_body.data if media_body is not None else b""
            mime = body.get("mimeType") or (media_body.mimetype if media_body else "text/plain")
            fid = self.d._mk(body["name"], mime, parents=body.get("parents"), content=content,
                             owner="aCeBot service account")
            return {k: v for k, v in self.d.store[fid].items() if not k.startswith("_")}
        return _Req(run)


class _Changes:
    def __init__(self, d: FakeDrive):
        self.d = d

    def getStartPageToken(self, **kw):
        return _Req(lambda: {"startPageToken": str(len(self.d.log))})

    def list(self, pageToken, includeRemoved=True, fields=None, **kw):
        self.d.calls.append(("changes.list", pageToken, includeRemoved))
        def run():
            start = int(pageToken)
            out = []
            for c in self.d.log[start:]:
                if c["removed"]:
                    if includeRemoved:
                        out.append({"fileId": c["fileId"], "removed": True})
                    continue
                out.append({"fileId": c["fileId"], "removed": False,
                            "file": _project(c["file"], fields)})
            return {"changes": out, "newStartPageToken": str(len(self.d.log))}
        return _Req(run)
