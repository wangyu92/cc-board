"""Count tokens per session and for today from the transcripts.

Reading whole transcripts every time is slow, so each file's read offset (off) is kept and only new lines are read.
State is saved to ~/.cache/cc-board/tokens.state so a restart does not recount from the start.
One API response is written as several lines (one per content block) that repeat the same message id and usage,
so recent ids are remembered and a repeated id replaces its earlier values instead of adding to them.
Subagent transcripts (<id>/subagents/*.jsonl) are added to their session.
"""
import glob, json, os, re, threading, time
from datetime import datetime, timedelta  # "today" uses local time from the TZ environment variable

KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
RX = [re.compile(r'"%s":(\d+)' % k) for k in KEYS]
RX_ID = re.compile(r'"id":"(msg_[A-Za-z0-9]+)"')
RX_TS = re.compile(r'"timestamp":"([^"]+)"')
RECENT = 60       # how many recent responses may repeat an id
KEEP_DAYS = 8


def _day(ts):
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d")
    except (ValueError, AttributeError):
        return None


def _add(a, b, sign=1):
    for i in range(4):
        a[i] += sign * b[i]


class Tokens:
    def __init__(self, state_path):
        self.path = state_path
        self.lock = threading.Lock()
        self.files = {}   # path -> {"off", "tot":[4], "days":{day:[4]}, "recent":[[id, day, [4]]]}
        self.want = {}    # session id -> main transcript path
        try:
            with open(self.path) as f:
                self.files = json.load(f).get("files", {})
        except (OSError, ValueError):
            pass
        threading.Thread(target=self._loop, daemon=True).start()

    def _paths(self, main):
        sub = os.path.join(main[:-len(".jsonl")], "subagents")
        return [main] + sorted(glob.glob(os.path.join(sub, "*.jsonl")) + glob.glob(os.path.join(sub, "workflows", "*", "agent-*.jsonl")))

    def _scan(self, path):
        try:
            size = os.path.getsize(path)
        except OSError:
            return False
        st = self.files.get(path)
        if st is None or size < st["off"]:  # new file, or it shrank: start over
            st = {"off": 0, "tot": [0, 0, 0, 0], "days": {}, "recent": []}
        if size == st["off"]:
            self.files[path] = st
            return False
        with open(path, "rb") as f:
            f.seek(st["off"])
            for raw in f:
                if not raw.endswith(b"\n"):  # a last line still being written is read next time
                    break
                st["off"] += len(raw)
                i = raw.find(b'"usage":{')
                if i < 0 or b'"type":"assistant"' not in raw:
                    continue
                u = raw[i:i + 1200].decode("utf-8", "ignore")
                j = u.find('"iterations"')
                if j > 0:
                    u = u[:j]
                vals = []
                for rx in RX:
                    m = rx.search(u)
                    vals.append(int(m.group(1)) if m else 0)
                m = RX_ID.search(raw[:4000].decode("utf-8", "ignore"))
                mid = m.group(1) if m else None
                m = RX_TS.search(raw[-3000:].decode("utf-8", "ignore"))
                day = _day(m.group(1)) if m else None
                if mid:
                    for r in st["recent"]:
                        if r[0] == mid:  # next line of the same response: replace the values added before
                            _add(st["tot"], r[2], -1)
                            if r[1] in st["days"]:
                                _add(st["days"][r[1]], r[2], -1)
                            st["recent"].remove(r)
                            break
                    st["recent"].append([mid, day, vals])
                    del st["recent"][:-RECENT]
                _add(st["tot"], vals)
                if day:
                    _add(st["days"].setdefault(day, [0, 0, 0, 0]), vals)
        cut = (datetime.now() - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
        st["days"] = {d: v for d, v in st["days"].items() if d >= cut}
        self.files[path] = st
        return True

    def _loop(self):
        while True:
            changed = False
            try:
                with self.lock:
                    mains = list(self.want.values())
                live = set()
                for main in mains:
                    for p in self._paths(main):
                        live.add(p)
                        changed |= self._scan(p)  # no lock here, so screen requests do not wait while big files are read
                if changed:
                    with self.lock:  # stop tracking files that belong to no current session and have no recent days
                        for p in [p for p, st in self.files.items() if p not in live and not st["days"]]:
                            del self.files[p]
                        data = json.dumps({"files": self.files})
                    tmp = self.path + ".tmp"
                    with open(tmp, "w") as f:
                        f.write(data)
                    os.replace(tmp, self.path)
            except Exception as e:  # keep going if one file fails
                print("tokens:", repr(e)[:200], flush=True)
            time.sleep(5)

    def session(self, sid, main):
        """Session total [input, cache_write, cache_read, output], or None if not counted yet."""
        with self.lock:
            self.want[sid] = main
            tot, seen = [0, 0, 0, 0], False
            for p in self._paths(main):
                st = self.files.get(p)
                if st:
                    seen = True
                    _add(tot, st["tot"])
            return tot if seen else None

    def today(self):
        day = datetime.now().strftime("%Y-%m-%d")
        with self.lock:
            tot = [0, 0, 0, 0]
            for st in self.files.values():
                v = st["days"].get(day)
                if v:
                    _add(tot, v)
            return tot
