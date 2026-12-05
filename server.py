#!/usr/bin/env python3
"""Server for the Claude Code session status board.

It merges three data sources.
1. ~/.claude/sessions/*.json  : name, busy/idle, waitingFor, remote session ID (the registry the CLI writes)
2. ~/.cache/cc-board/*.json   : copies of the statusline JSON (context %, cost, plan limits, model, effort)
3. ~/.claude/projects/*/<id>.jsonl : end of the transcript (summary, last prompt, running tool, last reply)
"""
import glob, hmac, json, os, re, secrets, sys, threading, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find sibling modules even under python -I
import transcript  # noqa: E402

import tokens  # noqa: E402
TOK = tokens.Tokens(os.path.join(os.path.expanduser("~"), ".cache", "cc-board", "tokens.state"))

SUM = None


def _load_summarizer():
    """Summaries are on only when the anthropic SDK and an API key are present.
    Importing the SDK is slow on some machines, so the server starts first and this runs in the background."""
    global SUM
    try:
        import summarizer
        SUM = summarizer.Summarizer(LANG)
        print("summarizer on", flush=True)
    except Exception as e:  # without the SDK or a key, run without summaries
        print("summarizer off:", repr(e)[:200], flush=True)



HOME = os.path.expanduser("~")
SESS_DIR = os.path.join(HOME, ".claude", "sessions")
SL_DIR = os.path.join(HOME, ".cache", "cc-board")
PROJ_DIR = os.path.join(HOME, ".claude", "projects")
os.makedirs(SL_DIR, exist_ok=True)  # create the cache folder on first run
LANG = "ko" if os.environ.get("CCB_LANG", "en").strip().lower().startswith("ko") else "en"  # default screen language and summary language
HOST = os.environ.get("CCB_HOST", "127.0.0.1")


def _num(name, default):
    """Non-negative number from an environment variable, or the default if unset or invalid."""
    try:
        v = float(os.environ.get(name, "").strip() or default)
        return v if v >= 0 else default
    except ValueError:
        print("%s is not a number, using %s" % (name, default), flush=True)
        return default


# Timing settings (see .env.example). The screen gets the same values through CONFIG.
DONE_MIN = _num("CCB_DONE_MIN", 120)          # "just finished" lasts this long after a session ends
OLD_HOURS = _num("CCB_OLD_HOURS", 24)         # idle sessions older than this move to the last section
REMIND_MIN = _num("CCB_REMIND_MIN", 5)        # chime again this often while a session needs you (0 = once)
POLL_SEC = max(1, _num("CCB_POLL_SEC", 3))    # screen refresh interval
AGENT_STALE_MIN = _num("CCB_AGENT_STALE_MIN", 30)  # a subagent with no activity this long counts as finished
DONE_MS = DONE_MIN * 60 * 1000
CONFIG = json.dumps({"doneMin": DONE_MIN, "oldHours": OLD_HOURS, "remindMin": REMIND_MIN, "pollSec": POLL_SEC})
PORT = int(os.environ.get("CCB_PORT", "8791"))
HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/icon-180.png": ("icon-180.png", "image/png"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
    "/keepawake.mp4": ("keepawake.mp4", "video/mp4"),
}

# Access key. CCB_AUTH decides when the key is required.
#   always (default): every /api/ request needs the key.
#   local: direct connections from localhost need no key. A request carrying X-Real-IP or
#          X-Forwarded-For (set by a reverse proxy) still needs it, even from localhost.
#          Meant for a browser on the same machine or a tunnel that hands connections to
#          localhost (such as Tailscale userspace). Use it only if your proxy always sets one of those headers.
#   off: never ask for a key. Only on a network you trust.
AUTH_MODE = os.environ.get("CCB_AUTH", "always").strip().lower()
# Reply box: types text into a session's tmux pane. off (default) | local (only direct connections, not through a
# reverse proxy) | on (anyone with the key). Text sent this way runs in that session, so keep it off unless needed.
SEND_MODE = os.environ.get("CCB_SEND", "off").strip().lower()
if SEND_MODE not in ("off", "local", "on"):
    sys.exit("CCB_SEND must be off, local, or on (got %r)" % SEND_MODE)
