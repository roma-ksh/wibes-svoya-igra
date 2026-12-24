"""Локальный сервер для «Своей игры» и именного баззера на телефонах.

Запуск из корня проекта:
    python3 game/server.py            # порт 8000
    python3 game/server.py --port 8080

Ссылки:
    игра:          http://<IP>:8000/
    ссылки игроков: http://<IP>:8000/links.html
    баззер:        http://<IP>:8000/b/<id>  (например /b/lesha)

У каждого игрока своя ссылка с его именем:
    lesha — Лёша, timur — Тимур, dasha — Даша, kolya — Коля,
    denis — Денис, vanya — Ваня, anna — Анна.

Телефоны и ноутбук должны быть в одной сети Wi-Fi.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

GAME_DIR = Path(__file__).resolve().parent
LOCK = threading.Lock()
ADMIN_KEY = os.environ.get('ADMIN_KEY', '').strip()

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

STATE = {
    "round": None,
    "label": None,          # подпись вопроса, например "Тестовая модель · 100"
    "question": None,       # {"text": "...", "category": "...", "value": 100}
    "answer": None,         # {"text": "...", "fact": "...", "meme": "..."}
    "revealed": False,      # показан ли правильный ответ игрокам
    "winner": None,         # id игрока, например "lesha"
    "winner_name": None,    # имя игрока, например "Лёша"
    "winner_time": None,
    "blocked": [],          # id игроков, которые уже ответили неверно в этом вопросе
    "scores": {},           # {"lesha": 300, ...}
    "board": None,          # снимок текущей доски для игроков
}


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
            return dict(STATE)

    def _is_admin(self):
        if not ADMIN_KEY:
            return True
        key = (self.headers.get("X-Admin-Key") or "").strip()
        if not key:
            # на случай ручного открытия в браузере
            from urllib.parse import urlparse, parse_qs
            key = (parse_qs(urlparse(self.path).query).get("key") or [""])[0].strip()
        return key == ADMIN_KEY

    def _origin(self):
        proto = self.headers.get("X-Forwarded-Proto") or "http"
        host = self.headers.get("Host") or "localhost"
        return f"{proto}://{host}"

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/health":
            self._json({"ok": True})
            return
        if path == "/api/state":
            self._json(self._state())
            return
        if path == "/api/admin/check":
            if self._is_admin():
                self._json({"ok": True})
            else:
                self._json({"ok": False, "error": "admin key required"}, status=401)
            return
        if path == "/api/participants":
            origin = self._origin()
            self._json({
                "participants": [
                    {**p, "url": f"{origin}/b/{p['id']}"} for p in PARTICIPANTS
                ]
            })
            return
        if path in ("/", "/index.html"):
            self.path = "/lobby.html"
        elif path == "/admin":
            self.path = "/index.html"
        elif path == "/links":
            self.path = "/links.html"
        elif path == "/buzzer":
            self.path = "/buzzer.html"
        elif path.startswith("/b/"):
            self.path = "/buzzer.html"
        super().do_GET()

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            data = {}

        path = self.path.split("?")[0]
        host_paths = {"/api/round", "/api/reveal", "/api/scores", "/api/board", "/api/block", "/api/reopen"}
        if path in host_paths and not self._is_admin():
            self._json({"error": "admin key required"}, status=403)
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
            self._json(self._state())
            return

        if path == "/api/board":
            board = data.get("board")
            with LOCK:
                if isinstance(board, dict):
                    STATE["board"] = board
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
            self._json(self._state())
            return

        if path == "/api/buzz":
            user_id = str(data.get("user") or data.get("team") or "")
            round_id = data.get("round")
            with LOCK:
                if (STATE["round"] is not None and round_id == STATE["round"]
                        and STATE["winner"] is None and user_id in BY_ID
                        and user_id not in STATE["blocked"]):
                    STATE["winner"] = user_id
                    STATE["winner_name"] = BY_ID[user_id]
                    STATE["winner_time"] = time.time()
            self._json(self._state())
            return

        if path == "/api/block":
            user_id = str(data.get("user") or "")
            round_id = data.get("round")
            with LOCK:
                if STATE["round"] is not None and round_id == STATE["round"] and user_id in BY_ID:
                    if user_id not in STATE["blocked"]:
                        STATE["blocked"].append(user_id)
            self._json(self._state())
            return

        if path == "/api/reopen":
            round_id = data.get("round")
            with LOCK:
                if round_id == STATE["round"]:
                    STATE["winner"] = None
                    STATE["winner_name"] = None
                    STATE["winner_time"] = None
            self._json(self._state())
            return

        self._json({"error": "not found"}, status=404)


def main() -> int:
    parser = argparse.ArgumentParser(description="Сервер Своей игры и именного баззера")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args()

    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    public = (os.environ.get("RENDER_EXTERNAL_URL") or "").rstrip("/")
    if public:
        base = public
    else:
        base = f"http://{get_local_ip()}:{args.port}"
    print("=" * 60)
    print("  Своя игра · Wibes QA Regress · Итоги 2026")
    print("=" * 60)
    print(f"  Админка/игра:    {base}/admin")
    print(f"  Экран игрока:    {base}/")
    print(f"  Ссылки игрокам:  {base}/links")
    print("  Именные баззеры:")
    for p in PARTICIPANTS:
        print(f"    {p['name']:<7} {base}/b/{p['id']}")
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
