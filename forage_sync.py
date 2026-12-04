#!/usr/bin/env python3
"""Forage Log home sync server.

Serves the Forage Log app on your home network and keeps one shared copy of
the data that every phone/computer merges with (newest edit wins per record).
Standard library only - no installs needed.

    python3 forage_sync.py                      # http://<this-computer>:8765
    python3 forage_sync.py --port 8765 --token secret123

It also keeps itself up to date: every few hours it checks GitHub for a newer
version (version.txt) and installs it - with `git pull` if this folder is a git
copy, otherwise by downloading the files. Turn this off with --no-update.
"""
import argparse
import datetime
import json
import os
import hashlib
import io
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forage_predict  # noqa: E402  (predictions for the desktop widget)

COLLECTIONS = ("locations", "containers", "species", "finds", "records")
MAX_BODY = 50 * 1024 * 1024
KEEP_BACKUPS = 60
REPO = "Pronsutin/Foragelog"
UPDATE_EVERY = 6 * 3600


def read_version(root: Path) -> str:
    try:
        return (root / "version.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


class Updater(threading.Thread):
    """Checks GitHub now and then; app files update in place, and if the server
    script itself changed, the server restarts itself with the new code."""

    def __init__(self, root: Path):
        super().__init__(daemon=True)
        self.root = root
        self.status = "waiting for first check"

    def run(self):
        time.sleep(20)
        while True:
            try:
                self.check()
            except Exception as e:  # never let the updater take the server down
                self.status = f"update check failed: {e}"
                print(f"[update] {self.status}", flush=True)
            time.sleep(UPDATE_EVERY)

    def _code_hash(self):
        h = hashlib.sha256()
        for name in ("forage_sync.py", "forage_predict.py"):
            f = self.root / name
            h.update(f.read_bytes() if f.exists() else b"-")
        return h.hexdigest()

    @staticmethod
    def _hash_dir(folder):
        h = hashlib.sha256()
        if folder.exists():
            for f in sorted(folder.rglob("*")):
                if f.is_file():
                    h.update(str(f.relative_to(folder)).encode()); h.update(f.read_bytes())
        return h.hexdigest()

    def _upgrade_widget(self):
        # if the desktop widget is installed, install the new version over it (it shows after the next login)
        try:
            r = subprocess.run(["kpackagetool6", "-t", "Plasma/Applet", "-u", str(self.root / "plasmoid")],
                               capture_output=True, text=True, timeout=60)
            if r.returncode == 0:
                print("[update] desktop widget updated - it shows after the next login", flush=True)
        except (OSError, subprocess.SubprocessError):
            pass  # not KDE, or the widget isn't installed

    def _fetch(self, url, timeout=60):
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.read()

    def check(self):
        me = self.root / "forage_sync.py"
        before = self._code_hash()
        widget_before = self._hash_dir(self.root / "plasmoid")
        local = read_version(self.root)
        if (self.root / ".git").exists():
            r = subprocess.run(["git", "-C", str(self.root), "pull", "--ff-only", "-q"], capture_output=True, text=True, timeout=180)
            if r.returncode:
                self.status = "git pull failed: " + (r.stderr.strip() or r.stdout.strip())[:200]
                print(f"[update] {self.status}", flush=True)
                return
        else:
            remote = self._fetch(f"https://raw.githubusercontent.com/{REPO}/main/version.txt", 30).decode().strip()
            if remote and remote != local:
                z = zipfile.ZipFile(io.BytesIO(self._fetch(f"https://github.com/{REPO}/archive/refs/heads/main.zip", 120)))
                for name in z.namelist():
                    rel = name.split("/", 1)[1] if "/" in name else ""
                    if not rel or name.endswith("/"):
                        continue
                    if not (rel.startswith("app/") or rel.startswith("plasmoid/") or rel in ("forage_sync.py", "forage_predict.py", "version.txt", "README.md")):
                        continue
                    dest = self.root / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    tmp = dest.with_name(dest.name + ".new")
                    tmp.write_bytes(z.read(name))
                    os.replace(tmp, dest)
        new = read_version(self.root)
        Handler.version = new
        self.status = f"up to date (version {new or '?'}, checked {time.strftime('%d.%m.%Y %H:%M')})"
        if new != local:
            print(f"[update] updated {local or '?'} -> {new}", flush=True)
        if self._hash_dir(self.root / "plasmoid") != widget_before:
            self._upgrade_widget()
        if self._code_hash() != before:
            print("[update] server code changed - restarting", flush=True)
            os.execv(sys.executable, [sys.executable, str(me)] + sys.argv[1:])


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

    def snapshot(self) -> dict:
        with self.lock:
            return {c: list(self.data[c].values()) for c in COLLECTIONS}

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
    version: str = ""
    updater = None
    weather = None
    _widget_cache = (0, None, None)

    def _is_local(self):
        return self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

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
            return self._json(200, {"app": "foragelog", "ok": True, "tokenRequired": bool(self.token), "version": self.version,
                                    "update": self.updater.status if self.updater else "automatic updates are off"})
        if self.path.split("?")[0] == "/api/widget":
            # the desktop widget on this computer needs no token; other devices do
            if self.token and not self._is_local() and self.headers.get("X-Forage-Token", "") != self.token:
                return self._json(401, {"error": "bad token"})
            from urllib.parse import parse_qs, urlparse
            qs = parse_qs(urlparse(self.path).query)
            n_bets = max(1, min(10, int((qs.get("bets") or ["3"])[0])))
            n_places = max(1, min(10, int((qs.get("places") or ["3"])[0])))
            lang = (qs.get("lang") or ["en"])[0]
            lang = lang if lang in ("en", "fi") else "en"
            key = (n_bets, n_places, lang)
            t, k, cached = Handler._widget_cache
            if cached is None or k != key or time.time() - t > 60:
                try:
                    cached = forage_predict.widget_summary(self.store.snapshot(), self.weather, n_bets, n_places, lang)
                except Exception as e:
                    return self._json(500, {"error": f"could not work out the summary: {e}"})
                Handler._widget_cache = (time.time(), key, cached)
            return self._json(200, cached)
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
            Handler._widget_cache = (0, None, None)
        if changed:
            self.log_message("sync from %s: %d record(s) updated", payload.get("device") or "?", changed)
        return self._json(200, {"records": records, "changed": changed, "version": self.version,
                                "update": self.updater.status if self.updater else "automatic updates are off"})

    def log_message(self, fmt, *args):
        line = " ".join(map(str, args))
        if ("/api/sync" in line or "/api/widget" in line) and " 200 " in line:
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
    ap.add_argument("--no-update", action="store_true", help="don't check GitHub for new versions")
    ap.add_argument("--no-weather", action="store_true", help="don't fetch weather (the desktop widget then shows no conditions)")
    a = ap.parse_args()

    Handler.store = Store(a.data)
    Handler.token = a.token
    Handler.version = read_version(here)
    Handler.weather = forage_predict.Weather(a.data, Handler.store.snapshot)
    if not a.no_weather:
        Handler.weather.keep_fresh()
    if not a.no_update:
        Handler.updater = Updater(here)
        Handler.updater.start()
    srv = ThreadingHTTPServer((a.bind, a.port), partial(Handler, directory=str(a.app)))
    n = sum(len(v) for v in Handler.store.data.values())
    print(f"Forage Log sync: http://{a.bind}:{a.port}  data={a.data}  records={n}  token={'yes' if a.token else 'no'}  version={Handler.version or '?'}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
