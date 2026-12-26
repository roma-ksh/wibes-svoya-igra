"""Сервер «Своей игры» Wibes QA Regress.

Модель: комнаты + cookie-сессии ведущего и игроков.
    /              — лендинг «Начать игру» (или редирект в админку, если ведущий уже вошёл)
    /r/<code>      — ссылка комнаты: ожидание настройки / вход по имени / вход ведущего по PIN
    /play          — экран игрока (доска, вопрос, кнопка ОТВЕТ)
    /admin         — админка и поле ведущего

Переменные окружения:
    STATE_FILE — путь к state.json (по умолчанию game/data/state.json)
    PORT       — порт (по умолчанию 8000)
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import secrets
import socket
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

GAME_DIR = Path(__file__).resolve().parent
LOCK = threading.RLock()

STATE_FILE = Path(os.environ.get("STATE_FILE") or (GAME_DIR / "data" / "state.json"))
IMAGES_DIR = STATE_FILE.parent / "images"

VALUES = ("100", "200", "300", "400", "500")
TEAM_COLORS = ["#bde5c5", "#00c3d0", "#ffcc00", "#ff2d55", "#34c759", "#a78bfa", "#ff9f43"]
COOKIE_HOST = "qa_host"
COOKIE_PLAYER = "qa_player"
COOKIE_MAX_AGE = 60 * 60 * 24 * 30
STATIC_FILES = {"/bg.svg", "/logo.svg", "/styles.css", "/app.js"}
PIN_MAX_FAILS = 5
PIN_LOCK_SECONDS = 600

STATE = {"rooms": {}}
PIN_ATTEMPTS = {}


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _pin_hash(salt: bytes, pin: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, 120000).hex()


def _blank_game() -> dict:
    return {
        "round": None,
        "label": None,
        "question": None,
        "answer": None,
        "revealed": False,
        "winner": None,
        "winner_name": None,
        "winner_time": None,
        "blocked": [],
        "board": None,
        "break": None,
    }


def _blank_content() -> dict:
    return {
        "title": "Своя игра",
        "rounds": [
            {
                "id": "round-" + secrets.token_hex(4),
                "name": "Раунд 1",
                "subtitle": "",
                "categories": [],
            }
        ],
    }


def _norm_questions(qs) -> dict:
    out = {}
    src_qs = qs if isinstance(qs, dict) else {}
    for value in VALUES:
        src = src_qs.get(value) or src_qs.get(int(value)) or {}
        if not isinstance(src, dict):
            src = {}
        out[value] = {
            "q": str(src.get("q") or ""),
            "a": str(src.get("a") or ""),
            "image": str(src.get("image") or ""),
        }
    return out


def _normalize_content(raw) -> dict:
    if not isinstance(raw, dict) or not isinstance(raw.get("rounds"), list) or not raw.get("rounds"):
        return _blank_content()
    title = str(raw.get("title") or "Своя игра")[:200]
    rounds = []
    for ri, r in enumerate(raw["rounds"]):
        if not isinstance(r, dict):
            continue
        cats = []
        raw_cats = r.get("categories") if isinstance(r.get("categories"), list) else []
        for ci, c in enumerate(raw_cats):
            if not isinstance(c, dict):
                continue
            cats.append({
                "id": str(c.get("id") or f"cat-{ri + 1}-{ci + 1}-{secrets.token_hex(3)}"),
                "title": str(c.get("title") or f"Тема {ci + 1}"),
                "color": str(c.get("color") or TEAM_COLORS[ci % len(TEAM_COLORS)]),
                "questions": _norm_questions(c.get("questions")),
            })
        rounds.append({
            "id": str(r.get("id") or f"round-{ri + 1}-{secrets.token_hex(3)}"),
            "name": str(r.get("name") or f"Раунд {ri + 1}"),
            "subtitle": str(r.get("subtitle") or ""),
            "categories": cats,
        })
    if not rounds:
        return _blank_content()
    return {"title": title, "rounds": rounds}


def _load_state_file():
    if not STATE_FILE.exists():
        return
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        rooms = data.get("rooms") if isinstance(data, dict) else None
        if isinstance(rooms, dict):
            with LOCK:
                STATE["rooms"] = rooms
    except Exception:
        pass


def save_state():
    with LOCK:
        snap = json.loads(json.dumps(STATE, ensure_ascii=False))
        try:
            STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = STATE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, STATE_FILE)
        except Exception:
            pass


_load_state_file()


def _new_room_code() -> str:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    for _ in range(100):
        code = "".join(secrets.choice(alphabet) for _ in range(6))
        if code not in STATE["rooms"]:
            return code
    return secrets.token_hex(4)


def _create_room(content=None):
    code = _new_room_code()
    host_secret = secrets.token_urlsafe(24)
    room = {
        "code": code,
        "createdAt": time.time(),
        "status": "setup",
        "hostHashes": [_sha(host_secret)],
        "pinSalt": None,
        "pinHash": None,
        "content": _normalize_content(content) if content else _blank_content(),
        "players": {},
        "scores": {},
        "hostState": {"opened": [], "currentRound": 0},
        "game": _blank_game(),
    }
    with LOCK:
        STATE["rooms"][code] = room
        save_state()
    return room, host_secret


def _room_state(room) -> dict:
    with LOCK:
        game = room.get("game") if isinstance(room.get("game"), dict) else _blank_game()
        out = dict(game)
        out["blocked"] = list(game.get("blocked") or [])
        players = room.get("players") if isinstance(room.get("players"), dict) else {}
        out["players"] = [{"id": p["id"], "name": p["name"]} for p in players.values()]
        scores = room.get("scores") if isinstance(room.get("scores"), dict) else {}
        out["scores"] = {pid: int(scores.get(pid, 0) or 0) for pid in players}
        out["room"] = {"code": room.get("code"), "status": room.get("status")}
        return out


def _admin_room_payload(room, origin: str) -> dict:
    with LOCK:
        players = room.get("players") if isinstance(room.get("players"), dict) else {}
        scores = room.get("scores") if isinstance(room.get("scores"), dict) else {}
        host_state = room.get("hostState") if isinstance(room.get("hostState"), dict) else {}
        content = room.get("content") if isinstance(room.get("content"), dict) else _blank_content()
        return {
            "code": room.get("code"),
            "status": room.get("status") or "setup",
            "link": f"{origin}/r/{room.get('code')}",
            "pinSet": bool(room.get("pinHash")),
            "content": json.loads(json.dumps(content, ensure_ascii=False)),
            "players": [{"id": p["id"], "name": p["name"]} for p in players.values()],
            "scores": {pid: int(scores.get(pid, 0) or 0) for pid in players},
            "hostState": {
                "opened": list(host_state.get("opened") or []),
                "currentRound": int(host_state.get("currentRound") or 0),
            },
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

    def end_headers(self):
        for cookie_header in getattr(self, "_pending_cookies", []):
            self.send_header("Set-Cookie", cookie_header)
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

    def _redirect(self, location: str, status=302):
        self.send_response(status)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _serve_page(self, name: str):
        self.path = name
        super().do_GET()

    def _query(self, name):
        from urllib.parse import parse_qs
        return (parse_qs(urlparse(self.path).query).get(name) or [""])[0].strip()

    def _origin(self) -> str:
        proto = self.headers.get("X-Forwarded-Proto") or "http"
        host = self.headers.get("Host") or "localhost"
        return f"{proto}://{host}"

    def _client_ip(self) -> str:
        xff = self.headers.get("X-Forwarded-For") or ""
        if xff:
            return xff.split(",")[0].strip()
        return self.client_address[0] if self.client_address else "unknown"

    def _cookie_value(self, name: str) -> str:
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return unquote(v.strip())
        return ""

    def _set_cookie(self, name: str, value: str, max_age: int = COOKIE_MAX_AGE):
        parts = [
            f"{name}={quote(value, safe='')}",
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            f"Max-Age={max_age}",
        ]
        if (self.headers.get("X-Forwarded-Proto") or "") == "https" or os.environ.get("COOKIE_SECURE") == "1":
            parts.append("Secure")
        self._pending_cookies.append("; ".join(parts))

    def _host_room(self, code=None):
        raw = self._cookie_value(COOKIE_HOST)
        if not raw:
            return None
        room_code, _, secret = raw.partition(":")
        if not room_code or not secret:
            return None
        if code is not None and room_code != code:
            return None
        with LOCK:
            room = STATE["rooms"].get(room_code)
            if not isinstance(room, dict):
                return None
            digest = _sha(secret)
            hashes = room.get("hostHashes") if isinstance(room.get("hostHashes"), list) else []
            for stored in hashes:
                if isinstance(stored, str) and secrets.compare_digest(digest, stored):
                    return room
        return None

    def _player_session(self, code=None):
        raw = self._cookie_value(COOKIE_PLAYER)
        if not raw:
            return None
        room_code, player_id, secret = (raw.split(":", 2) + ["", ""])[:3]
        if not room_code or not player_id or not secret:
            return None
        if code is not None and room_code != code:
            return None
        with LOCK:
            room = STATE["rooms"].get(room_code)
            if not isinstance(room, dict):
                return None
            players = room.get("players") if isinstance(room.get("players"), dict) else {}
            player = players.get(player_id)
            if not isinstance(player, dict):
                return None
            if not secrets.compare_digest(_sha(secret), str(player.get("sessionHash") or "")):
                return None
            return room, player

    def _auth_room(self):
        role_hint = (self.headers.get("X-Role") or "").strip().lower()
        if role_hint == "player":
            ps = self._player_session()
            if ps:
                return ps[0], "player", ps[1]
        room = self._host_room()
        if room:
            return room, "host", None
        ps = self._player_session()
        if ps:
            return ps[0], "player", ps[1]
        return None, None, None

    def _require_host(self):
        room = self._host_room()
        if not room:
            self._json({"error": "host auth required"}, status=401)
        return room

    def do_GET(self):
        self._pending_cookies = []
        parsed = urlparse(self.path)
        path = parsed.path

        if path.startswith("/img/"):
            name = path[len("/img/"):]
            if not re.match(r"^[a-zA-Z0-9_-]+\.(png|jpg|jpeg|webp|gif)$", name):
                self._json({"error": "not found"}, status=404)
                return
            fp = IMAGES_DIR / name
            if not fp.exists():
                self._json({"error": "not found"}, status=404)
                return
            ext = name.rsplit(".", 1)[1].lower()
            ctype = {
                "png": "image/png",
                "jpg": "image/jpeg",
                "jpeg": "image/jpeg",
                "webp": "image/webp",
                "gif": "image/gif",
            }.get(ext, "application/octet-stream")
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

        if path == "/api/session":
            room = self._host_room()
            ps = self._player_session()
            self._json({
                "host": room.get("code") if room else None,
                "player": {"room": ps[0].get("code"), "id": ps[1]["id"], "name": ps[1]["name"]} if ps else None,
            })
            return

        if path == "/api/admin/room":
            room = self._require_host()
            if not room:
                return
            self._json(_admin_room_payload(room, self._origin()))
            return

        if path == "/api/me":
            ps = self._player_session()
            if not ps:
                self._json({"error": "player auth required"}, status=401)
                return
            room, player = ps
            self._json({"id": player["id"], "name": player["name"], "room": room["code"]})
            return

        if path == "/api/state":
            room, role, _ = self._auth_room()
            if not room:
                self._json({"error": "auth required"}, status=401)
                return
            self._json(_room_state(room))
            return

        m = re.match(r"^/api/room/([A-Za-z0-9_-]+)$", path)
        if m:
            code = m.group(1)
            with LOCK:
                room = STATE["rooms"].get(code)
            if not room:
                self._json({"error": "Комната не найдена"}, status=404)
                return
            self._json({"code": code, "status": room.get("status") or "setup"})
            return

        if path == "/":
            if self._host_room():
                self._redirect("/admin")
                return
            if self._player_session():
                self._redirect("/play")
                return
            self._serve_page("/lobby.html")
            return

        if path in ("/admin", "/admin/"):
            if not self._host_room():
                self._redirect("/")
                return
            self._serve_page("/index.html")
            return

        m = re.match(r"^/r/([A-Za-z0-9_-]+)/?$", path)
        if m:
            code = m.group(1)
            with LOCK:
                exists = code in STATE["rooms"]
            if not exists:
                self._serve_page("/lobby.html")
                return
            if self._host_room(code):
                self._redirect("/admin")
                return
            if self._player_session(code):
                self._serve_page("/buzzer.html")
                return
            self._serve_page("/lobby.html")
            return

        if path in ("/play", "/play/"):
            if self._player_session():
                self._serve_page("/buzzer.html")
                return
            self._redirect("/")
            return

        if path in ("/index.html",):
            self._redirect("/admin")
            return
        if path in ("/lobby.html", "/login"):
            self._redirect("/")
            return
        if path in ("/buzzer.html",):
            self._redirect("/play")
            return
        if path in ("/links", "/links.html"):
            self._redirect("/admin")
            return

        if path in STATIC_FILES:
            self.path = path
            super().do_GET()
            return

        self._json({"error": "not found"}, status=404)

    def do_POST(self):
        self._pending_cookies = []
        length = int(self.headers.get("Content-Length") or 0)
        if length > 8_000_000:
            self._json({"error": "request too large"}, status=413)
            return
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            data = {}
        if not isinstance(data, dict):
            data = {}

        path = urlparse(self.path).path

        if path == "/api/rooms":
            room, host_secret = _create_room(data.get("content"))
            self._set_cookie(COOKIE_HOST, f"{room['code']}:{host_secret}")
            self._json(_admin_room_payload(room, self._origin()))
            return

        m = re.match(r"^/api/room/([A-Za-z0-9_-]+)/join$", path)
        if m:
            code = m.group(1)
            name = str(data.get("name") or "").strip()
            if not name:
                self._json({"error": "Введи имя"}, status=400)
                return
            with LOCK:
                room = STATE["rooms"].get(code)
                if not room:
                    self._json({"error": "Комната не найдена"}, status=404)
                    return
                if (room.get("status") or "setup") != "open":
                    self._json({"error": "Игра ещё настраивается"}, status=409)
                    return
                player_id = "p" + secrets.token_hex(4)
                session_secret = secrets.token_urlsafe(18)
                room.setdefault("players", {})[player_id] = {
                    "id": player_id,
                    "name": name,
                    "joinedAt": time.time(),
                    "sessionHash": _sha(session_secret),
                }
                room.setdefault("scores", {}).setdefault(player_id, 0)
                save_state()
            self._set_cookie(COOKIE_PLAYER, f"{code}:{player_id}:{session_secret}")
            self._json({"ok": True, "player": {"id": player_id, "name": name}, "room": code})
            return

        m = re.match(r"^/api/room/([A-Za-z0-9_-]+)/host-login$", path)
        if m:
            code = m.group(1)
            with LOCK:
                room = STATE["rooms"].get(code)
                if not room:
                    self._json({"error": "Комната не найдена"}, status=404)
                    return
                if not room.get("pinHash") or not room.get("pinSalt"):
                    self._json({"error": "PIN ведущего не задан"}, status=409)
                    return
            key = (code, self._client_ip())
            now = time.time()
            with LOCK:
                entry = PIN_ATTEMPTS.get(key) or {"fails": 0, "locked_until": 0}
                if entry.get("locked_until", 0) > now:
                    retry = int(entry["locked_until"] - now) + 1
                    self._json(
                        {"error": f"Слишком много попыток. Попробуйте через {retry} сек."},
                        status=429,
                    )
                    return
                pin = str(data.get("pin") or "").strip()
                try:
                    expected = _pin_hash(bytes.fromhex(room["pinSalt"]), pin)
                    ok = secrets.compare_digest(expected, str(room["pinHash"]))
                except Exception:
                    ok = False
                if not ok:
                    entry["fails"] = int(entry.get("fails", 0)) + 1
                    if entry["fails"] >= PIN_MAX_FAILS:
                        entry["fails"] = 0
                        entry["locked_until"] = now + PIN_LOCK_SECONDS
                        PIN_ATTEMPTS[key] = entry
                        self._json(
                            {"error": "Слишком много попыток. Попробуйте через 10 минут."},
                            status=429,
                        )
                        return
                    PIN_ATTEMPTS[key] = entry
                    self._json({"error": "Неверный PIN"}, status=401)
                    return
                PIN_ATTEMPTS.pop(key, None)
                host_secret = secrets.token_urlsafe(24)
                hashes = room.get("hostHashes") if isinstance(room.get("hostHashes"), list) else []
                hashes = [h for h in hashes if isinstance(h, str)]
                hashes.append(_sha(host_secret))
                room["hostHashes"] = hashes[-20:]
                save_state()
            self._set_cookie(COOKIE_HOST, f"{code}:{host_secret}")
            self._json({"ok": True, "role": "host", "code": code})
            return

        # Всё ниже — только для ведущего своей комнаты.
        host_only_prefixes = (
            "/api/admin/",
            "/api/upload-image",
            "/api/round",
            "/api/reveal",
            "/api/scores",
            "/api/board",
            "/api/block",
            "/api/reopen",
            "/api/break",
        )
        is_host_path = path.startswith(host_only_prefixes) or path == "/api/buzz"
        room = None
        if is_host_path:
            room = self._host_room()
            if path != "/api/buzz" and not room:
                self._json({"error": "host auth required"}, status=401)
                return

        if path == "/api/admin/content":
            with LOCK:
                room["content"] = _normalize_content(data.get("content"))
                save_state()
            self._json({"ok": True})
            return

        if path == "/api/admin/pin":
            pin = str(data.get("pin") or "").strip()
            if not re.fullmatch(r"\d{4,6}", pin):
                self._json({"error": "PIN — 4–6 цифр"}, status=400)
                return
            with LOCK:
                salt = secrets.token_bytes(16)
                room["pinSalt"] = salt.hex()
                room["pinHash"] = _pin_hash(salt, pin)
                save_state()
            self._json({"ok": True, "pinSet": True})
            return

        if path == "/api/admin/open":
            with LOCK:
                if not room.get("pinHash"):
                    self._json({"error": "Сначала задайте PIN ведущего"}, status=409)
                    return
                room["status"] = "open"
                save_state()
                payload = _admin_room_payload(room, self._origin())
            self._json(payload)
            return

        if path == "/api/admin/reset":
            with LOCK:
                room["scores"] = {}
                room["hostState"] = {"opened": [], "currentRound": 0}
                room["game"] = _blank_game()
                save_state()
            self._json({"ok": True})
            return

        if path == "/api/upload-image":
            data_url = str(data.get("data") or "")
            m = re.match(r"^data:image/(png|jpe?g|webp|gif);base64,(.+)$", data_url, re.S)
            if not m:
                self._json({"error": "invalid image"}, status=400)
                return
            if len(data_url) > 6_000_000:
                self._json({"error": "image too large"}, status=413)
                return
            ext = {"jpeg": "jpg", "jpg": "jpg", "png": "png", "webp": "webp", "gif": "gif"}[m.group(1).lower()]
            try:
                img_raw = base64.b64decode(m.group(2))
            except Exception:
                self._json({"error": "invalid base64"}, status=400)
                return
            IMAGES_DIR.mkdir(parents=True, exist_ok=True)
            name = f"{secrets.token_hex(8)}.{ext}"
            (IMAGES_DIR / name).write_bytes(img_raw)
            self._json({"url": f"/img/{name}"})
            return

        if path == "/api/break":
            payload = data.get("break")
            with LOCK:
                game = room["game"]
                if isinstance(payload, dict) and payload.get("active"):
                    game["break"] = {
                        "active": True,
                        "mode": str(payload.get("mode") or "roundComplete"),
                        "kicker": str(payload.get("kicker") or ""),
                        "title": str(payload.get("title") or "Перерыв"),
                        "text": str(payload.get("text") or ""),
                        "isLast": bool(payload.get("isLast")),
                    }
                else:
                    game["break"] = None
                save_state()
                state = _room_state(room)
            self._json(state)
            return

        if path == "/api/round":
            new_round = data.get("round")
            label = data.get("label")
            question = data.get("question")
            with LOCK:
                game = room["game"]
                if new_round != game.get("round"):
                    game["winner"] = None
                    game["winner_name"] = None
                    game["winner_time"] = None
                    game["blocked"] = []
                    game["answer"] = None
                    game["revealed"] = False
                game["round"] = new_round
                if new_round is not None:
                    game["label"] = label if isinstance(label, str) else None
                    if isinstance(question, dict):
                        game["question"] = {
                            "text": str(question.get("text") or ""),
                            "category": str(question.get("category") or ""),
                            "value": question.get("value"),
                            "image": str(question.get("image") or ""),
                        }
                    else:
                        game["question"] = None
                else:
                    game["label"] = None
                    game["question"] = None
                    game["answer"] = None
                    game["revealed"] = False
                    game["winner"] = None
                    game["winner_name"] = None
                    game["winner_time"] = None
                    game["blocked"] = []
                save_state()
                state = _room_state(room)
            self._json(state)
            return

        if path == "/api/reveal":
            round_id = data.get("round")
            revealed = bool(data.get("revealed"))
            answer = data.get("answer")
            with LOCK:
                game = room["game"]
                if round_id == game.get("round"):
                    game["revealed"] = revealed
                    if revealed and isinstance(answer, dict):
                        game["answer"] = {"text": str(answer.get("text") or "")}
                save_state()
                state = _room_state(room)
            self._json(state)
            return

        if path == "/api/board":
            board = data.get("board")
            host_state = data.get("hostState")
            with LOCK:
                if isinstance(board, dict):
                    room["game"]["board"] = board
                if isinstance(host_state, dict):
                    opened = host_state.get("opened")
                    try:
                        current_round = int(host_state.get("currentRound") or 0)
                    except (TypeError, ValueError):
                        current_round = 0
                    room["hostState"] = {
                        "opened": [str(x) for x in opened] if isinstance(opened, list) else [],
                        "currentRound": max(0, current_round),
                    }
                save_state()
                state = _room_state(room)
            self._json(state)
            return

        if path == "/api/scores":
            scores = data.get("scores")
            with LOCK:
                if isinstance(scores, dict):
                    cleaned = {}
                    players = room.get("players") if isinstance(room.get("players"), dict) else {}
                    for k, v in scores.items():
                        if str(k) not in players:
                            continue
                        try:
                            cleaned[str(k)] = int(v)
                        except (TypeError, ValueError):
                            pass
                    room["scores"] = cleaned
                save_state()
                state = _room_state(room)
            self._json(state)
            return

        if path == "/api/buzz":
            ps = self._player_session()
            if room and not ps:
                user_id = str(data.get("user") or "")
                target_room = room
            elif ps and not data.get("user"):
                target_room, player = ps
                user_id = str(player.get("id") or "")
            elif room:
                user_id = str(data.get("user") or "")
                target_room = room
            else:
                self._json({"error": "auth required"}, status=401)
                return
            round_id = data.get("round")
            with LOCK:
                game = target_room["game"]
                players = target_room.get("players") if isinstance(target_room.get("players"), dict) else {}
                if (
                    game.get("round") is not None
                    and round_id == game.get("round")
                    and game.get("winner") is None
                    and user_id in players
                    and user_id not in (game.get("blocked") or [])
                ):
                    game["winner"] = user_id
                    game["winner_name"] = players[user_id].get("name") or ""
                    game["winner_time"] = time.time()
                save_state()
                state = _room_state(target_room)
            self._json(state)
            return

        if path == "/api/block":
            user_id = str(data.get("user") or "")
            round_id = data.get("round")
            with LOCK:
                game = room["game"]
                if game.get("round") is not None and round_id == game.get("round") and user_id in (room.get("players") or {}):
                    if user_id not in game["blocked"]:
                        game["blocked"].append(user_id)
                save_state()
                state = _room_state(room)
            self._json(state)
            return

        if path == "/api/reopen":
            round_id = data.get("round")
            with LOCK:
                game = room["game"]
                if round_id == game.get("round"):
                    game["winner"] = None
                    game["winner_name"] = None
                    game["winner_time"] = None
                save_state()
                state = _room_state(room)
            self._json(state)
            return

        self._json({"error": "not found"}, status=404)


def main() -> int:
    parser = argparse.ArgumentParser(description="Сервер Своей игры Wibes QA Regress")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args()

    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    public = (os.environ.get("RENDER_EXTERNAL_URL") or "").rstrip("/")
    base = public if public else f"http://{get_local_ip()}:{args.port}"
    print("=" * 60)
    print("  Своя игра · Wibes QA Regress · Итоги 2026")
    print("=" * 60)
    print(f"  Создать игру: {base}/")
    print(f"  Админка:      {base}/admin")
    print(f"  Локально:     http://localhost:{args.port}/")
    print("  Ctrl+C — остановить")
    print("=" * 60)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nОстановлено")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
