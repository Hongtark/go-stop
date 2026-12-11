"""고스톱 게임 서버: 정적 파일 + 같은 Wi-Fi 2인 대전 중계.

실행:  python serve.py [포트]   (기본 8765, 같은 Wi-Fi의 모든 기기에서 접속 가능)

중계 방식 (표준 라이브러리만 사용):
  POST /net/create            -> {"room": "1234"}            방장
  POST /net/join  {"room"}    -> {"ok": true}                참가자
  POST /net/send  {"room","role","msgs":[...]}               상대 쪽 대기열에 추가
  GET  /net/poll?room=&role=&since=N                         새 메시지를 최대 20초까지 기다렸다가 받음
게임 규칙은 방장 브라우저가 진행하고, 서버는 메시지만 전달한다.
"""
import json
import socket
import os
import random
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
ROOM_TTL = 60 * 60 * 3  # 3시간 동안 아무도 없으면 방 삭제
ALLOWED_TOP = {"index.html", "assets", "favicon.ico", "sw.js", "manifest.webmanifest", ""}

lock = threading.Condition()
rooms = {}  # code -> {"q": {"host": [...], "guest": [...]}, "seq": {...}, "seen": {...}, "made": t}


def new_room():
    for _ in range(200):
        code = f"{random.randint(0, 9999):04d}"
        if code not in rooms:
            break
    rooms[code] = {"q": {"host": [], "guest": []}, "seq": {"host": 0, "guest": 0},
                   "seen": {"host": time.time(), "guest": 0}, "joined": False, "made": time.time()}
    return code


def lan_ip():
    # 이 PC의 Wi-Fi(사설망) 주소: UDP 소켓을 연결만 해서 알아냄 (실제 전송 없음)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def cleanup():
    now = time.time()
    for code in list(rooms):
        r = rooms[code]
        if now - max(r["seen"]["host"], r["seen"]["guest"], r["made"]) > ROOM_TTL:
            del rooms[code]


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def log_message(self, fmt, *args):  # 조용히
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1_000_000:
            return {}
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    # ---------- 정적 파일: index.html 과 assets/ 만 ----------
    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/net/poll":
            return self.poll(parse_qs(u.query))
        top = u.path.lstrip("/").split("/")[0]
        if top not in ALLOWED_TOP:
            return self.send_error(404)
        return super().do_GET()

    def do_HEAD(self):
        top = urlparse(self.path).path.lstrip("/").split("/")[0]
        if top not in ALLOWED_TOP:
            return self.send_error(404)
        return super().do_HEAD()

    # ---------- 중계 ----------
    def do_POST(self):
        u = urlparse(self.path)
        b = self._body()
        with lock:
            cleanup()
            if u.path == "/net/create":
                return self._json(200, {"room": new_room(), "addr": f"{lan_ip()}:{PORT}"})
            r = rooms.get(str(b.get("room", "")))
            if u.path == "/net/join":
                if not r:
                    return self._json(200, {"ok": False, "err": "방 번호를 찾을 수 없습니다"})
                if r["joined"] and time.time() - r["seen"]["guest"] < 15:
                    return self._json(200, {"ok": False, "err": "이미 다른 사람이 참가한 방입니다"})
                r["joined"] = True
                r["seen"]["guest"] = time.time()
                # 다시 참가하면 예전 메시지는 버린다
                r["q"]["guest"].clear()
                return self._json(200, {"ok": True, "since": r["seq"]["guest"]})
            if u.path == "/net/send":
                role = b.get("role")
                if not r or role not in ("host", "guest"):
                    return self._json(200, {"ok": False})
                other = "guest" if role == "host" else "host"
                r["seen"][role] = time.time()
                for m in b.get("msgs", [])[:500]:
                    r["seq"][other] += 1
                    r["q"][other].append([r["seq"][other], m])
                del r["q"][other][:-2000]
                lock.notify_all()
                return self._json(200, {"ok": True})
        self.send_error(404)

    def poll(self, q):
        code = (q.get("room") or [""])[0]
        role = (q.get("role") or [""])[0]
        since = int((q.get("since") or ["0"])[0] or 0)
        deadline = time.time() + 20
        with lock:
            while True:
                r = rooms.get(code)
                if not r or role not in ("host", "guest"):
                    return self._json(200, {"gone": True})
                r["seen"][role] = time.time()
                msgs = [m for m in r["q"][role] if m[0] > since]
                left = deadline - time.time()
                if msgs or left <= 0:
                    other = "guest" if role == "host" else "host"
                    peer = time.time() - r["seen"][other] < 12
                    return self._json(200, {"msgs": msgs, "peer": peer})
                lock.wait(min(left, 5))


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    srv.daemon_threads = True
    print(f"고스톱 서버: http://localhost:{PORT}  (같은 Wi-Fi 기기: http://{lan_ip()}:{PORT})")
    srv.serve_forever()
