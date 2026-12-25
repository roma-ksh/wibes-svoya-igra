"""Сервер «Своей игры» Wibes QA Regress.

Запуск из корня проекта:
    python3 game/server.py            # порт 8000
    python3 game/server.py --port 8080

Страницы:
    /        — вход игрока по токену
    /play    — экран игрока (доска, вопрос, кнопка ОТВЕТ)
    /admin   — админка и поле ведущего
    /links   — именные токены и ссылки (только для ведущего)

Переменные окружения:
    ADMIN_KEY       — код ведущего (если задан, защищает /admin, /links и API ведущего)
    TOKEN_SECRET    — секрет для стабильных токенов игроков (по умолчанию = ADMIN_KEY)
    PORT            — порт (по умолчанию 8000)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import socket
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

GAME_DIR = Path(__file__).resolve().parent
LOCK = threading.Lock()
ADMIN_KEY = os.environ.get("ADMIN_KEY", "").strip()
TOKEN_SECRET = os.environ.get("TOKEN_SECRET", "").strip() or ADMIN_KEY

PARTICIPANTS = [
    {"id": "lesha", "name": "Лёша"},
    {"id": "timur", "name": "Тимур"},
    {"id": "dasha", "name": "Даша"},
    {"id": "kolya", "name": "Коля"},
    {"id": "denis", "name": "Денис"},
    {"id": "vanya", "name": "Ваня"},
    {"id": "anna", "name": "Анна"},
]
BY_ID = {p["id"]: p["name"] for p in PARTICIPANTS}


def build_tokens() -> dict:
    """Токены игроков: стабильные от секрета или сохранённые локально в .tokens.json."""
    if TOKEN_SECRET:
        out = {}
        for p in PARTICIPANTS:
            digest = hashlib.sha256(f"{TOKEN_SECRET}:{p['id']}".encode()).hexdigest()[:6]
            out[p["id"]] = f"{p['id']}-{digest}"
        return out

    path = GAME_DIR / ".tokens.json"
    data = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}
    changed = False
    for p in PARTICIPANTS:
        tok = data.get(p["id"])
        if not isinstance(tok, str) or not tok.strip():
            data[p["id"]] = f"{p['id']}-{secrets.token_hex(3)}"
            changed = True
    if changed:
        try:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
    return {p["id"]: data[p["id"]] for p in PARTICIPANTS}


TOKENS = build_tokens()
TOKEN_TO_ID = {tok: pid for pid, tok in TOKENS.items()}

STATE_FILE = Path(os.environ.get("STATE_FILE") or (GAME_DIR / "data" / "state.json"))
IMAGES_DIR = STATE_FILE.parent / "images"

STATE = {
    "round": None,
    "label": None,
    "question": None,
    "answer": None,
    "revealed": False,
    "winner": None,
    "winner_name": None,
    "winner_time": None,
    "blocked": [],
    "scores": {},
    "board": None,
    "break": None,
}


def _load_state_file():
    if not STATE_FILE.exists():
        return
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            with LOCK:
                for key in STATE:
                    if key in data:
                        STATE[key] = data[key]
    except Exception:
        pass


def save_state():
    with LOCK:
        snap = dict(STATE)
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, STATE_FILE)
    except Exception:
        pass


_load_state_file()


def get_local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(GAME_DIR), **kwargs)

    def log_message(self, fmt, *args):
        pass

    def end_headers(self):
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-store, max-age=0")
        super().end_headers()

    def _json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _state(self):
        with LOCK:
            state = dict(STATE)
        state["players"] = [{"id": p["id"], "name": p["name"]} for p in PARTICIPANTS]
        return state

    def _query(self, name):
        return (parse_qs(urlparse(self.path).query).get(name) or [""])[0].strip()

    def _is_admin(self):
        if not ADMIN_KEY:
            return True
        key = (self.headers.get("X-Admin-Key") or "").strip() or self._query("key")
        return key == ADMIN_KEY

    def _player_id_from_token(self):
        tok = (self.headers.get("X-Player-Token") or "").strip() or self._query("token")
        return TOKEN_TO_ID.get(tok)

    def _origin(self):
        proto = self.headers.get("X-Forwarded-Proto") or "http"
        host = self.headers.get("Host") or "localhost"
        return f"{proto}://{host}"

    def do_GET(self):
        path = self.path.split("?")[0]

        if path.startswith("/img/"):
            name = path[len("/img/"):]
            import re
            if not re.match(r"^[a-zA-Z0-9_-]+\.(png|jpg|jpeg|webp|gif)$", name):
                self._json({"error": "not found"}, status=404)
                return
            fp = IMAGES_DIR / name
            if not fp.exists():
                self._json({"error": "not found"}, status=404)
                return
            ext = name.rsplit(".", 1)[1].lower()
            ctype = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}.get(ext, "application/octet-stream")
            data = fp.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/health":
            self._json({"ok": True})
            return

        if path == "/api/admin/check":
            if self._is_admin():
                self._json({"ok": True})
            else:
                self._json({"ok": False, "error": "admin key required"}, status=401)
            return

        if path == "/api/admin/links":
            if not self._is_admin():
                self._json({"error": "admin key required"}, status=403)
                return
            origin = self._origin()
            self._json({
                "login_url": f"{origin}/",
                "participants": [
                    {
                        "id": p["id"],
                        "name": p["name"],
                        "token": TOKENS[p["id"]],
                        "url": f"{origin}/",
                        "play_url": f"{origin}/play",
                    }
                    for p in PARTICIPANTS
                ],
            })
            return

        if path == "/api/me":
            pid = self._player_id_from_token()
            if not pid:
                self._json({"error": "token required"}, status=401)
                return
            self._json({"id": pid, "name": BY_ID[pid]})
            return

        if path == "/api/state":
            if not (self._is_admin() or self._player_id_from_token()):
                self._json({"error": "auth required"}, status=401)
                return
            self._json(self._state())
            return

        if path in ("/", "/index.html", "/login") or path.startswith("/b/"):
            self.path = "/lobby.html"
        elif path in ("/play", "/buzzer"):
            self.path = "/buzzer.html"
        elif path == "/admin":
            self.path = "/index.html"
        elif path in ("/links", "/links.html"):
            self.path = "/links.html"
        super().do_GET()

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            data = {}

        path = self.path.split("?")[0]

        if path == "/api/auth":
            token = str(data.get("token") or "").strip()
            if ADMIN_KEY and token == ADMIN_KEY:
                self._json({"ok": True, "role": "admin", "name": "Ведущий"})
                return
            pid = TOKEN_TO_ID.get(token)
            if pid:
                self._json({"ok": True, "role": "player", "id": pid, "name": BY_ID[pid]})
            else:
                self._json({"ok": False, "error": "Неверный токен"}, status=401)
            return

        host_paths = {"/api/round", "/api/reveal", "/api/scores", "/api/board", "/api/block", "/api/reopen", "/api/break", "/api/upload-image"}
        if path in host_paths and not self._is_admin():
            self._json({"error": "admin key required"}, status=403)
            return

        if path == "/api/upload-image":
            data_url = str(data.get("data") or "")
            import base64, re
            m = re.match(r"^data:image/(png|jpe?g|webp|gif);base64,(.+)$", data_url, re.S)
            if not m:
                self._json({"error": "invalid image"}, status=400)
                return
            if len(data_url) > 6_000_000:
                self._json({"error": "image too large"}, status=413)
                return
            ext = {"jpeg": "jpg", "jpg": "jpg", "png": "png", "webp": "webp", "gif": "gif"}[m.group(1).lower()]
            try:
                raw = base64.b64decode(m.group(2))
            except Exception:
                self._json({"error": "invalid base64"}, status=400)
                return
            IMAGES_DIR.mkdir(parents=True, exist_ok=True)
            name = f"{secrets.token_hex(8)}.{ext}"
            (IMAGES_DIR / name).write_bytes(raw)
            self._json({"url": f"/img/{name}"})
            return

        if path == "/api/break":
            payload = data.get("break")
            with LOCK:
                if isinstance(payload, dict) and payload.get("active"):
                    STATE["break"] = {
                        "active": True,
                        "mode": str(payload.get("mode") or "roundComplete"),
                        "kicker": str(payload.get("kicker") or ""),
                        "title": str(payload.get("title") or "Перерыв"),
                        "text": str(payload.get("text") or ""),
                        "isLast": bool(payload.get("isLast")),
                    }
                else:
                    STATE["break"] = None
            save_state()
            self._json(self._state())
            return

        if path == "/api/round":
            new_round = data.get("round")
            label = data.get("label")
            question = data.get("question")
            with LOCK:
                if new_round != STATE["round"]:
                    STATE["winner"] = None
                    STATE["winner_name"] = None
                    STATE["winner_time"] = None
                    STATE["blocked"] = []
                    STATE["answer"] = None
                    STATE["revealed"] = False
                STATE["round"] = new_round
                if new_round is not None:
                    STATE["label"] = label if isinstance(label, str) else None
                    if isinstance(question, dict):
                        STATE["question"] = {
                            "text": str(question.get("text") or ""),
                            "category": str(question.get("category") or ""),
                            "value": question.get("value"),
                            "image": str(question.get("image") or ""),
                        }
                    else:
                        STATE["question"] = None
                else:
                    STATE["label"] = None
                    STATE["question"] = None
                    STATE["answer"] = None
                    STATE["revealed"] = False
                    STATE["winner"] = None
                    STATE["winner_name"] = None
                    STATE["winner_time"] = None
                    STATE["blocked"] = []
            save_state()
            self._json(self._state())
            return

        if path == "/api/reveal":
            round_id = data.get("round")
            revealed = bool(data.get("revealed"))
            answer = data.get("answer")
            with LOCK:
                if round_id == STATE["round"]:
                    STATE["revealed"] = revealed
                    if revealed and isinstance(answer, dict):
                        STATE["answer"] = {
                            "text": str(answer.get("text") or ""),
                            "fact": str(answer.get("fact") or ""),
                            "meme": str(answer.get("meme") or ""),
                        }
            save_state()
            self._json(self._state())
            return

        if path == "/api/board":
            board = data.get("board")
            with LOCK:
                if isinstance(board, dict):
                    STATE["board"] = board
            save_state()
            self._json(self._state())
            return

        if path == "/api/scores":
            scores = data.get("scores")
            with LOCK:
                if isinstance(scores, dict):
                    cleaned = {}
                    for k, v in scores.items():
                        try:
                            cleaned[str(k)] = int(v)
                        except (TypeError, ValueError):
                            pass
                    STATE["scores"] = cleaned
            save_state()
            self._json(self._state())
            return

        if path == "/api/buzz":
            player_id = self._player_id_from_token()
            user_id = player_id
            if not user_id and self._is_admin():
                # ручное нажатие ведущим в админке
                user_id = str(data.get("user") or "")
            if not player_id and not self._is_admin():
                self._json({"error": "token required"}, status=401)
                return
            round_id = data.get("round")
            with LOCK:
                if (STATE["round"] is not None and round_id == STATE["round"]
                        and STATE["winner"] is None and user_id in BY_ID
                        and user_id not in STATE["blocked"]):
                    STATE["winner"] = user_id
                    STATE["winner_name"] = BY_ID[user_id]
                    STATE["winner_time"] = time.time()
            save_state()
            self._json(self._state())
            return

        if path == "/api/block":
            user_id = str(data.get("user") or "")
            round_id = data.get("round")
            with LOCK:
                if STATE["round"] is not None and round_id == STATE["round"] and user_id in BY_ID:
                    if user_id not in STATE["blocked"]:
                        STATE["blocked"].append(user_id)
            save_state()
            self._json(self._state())
            return

        if path == "/api/reopen":
            round_id = data.get("round")
            with LOCK:
                if round_id == STATE["round"]:
                    STATE["winner"] = None
                    STATE["winner_name"] = None
                    STATE["winner_time"] = None
            save_state()
            self._json(self._state())
            return

        self._json({"error": "not found"}, status=404)


def main() -> int:
    parser = argparse.ArgumentParser(description="Сервер Своей игры и именного баззера")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args()

    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    public = (os.environ.get("RENDER_EXTERNAL_URL") or "").rstrip("/")
    base = public if public else f"http://{get_local_ip()}:{args.port}"
    print("=" * 60)
    print("  Своя игра · Wibes QA Regress · Итоги 2026")
    print("=" * 60)
    print(f"  Вход игрока:     {base}/")
    print(f"  Экран игрока:    {base}/play")
    print(f"  Админка:         {base}/admin")
    print(f"  Токены и ссылки: {base}/links")
    print(f"  Локально:        http://localhost:{args.port}/")
    if ADMIN_KEY:
        print("  Защита админки:  включена (код из ADMIN_KEY)")
    else:
        print("  Защита админки:  выключена (задай ADMIN_KEY в env, чтобы включить)")
    print("  Ctrl+C — остановить")
    print("=" * 60)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nОстановлено")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