if AUTH_MODE not in ("always", "local", "off"):
    sys.exit("CCB_AUTH must be always, local, or off (got %r)" % AUTH_MODE)
KEY_FILE = os.path.join(HOME, ".config", "cc-board", "key")
FAIL_MAX, FAIL_WIN, BLOCK_SEC = 10, 600, 900
_fails = {}    # ip -> [failure times]
ACCESS_LOG = os.path.join(HOME, ".cache", "cc-board", "access.log")
_sec_events = []  # (time, kind) for the last 24 hours, for the warning at the bottom of the screen


def _log_access(kind, ip, ua):
    """Log a failed request (no key, wrong key, blocked)."""
    now = time.time()
    if kind != "nokey":
        _sec_events.append((now, kind))
    del _sec_events[: len([e for e in _sec_events if now - e[0] > 86400])]
    try:
        with open(ACCESS_LOG, "a", encoding="utf-8") as fh:
            fh.write("%s\t%s\t%s\t%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), kind, ip, (ua or "")[:120]))
    except OSError:
        pass


def _load_sec_events():  # reload from the log so the 24-hour warning survives restarts
    try:
        with open(ACCESS_LOG, encoding="utf-8") as fh:
            lines = fh.readlines()[-2000:]
    except OSError:
        return
    now = time.time()
    for line in lines:
        p = line.split("\t")
        if len(p) < 2 or p[1] == "nokey":
            continue
        try:
            t = time.mktime(time.strptime(p[0], "%Y-%m-%d %H:%M:%S"))
        except ValueError:
            continue
        if now - t < 86400:
            _sec_events.append((t, p[1]))


_load_sec_events()


def sec_summary():
    now = time.time()
    ev = [k for t, k in _sec_events if now - t < 86400]
    return {"badKey": ev.count("badkey"), "blocked": ev.count("blocked")}
_blocked = {}  # ip -> time the block ends


def load_key():
    if not os.path.exists(KEY_FILE):
        os.makedirs(os.path.dirname(KEY_FILE), exist_ok=True)
        fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(secrets.token_urlsafe(24) + "\n")
    with open(KEY_FILE, encoding="utf-8") as fh:
        return fh.read().strip()


KEY = load_key()

_tcache = {}   # path -> (mtime, size, info)
_jsonl_path = {}  # sessionId -> path


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


AGENT_STALE = AGENT_STALE_MIN * 60  # CCB_AGENT_STALE_MIN


def running_agents(jp):
    """Number of subagents running now.
    Regular agents: running unless subagents/agent-*.meta.json has finished == true.
    Workflow agents: running if workflows/wf_*/journal.jsonl has a started entry but no result.
    Only agents whose jsonl changed within CCB_AGENT_STALE_MIN count, to skip agents left behind by a crashed session."""
    sub = os.path.join(jp[:-len(".jsonl")], "subagents")
    now, n = time.time(), 0
    for f in glob.glob(os.path.join(sub, "agent-*.jsonl")):
        try:
            if now - os.path.getmtime(f) > AGENT_STALE:
                continue
            with open(f[:-len(".jsonl")] + ".meta.json") as m:
                if json.load(m).get("finished") is not True:
                    n += 1
        except (OSError, ValueError):
            pass
    for wf in glob.glob(os.path.join(sub, "workflows", "wf_*")):
        fresh = set()
        for f in glob.glob(os.path.join(wf, "agent-*.jsonl")):
            try:
                if now - os.path.getmtime(f) <= AGENT_STALE:
                    fresh.add(os.path.basename(f)[len("agent-"):-len(".jsonl")])
            except OSError:
                pass
        if not fresh:
            continue
        started, ended = set(), set()
        try:
            with open(os.path.join(wf, "journal.jsonl")) as j:
                for line in j:
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    a = d.get("agentId")
                    if a:
                        (started if d.get("type") == "started" else ended).add(a)
        except OSError:
            continue
        n += len((started - ended) & fresh)
    return n


def _find_jsonl(sid):
    p = _jsonl_path.get(sid)
    if p and os.path.exists(p):
        return p
    hits = glob.glob(os.path.join(PROJ_DIR, "*", sid + ".jsonl"))
    if hits:
        _jsonl_path[sid] = hits[0]
        return hits[0]
    return None


def _transcript(path):
    st = os.stat(path)
    c = _tcache.get(path)
    if c and c[0] == st.st_mtime and c[1] == st.st_size:
        return c[2], st.st_mtime
    info = transcript.summarize(path)
    _tcache[path] = (st.st_mtime, st.st_size, info)
    return info, st.st_mtime


# API balance: the user writes the Console balance once (balance.json), and the board subtracts summary costs since then.
# There is no balance API, so this is an estimate. Spending with the same key elsewhere is not counted.
BAL_FILE = os.path.join(SL_DIR, "balance.json")
SUM_LOG = os.path.join(SL_DIR, "summary.log")
PRICE = {"claude-opus-5-5": (4, 20), "claude-opus-5": (5, 25), "claude-opus-4-8": (5, 25),
         "claude-sonnet-5-5": (2, 10), "claude-haiku-5-5": (0.1, 0.5)}  # $ per 1M input, output tokens
_api_cache = {"key": None, "val": None}


def api_money():
    try:
        key = (os.path.getmtime(BAL_FILE), os.path.getmtime(SUM_LOG) if os.path.exists(SUM_LOG) else 0)
    except OSError:
        return None
    if _api_cache["key"] == key:
        return _api_cache["val"]
    b = _load(BAL_FILE) or {}
    since, today = b.get("at", ""), time.strftime("%Y-%m-%d")
    spent = spent_today = 0.0
    n = 0
    try:
        with open(SUM_LOG, encoding="utf-8") as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                u = d.get("usage")
                if not u:
                    continue
                pi, po = PRICE.get(u.get("model"), (5, 25))
                c = (u.get("in", 0) * pi + u.get("out", 0) * po) / 1e6
                if d.get("t", "") > since:
                    spent += c
                if d.get("t", "").startswith(today):
                    spent_today += c
                    n += 1
    except OSError:
        pass
    val = {"balance": round(b["balance"] - spent, 2) if isinstance(b.get("balance"), (int, float)) else None,
           "today": round(spent_today, 3), "todayCalls": n, "baseAt": since}
    _api_cache.update(key=key, val=val)
    return val


def _proc_kb(path, keys):
    out = {}
    try:
        with open(path) as fh:
            for line in fh:
                k, _, v = line.partition(":")
                if k in keys:
                    out[k] = int(v.split()[0])
    except (OSError, ValueError):
        pass
    return out


def nas_memory():
    """Host memory and swap usage (Linux /proc). Inside the container /proc/meminfo still shows the host."""
    m = _proc_kb("/proc/meminfo", ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"))
    if not m.get("MemTotal"):
        return None
    used = m["MemTotal"] - m.get("MemAvailable", 0)
    st = m.get("SwapTotal", 0)
    return {"pct": round(used * 100 / m["MemTotal"]), "usedGB": round(used / 1048576, 1),
            "totalGB": round(m["MemTotal"] / 1048576, 1),
            "swapPct": round((st - m.get("SwapFree", 0)) * 100 / st) if st else 0}


def _ms(v):
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        try:
            from datetime import datetime
            return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp() * 1000
        except ValueError:
            return None
    return None


def _wants_summary(s):
    """Summarize only cards whose body is shown (needs you, just finished)."""
    if s.get("waitingFor") or s.get("status") == "waiting":
        return True
    t = _ms(s.get("since"))
    return not s.get("fresh", True) and s.get("status") == "idle" and t is not None and time.time() * 1000 - t < DONE_MS


def _ppid(pid):
    try:
        with open("/proc/%d/stat" % pid) as fh:
            return int(fh.read().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return 0


def _descends(pid, pane_pid):
    """True if pid is the pane's process or runs under it (claude is often started by a wrapper or shell)."""
    try:
        target = int(pane_pid)
    except ValueError:
        return False
    for _ in range(6):
        if pid == target:
            return True
        if pid <= 1:
            return False
        pid = _ppid(pid)
    return False


_PANE = re.compile(r"(%\d+)$")
_send_at = {}


def send_text(sid, text):
    """Type text into the tmux pane of session sid and press Enter. Returns (status, message)."""
    import subprocess
    text = " ".join(str(text).replace("\r", "\n").split("\n")).strip()
    if not text or len(text) > 4000:
        return 400, "empty or too long"
    now = time.time()
    if now - _send_at.get(sid, 0) < 1:
        return 429, "too fast"
    for f in glob.glob(os.path.join(SESS_DIR, "*.json")):
        d = _load(f)
        if not d or d.get("sessionId") != sid:
            continue
        pid = d.get("pid")
        m = _PANE.search(str(d.get("tmux") or ""))
        if not isinstance(pid, int) or not alive(pid) or not m:
            return 409, "session has no tmux pane"
        pane = m.group(1)
        try:  # make sure the pane still runs this session (pane ids are reused after a pane closes)
            r = subprocess.run(["tmux", "display-message", "-p", "-t", pane, "#{pane_pid}"], capture_output=True, text=True, timeout=5)
            if r.returncode != 0 or not _descends(pid, r.stdout.strip()):
                return 409, "tmux pane does not match the session"
            subprocess.run(["tmux", "send-keys", "-t", pane, "-l", "--", text], check=True, timeout=5)
            time.sleep(0.15)
            subprocess.run(["tmux", "send-keys", "-t", pane, "Enter"], check=True, timeout=5)
        except FileNotFoundError:
            return 501, "tmux is not available to the server"
        except (subprocess.SubprocessError, OSError) as e:
            return 500, "tmux failed: %s" % str(e)[:100]
        _send_at[sid] = now
        return 200, "sent"
    return 404, "session not found"


def snapshot():
    out, limits, limits_at = [], None, 0
    for f in glob.glob(os.path.join(SL_DIR, "*.json")):
        d = _load(f)
        if d and d.get("rate_limits"):
            m = os.path.getmtime(f)
            if m > limits_at:
                limits, limits_at = d["rate_limits"], m
    for f in glob.glob(os.path.join(SESS_DIR, "*.json")):
        d = _load(f)
        if not d:
            continue
        pid = d.get("pid")
        if not isinstance(pid, int) or not alive(pid):
            continue
        sid = d.get("sessionId", "")
        s = {
            "id": sid,
            "name": d.get("name") or sid[:8],
            "status": d.get("status", "unknown"),
            "waitingFor": d.get("waitingFor"),
            "since": d.get("statusUpdatedAt") or d.get("updatedAt"),
            "startedAt": d.get("startedAt"),
            "bridge": d.get("bridgeSessionId"),
            "tmux": d.get("tmux"),
            "cwd": d.get("cwd"),
            "rssMB": _proc_kb("/proc/%d/status" % pid, ("VmRSS",)).get("VmRSS", 0) // 1024 or None,  # host value, since the container shares the host pid namespace
        }
        sl = _load(os.path.join(SL_DIR, sid + ".json")) or {}
        cw = sl.get("context_window") or {}
        cost = sl.get("cost") or {}
        s.update({
            "ctxPct": cw.get("used_percentage"),
            "ctxSize": cw.get("context_window_size"),
            "costUsd": cost.get("total_cost_usd"),
            "linesAdded": cost.get("total_lines_added"),
            "linesRemoved": cost.get("total_lines_removed"),
            "modelName": (sl.get("model") or {}).get("display_name"),
            "effort": (sl.get("effort") or {}).get("level"),
        })
        jp = _find_jsonl(sid)
        if jp:
            try:
                info, mtime = _transcript(jp)
                s.update(info)
                s["lastWriteAt"] = int(mtime * 1000)
                s["tokens"] = TOK.session(sid, jp)
                s["agents"] = running_agents(jp)  # tokens are [input, cache_write, cache_read, output], subagents included
                if SUM and _wants_summary(s):
                    s["aiSummary"] = SUM.get(sid, info.get("_fullPrompt") or "", info.get("_fullText") or "")
            except Exception as e:  # keep the board working if the transcript format changes
                s["parseError"] = str(e)[:120]
        for k in [k for k in s if k.startswith("_")]:  # never send raw text to the screen
            del s[k]
        out.append(s)
    try:  # send a version so browsers reload when the UI file changes
        ui_ver = int(os.path.getmtime(os.path.join(HERE, "index.html")))
    except OSError:
        ui_ver = None
    return {"now": int(time.time() * 1000), "limits": limits, "sessions": out, "uiVer": ui_ver, "api": api_money(), "sec": sec_summary(), "mem": nas_memory(), "tokensToday": TOK.today()}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype, cache="no-store"):
        b = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _auth(self):
        """Check the access key. Returns None to allow, otherwise (status, message)."""
        if AUTH_MODE == "off":
            return None
        fwd = self.headers.get("X-Real-IP") or (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        if AUTH_MODE == "local" and not fwd and self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            return None
        ip = fwd or self.client_address[0]
        now = time.time()
        ua = self.headers.get("User-Agent", "")
        if _blocked.get(ip, 0) > now:
            _log_access("blocked", ip, ua)
            return 429, "blocked"
        given = self.headers.get("X-CCB-Key", "")
        if not given:  # a missing key is not a failure (so other devices behind the same public IP are not blocked)
            _log_access("nokey", ip, ua)
            return 401, "key required"
        if hmac.compare_digest(given.encode(), KEY.encode()):
            _fails.pop(ip, None)
            return None
        _log_access("badkey", ip, ua)
        f = [t for t in _fails.get(ip, []) if now - t < FAIL_WIN] + [now]
        _fails[ip] = f
        if len(f) >= FAIL_MAX:
            _blocked[ip] = now + BLOCK_SEC
            _fails.pop(ip, None)
        return 401, "key required"

    def end_headers(self):
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def _can_send(self):
        if SEND_MODE == "off":
            return False
        if SEND_MODE == "on":
            return True
        fwd = self.headers.get("X-Real-IP") or self.headers.get("X-Forwarded-For")
        return not fwd and self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path != "/api/send":
            return self._send(404, "not found", "text/plain")
        bad = self._auth()
        if bad:
            return self._send(bad[0], bad[1], "text/plain")
        if not self._can_send():
            return self._send(403, "sending is off", "text/plain")
        # Block cross-site posts: JSON only (forces a CORS preflight, which this server never approves) and same origin
        origin = self.headers.get("Origin", "")
        if not self.headers.get("Content-Type", "").startswith("application/json") or \
                (origin and origin.split("://", 1)[-1] != self.headers.get("Host", "")):
            return self._send(403, "bad request origin", "text/plain")
        try:
            n = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(min(n, 20000)) or b"{}")
        except (ValueError, OSError):
            return self._send(400, "bad json", "text/plain")
        code, msg = send_text(str(req.get("id", "")), req.get("text", ""))
        self._send(code, msg, "text/plain; charset=utf-8")

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/"):
            bad = self._auth()
            if bad:
                return self._send(bad[0], bad[1], "text/plain")
        if path == "/api/sessions":
            snap = snapshot()
            snap["canSend"] = self._can_send()
            self._send(200, json.dumps(snap, ensure_ascii=False), "application/json; charset=utf-8")
        elif path in STATIC:
            name, ctype = STATIC[path]
            with open(os.path.join(HERE, name), "rb") as fh:
                body = fh.read()
            if name == "index.html":  # default language for devices that have not picked one
                body = body.replace(b"__CCB_LANG__", LANG.encode()).replace(b"__CCB_CONFIG__", CONFIG.encode())
            self._send(200, body, ctype)
        else:
            self._send(404, "not found", "text/plain")


if __name__ == "__main__":
    srv = ThreadingHTTPServer((HOST, PORT), H)
    print("cc-board on http://%s:%d (auth=%s, lang=%s, send=%s)" % (HOST, PORT, AUTH_MODE, LANG, SEND_MODE), flush=True)
    threading.Thread(target=_load_summarizer, daemon=True).start()
    srv.serve_forever()
