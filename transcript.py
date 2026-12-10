"""Read the end of a session transcript (jsonl) and extract what the board shows."""
import json, os, re, threading

TAIL_BYTES = 1_500_000


def _tail_lines(path, nbytes=TAIL_BYTES):
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        if size > nbytes:
            fh.seek(size - nbytes)
            fh.readline()
        data = fh.read()
    for line in data.splitlines():
        try:
            yield json.loads(line)
        except Exception:
            continue


_MD = re.compile(r"(\*\*|__|`+|^#+\s*|^>\s*)", re.M)


def _short(text, n):
    text = _MD.sub("", str(text))
    text = re.sub(r"\|?\s*:?-{3,}:?\s*", " ", text)  # table separator rows
    text = re.sub(r"\s*\|\s*", " / ", text)  # table cells
    text = re.sub(r"(\s*/\s*){2,}", " / ", text).strip(" /")
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _tool_label(block):
    name = block.get("name", "")
    inp = block.get("input") or {}
    if not isinstance(inp, dict):
        return name
    if name in ("Bash", "BashOutput", "Monitor"):  # command lines may contain secrets, so show only the description
        v = inp.get("description")
        return f"{name}: {_short(v, 70)}" if isinstance(v, str) and v.strip() else name
    for key in ("description", "file_path", "path", "pattern", "query", "url", "skill", "prompt"):
        v = inp.get(key)
        if isinstance(v, str) and v.strip():
            return f"{name}: {_short(v, 70)}"
    return name


def summarize(path):
    info = {
        "lastPrompt": None, "awaySummary": None, "awayAt": None,
        "lastText": None, "lastTextAt": None, "currentTool": None, "runningAgents": 0,
        "model": None, "effort": None, "mode": None, "contextTokens": None,
        "gitBranch": None, "turnStartedAt": None, "lastTurnSec": None,
        "toolCount": 0, "error": None, "title": None, "permMode": None,
        "_fullPrompt": "", "_fullText": "",
        "lastReplyAt": None,  # time of Claude's last message: when the session really went quiet
        "fresh": True,  # no reply yet in this transcript, or none since /clear
    }
    open_tools = {}
    for d in _tail_lines(path):
        t = d.get("type")
        if t == "last-prompt":
            info["lastPrompt"] = _short(d.get("lastPrompt", ""), 160)
            info["_fullPrompt"] = str(d.get("lastPrompt", ""))[:3000]
        elif t == "custom-title":
            info["title"] = d.get("customTitle")
        elif t == "mode":
            info["mode"] = d.get("mode")
        elif t == "system":
            st = d.get("subtype")
            if st == "away_summary":
                info["awaySummary"] = _short(d.get("content", ""), 260)
                info["awayAt"] = d.get("timestamp")
            elif st == "turn_duration":
                ms = d.get("durationMs") or d.get("duration_ms")
                if isinstance(ms, (int, float)):
                    info["lastTurnSec"] = int(ms / 1000)
        elif t == "user":
            if d.get("isSidechain"):
                continue
            if d.get("gitBranch"):
                info["gitBranch"] = d["gitBranch"]
            if d.get("permissionMode"):  # permission mode when the prompt was sent (a mid-turn change shows from the next prompt)
                info["permMode"] = d["permissionMode"]
            m = d.get("message") or {}
            c = m.get("content")
            is_prompt = isinstance(c, str) or (
                isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "text" for b in c)
                and not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c))
            if isinstance(c, str) and c.lstrip().startswith("<command-name>/clear</command-name>"):
                info["fresh"] = True
            if is_prompt and not d.get("isMeta"):
                info["turnStartedAt"] = d.get("timestamp")
                info["toolCount"] = 0
                info["error"] = None
            if isinstance(c, list):
                for b in c:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        open_tools.pop(b.get("tool_use_id"), None)
                        if b.get("is_error"):
                            info["error"] = _short(str(b.get("content", ""))[:200], 120)
                        else:
                            info["error"] = None  # a later successful tool clears the earlier failure
        elif t == "assistant":
            if d.get("isSidechain"):
                continue
            m = d.get("message") or {}
            info["fresh"] = False
            info["lastReplyAt"] = d.get("timestamp")
            if m.get("model"):
                info["model"] = m["model"]
            if d.get("effort"):
                info["effort"] = d["effort"]
            u = m.get("usage") or {}
            if u:
                info["contextTokens"] = (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)
            for b in m.get("content") or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and b.get("text", "").strip():
                    info["lastText"] = _short(b["text"], 220)
                    info["_fullText"] = b["text"][:8000]  # used only for the summary API, never sent to the screen
                    info["lastTextAt"] = d.get("timestamp")
                elif b.get("type") == "tool_use":
                    open_tools[b.get("id")] = b
                    info["toolCount"] += 1
    if open_tools:
        last = list(open_tools.values())[-1]
        info["currentTool"] = _tool_label(last)
        info["runningAgents"] = sum(1 for b in open_tools.values() if b.get("name") in ("Agent", "Task"))
    return info


