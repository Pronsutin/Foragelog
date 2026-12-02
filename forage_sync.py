#!/usr/bin/env python3
"""Forage Log home sync server.

Serves the Forage Log app on your home network and keeps one shared copy of
the data that every phone/computer merges with (newest edit wins per record).
Standard library only - no installs needed.

    python3 forage_sync.py                      # http://<this-computer>:8765
    python3 forage_sync.py --port 8765 --token secret123
"""
import argparse
import datetime
import json
import os
import shutil
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

COLLECTIONS = ("locations", "containers", "species", "finds")
MAX_BODY = 50 * 1024 * 1024
KEEP_BACKUPS = 60


class Store:
    def __init__(self, data_dir: Path):
        self.dir = data_dir
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "backups").mkdir(exist_ok=True)
        self.path = self.dir / "data.json"
        self.lock = threading.Lock()
        self.data = {c: {} for c in COLLECTIONS}
        if self.path.exists():
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            for c in COLLECTIONS:
                self.data[c] = {r["id"]: r for r in raw.get(c, []) if isinstance(r, dict) and r.get("id")}

    def merge(self, incoming: dict) -> tuple[dict, int]:
        with self.lock:
            changed = 0
            for c in COLLECTIONS:
                for rec in (incoming or {}).get(c, []) or []:
                    if not isinstance(rec, dict) or not rec.get("id"):
                        continue
                    cur = self.data[c].get(rec["id"])
                    if cur is None or (rec.get("updatedAt") or 0) > (cur.get("updatedAt") or 0):
                        self.data[c][rec["id"]] = rec
                        changed += 1
            if changed:
                self._save()
            return {c: list(self.data[c].values()) for c in COLLECTIONS}, changed

    def _save(self):
        # daily backup of the previous state, then atomic write
        if self.path.exists():
            b = self.dir / "backups" / f"data-{datetime.date.today().isoformat()}.json"
            if not b.exists():
                shutil.copy2(self.path, b)
                old = sorted((self.dir / "backups").glob("data-*.json"))
                for f in old[:-KEEP_BACKUPS]:
                    f.unlink()
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({c: list(self.data[c].values()) for c in COLLECTIONS}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)


class Handler(SimpleHTTPRequestHandler):
    store: Store = None
    token: str = ""

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Forage-Token")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        if self.path.split("?")[0] == "/api/ping":
            return self._json(200, {"app": "foragelog", "ok": True, "tokenRequired": bool(self.token)})
        return super().do_GET()

    def do_POST(self):
        if self.path.split("?")[0] != "/api/sync":
            return self._json(404, {"error": "not found"})
        if self.token and self.headers.get("X-Forage-Token", "") != self.token:
            return self._json(401, {"error": "bad token"})
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            return self._json(413, {"error": "bad size"})
        try:
            payload = json.loads(self.rfile.read(length))
        except json.JSONDecodeError:
            return self._json(400, {"error": "bad json"})
        records, changed = self.store.merge(payload.get("records"))
        if changed:
            self.log_message("sync from %s: %d record(s) updated", payload.get("device") or "?", changed)
        return self._json(200, {"records": records, "changed": changed})

    def log_message(self, fmt, *args):
        if "/api/sync" in (args[0] if args else "") and " 200 " in " ".join(map(str, args)):
            return  # keep the log quiet for routine syncs
        super().log_message(fmt, *args)


def main():
    here = Path(__file__).resolve().parent
    default_data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "foragelog"
    ap = argparse.ArgumentParser(description="Forage Log home sync server")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--bind", default="0.0.0.0", help="address to listen on (default: all)")
    ap.add_argument("--data", type=Path, default=default_data, help=f"data folder (default: {default_data})")
    ap.add_argument("--app", type=Path, default=here / "app", help="folder with index.html")
    ap.add_argument("--token", default=os.environ.get("FORAGE_TOKEN", ""), help="shared secret the apps must send")
    a = ap.parse_args()

    Handler.store = Store(a.data)
    Handler.token = a.token
    srv = ThreadingHTTPServer((a.bind, a.port), partial(Handler, directory=str(a.app)))
    n = sum(len(v) for v in Handler.store.data.values())
    print(f"Forage Log sync: http://{a.bind}:{a.port}  data={a.data}  records={n}  token={'yes' if a.token else 'no'}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