def _is_command(text):
    t = text.lstrip()
    return t.startswith("<command-") or t.startswith("<local-command") or t.startswith("<system-reminder>")


def conversation(path, limit=60):
    """Recent messages for the chat view: [{"role": "user"|"assistant"|"tool", "text", "at"}].
    Prompts, Claude's text replies, and one-line tool labels; tool results and system entries are left out."""
    out = []
    for d in _tail_lines(path):
        t = d.get("type")
        if t not in ("user", "assistant") or d.get("isSidechain") or d.get("isMeta"):
            continue
        m = d.get("message") or {}
        c = m.get("content")
        at = d.get("timestamp")
        if t == "user":
            if isinstance(c, str):
                texts = [c]
            elif isinstance(c, list) and not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
                texts = [b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text"]
            else:
                continue
            text = "\n".join(x for x in texts if x and not _is_command(x)).strip()
            if text:
                out.append({"role": "user", "text": text[:6000], "at": at})
        else:
            for b in c if isinstance(c, list) else []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and b.get("text", "").strip():
                    out.append({"role": "assistant", "text": b["text"][:12000], "at": at})
                elif b.get("type") == "tool_use":
                    label = _tool_label(b)
                    if out and out[-1]["role"] == "tool":  # one line per run of tool calls
                        out[-1]["text"] += " · " + label if len(out[-1]["text"]) < 400 else ""
                        out[-1]["n"] = out[-1].get("n", 1) + 1
                    else:
                        out.append({"role": "tool", "text": label, "at": at, "n": 1})
    return out[-limit:]



_TURNS_LOCK = threading.Lock()
_TURNS = {}  # path -> {"off": bytes read, "turns": [...]}; the whole file is read once, then only new lines


def turns(path, limit=40):
    with _TURNS_LOCK:
        return [dict(t, replies=list(t["replies"])) for t in _turns(path, limit)]


def _turns(path, limit):
    """Request/answer pairs for the flow view: [{"at", "prompt", "replies": [text...], "tools"}].
    A turn starts at each prompt and collects Claude's text replies and tool-call count until the next prompt."""
    st = _TURNS.get(path)
    size = os.path.getsize(path)
    if st is None or size < st["off"]:
        st = _TURNS[path] = {"off": 0, "turns": []}
    out = st["turns"]
    with open(path, "rb") as fh:
        fh.seek(st["off"])
        for raw in fh:
            if not raw.endswith(b"\n"):  # a line still being written is read next time
                break
            st["off"] += len(raw)
            if b'"type":"tool_result"' in raw or not (b'"type":"user"' in raw or b'"type":"assistant"' in raw):
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            t = d.get("type")
            if t not in ("user", "assistant") or d.get("isSidechain") or d.get("isMeta") or d.get("isCompactSummary"):
                continue
            c = (d.get("message") or {}).get("content")
            if t == "user":
                if isinstance(c, str):
                    texts = [c]
                elif isinstance(c, list):
                    texts = [b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text"]
                else:
                    continue
                text = "\n".join(x for x in texts if x and not _is_command(x) and not x.startswith("[Request interrupted")).strip()
                if text:
                    out.append({"at": d.get("timestamp"), "prompt": text[:2500], "replies": [], "tools": 0,
                                "notice": text.startswith("<task-notification")})  # a background task reporting back, not the user
                    del out[:-200]
            elif out:
                for b in c if isinstance(c, list) else []:
                    if isinstance(b, dict) and b.get("type") == "text" and b.get("text", "").strip():
                        rs = out[-1]["replies"]
                        if rs:  # only the last reply is kept long; earlier ones are cut as the summarizer cuts them
                            rs[-1] = rs[-1][:600]
                        rs.append(b["text"][:5000])
                        del rs[:-20]
                    elif isinstance(b, dict) and b.get("type") == "tool_use":
                        out[-1]["tools"] += 1
    if len(_TURNS) > 50:  # forget files not asked for in a while
        for k in list(_TURNS)[:-50]:
            del _TURNS[k]
    _TURNS[path] = _TURNS.pop(path)
    return out[-limit:]
