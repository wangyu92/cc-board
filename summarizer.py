"""Summarize the last reply of a session in one line with the Claude API.

- The key is read from CCB_ANTHROPIC_KEY_FILE (default ~/.config/anthropic/api_key), or ANTHROPIC_API_KEY if that file is missing.
  Without either, the board runs without summaries. Summarizing sends the last prompt and reply to the Anthropic API and costs credits.
- Each reply is summarized once. Results go to ~/.cache/cc-board/summaries.json, so a restart does not call the API again.
- Each call and its token counts are logged as one line in ~/.cache/cc-board/summary.log.
"""
import hashlib, json, os, queue, threading, time

import anthropic

HOME = os.path.expanduser("~")
KEY_FILE = os.path.expanduser(os.environ.get("CCB_ANTHROPIC_KEY_FILE") or os.path.join(HOME, ".config", "anthropic", "api_key"))
WS_FILE = os.path.join(os.path.dirname(KEY_FILE), "workspace_id")  # optional: sent as the workspace header if present
CACHE_DIR = os.path.join(HOME, ".cache", "cc-board")
CACHE = os.path.join(CACHE_DIR, "summaries.json")
LOG = os.path.join(CACHE_DIR, "summary.log")
MODEL = os.environ.get("CCB_SUMMARY_MODEL") or "claude-opus-5-5"

SYSTEM_KO = """너는 Claude Code 세션 상태판의 카드 문구를 쓴다. 사용자가 보낸 마지막 요청과 Claude의 마지막 응답을 받아, 상태판 카드에 넣을 요약 한 문장을 쓴다.

- 한국어 한 문장, 공백 포함 40자 이내로 쓴다. 카드에 두 줄까지만 보이므로 넘기지 않는다.
- 음슴체로 끝낸다. 예: "배포 끝남", "스테이징 배포 여부 확인 필요", "테스트 3개 실패, 원인 조사 중".
- 조사와 수식어를 줄이되 무엇을 했고 무엇이 남았는지는 알아볼 수 있게 쓴다.
- 응답의 결론이나 결과를 앞에 쓴다. 과정과 배경은 쓰지 않는다.
- 응답이 사용자에게 무언가를 묻거나 사용자가 할 일을 요청하면, 그것을 요약하고 "질문: "으로 시작한다. 예: "질문: 12-10 전에 예산 변경 승인할지".
- 파일 경로, 명령어, 마크다운 기호는 쓰지 않는다. 고유명사와 숫자는 그대로 둔다.
- 요약 문장만 출력한다."""

SYSTEM_EN = """You write the card text for a Claude Code session status board. Given the user's last request and Claude's last reply, write one summary line for the card.

- One English line, at most 60 characters including spaces. The card shows only two lines, so never go over.
- Use terse note style: drop articles and the subject. Examples: "Deploy done", "Need to confirm staging deploy", "3 tests fail, investigating".
- Cut filler words, but keep what was done and what is left recognizable.
- Put the outcome or result first. Skip process and background.
- If the reply asks the user something or asks the user to do something, summarize that and start with "Q: ". Example: "Q: approve budget change before 12-10?".
- No file paths, commands, or markdown symbols. Keep proper nouns and numbers as they are.
- Output only the summary line."""
SYSTEM = {"ko": SYSTEM_KO, "en": SYSTEM_EN}

FLOW_KO = """너는 Claude Code 세션의 흐름을 한눈에 보이게 정리한다. 사용자의 요청 하나와 그 요청에 대한 Claude의 응답들을 받아 두 줄을 쓴다.

- 첫 줄은 "요청: "으로 시작하고, 사용자가 무엇을 시켰거나 물었는지 쓴다. 예: "요청: 사용자가 팬 소음 원인을 조사하라고 함", "요청: 사용자가 가격 부분만 다시 보라고 함".
- 둘째 줄은 "결과: "로 시작하고, Claude가 무엇을 했고 결론이 무엇인지 쓴다. 예: "결과: 조사 끝, 베어링 마모가 원인으로 보임", "결과: 3개 후보 비교, 가장 싼 곳은 쿠팡".
- 응답의 주된 내용이 사용자에게 되묻는 것이면(작업 전에 방향을 묻는 경우 등) 둘째 줄을 "질문: "으로 시작한다. 작업을 끝낸 뒤 "커밋할까요?"처럼 덧붙인 확인은 질문으로 보지 않고 "결과: "로 쓰되 끝에 "커밋 여부 물음"처럼 짧게 붙인다.
- 중간점(·)은 쓰지 않고 쉼표를 쓴다.
- 응답이 없으면 둘째 줄은 "결과: 응답 없음"으로 쓴다.
- 각 줄은 공백 포함 60자 이내, 음슴체로 쓴다. 이전 맥락을 모르는 사람도 알아볼 수 있게 대상을 구체적으로 쓴다.
- 파일 경로, 명령어, 마크다운 기호는 쓰지 않는다. 고유명사와 숫자는 그대로 둔다.
- 두 줄만 출력한다."""

FLOW_EN = """You make the flow of a Claude Code session easy to follow. Given one user request and Claude's replies to it, write two lines.

- Line 1 starts with "Ask: " and says what the user asked for. Examples: "Ask: user asked to research fan noise causes", "Ask: user asked to recheck only the prices".
- Line 2 starts with "Result: " and says what Claude did and concluded. Examples: "Result: research done, worn bearing likely cause".
- If the main point of the reply is a question to the user (e.g. asking which way to go before doing the work), start line 2 with "Q: ". A closing check such as "Shall I commit?" after finished work is not a question: write "Result: " and add a short note like "asks to commit".
- If there is no reply, write "Result: no reply".
- Each line at most 80 characters, terse note style. Name the subject concretely so it reads without earlier context.
- No file paths, commands, or markdown symbols. Keep proper nouns and numbers.
- Output only the two lines."""
FLOW = {"ko": FLOW_KO, "en": FLOW_EN}
FLOW_CACHE = os.path.join(CACHE_DIR, "flows.json")
FLOW_WORKERS = 4


def make_client(key):
    headers = {}
    try:
        with open(WS_FILE, encoding="utf-8") as fh:
            headers["anthropic-workspace-id"] = fh.read().strip()
    except OSError:
        pass
    return anthropic.Anthropic(api_key=key, timeout=90.0, max_retries=2, default_headers=headers)


class Summarizer:
    def __init__(self, lang="en"):
        self.lang = lang if lang in SYSTEM else "en"
        try:
            with open(KEY_FILE, encoding="utf-8") as fh:
                key = fh.read().strip()
        except OSError:
            key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        if not key:
            raise RuntimeError("no API key (%s or ANTHROPIC_API_KEY)" % KEY_FILE)
        self.client = make_client(key)
        self.lock = threading.Lock()
        self.cache = {}
        try:
            with open(CACHE, encoding="utf-8") as fh:
                self.cache = json.load(fh)
        except Exception:
            pass
        self.pending = set()
        self.failed = {}  # hash -> time to retry
        self.q = queue.Queue()
        threading.Thread(target=self._worker, daemon=True).start()
        self.flows = {}  # hash -> {"a", "r", "at"}
        try:
            with open(FLOW_CACHE, encoding="utf-8") as fh:
                self.flows = json.load(fh)
        except Exception:
            pass
        # Separate queue so flows do not delay card summaries. Priority 0 = a chat view someone has open,
        # 1 = summarizing ahead in the background. Several workers run at once.
        self.fq = queue.PriorityQueue()
        self.fpend = {}  # hash -> queued priority
        self.fseq = 0
        for _ in range(FLOW_WORKERS):
            threading.Thread(target=self._flow_worker, daemon=True).start()

    @staticmethod
    def _flow_input(prompt, replies):
        """Prompt and replies cut to a few thousand characters: the last reply in full up to 5000, earlier ones shortened."""
        last = replies[-1][:5000] if replies else ""
        early = "\n---\n".join(r[:600] for r in replies[:-1])[-2500:]
        return prompt[:2500], (early + "\n---\n" + last) if early else last

    def flow(self, sid, prompt, replies, prio=0):
        """(ask, result) for one finished turn if cached; otherwise queue it and return None."""
        p, r = self._flow_input(prompt, replies)
        h = hashlib.sha1(("f2-" + self.lang + "\0" + p + "\0" + r).encode("utf-8")).hexdigest()
        with self.lock:
            c = self.flows.get(h)
            if c:
                return c["a"], c["r"]
            if self.fpend.get(h, 9) > prio and self.failed.get(h, 0) < time.time():
                self.fpend[h] = prio  # queued again at the higher priority; the worker skips the copy already done
                self.fseq += 1
                self.fq.put((prio, self.fseq, sid, h, p, r))
        return None

    def flow_queued(self):
        with self.lock:
            return len(self.fpend)

    def _hash(self, prompt, text):
        tag = "v2" if self.lang == "ko" else "v2-" + self.lang  # ko keeps the old hash so existing summaries stay valid
        return hashlib.sha1((tag + "\0" + prompt + "\0" + text).encode("utf-8")).hexdigest()  # bump v when the instructions change, to re-summarize

    def get(self, sid, prompt, text):
        """Return the summary if cached; otherwise queue a request and return None."""
        if not text.strip():
            return None
        h = self._hash(prompt, text)
        with self.lock:
            c = self.cache.get(sid)
            if c and c.get("h") == h:
                return c.get("s")
            if h not in self.pending and self.failed.get(h, 0) < time.time():
                self.pending.add(h)
                self.q.put((sid, h, prompt, text))
        return None

    def _call(self, prompt, text):
        if self.lang == "ko":
            user = "마지막 요청:\n" + (prompt or "(없음)") + "\n\n마지막 응답:\n" + text
        else:
            user = "Last request:\n" + (prompt or "(none)") + "\n\nLast reply:\n" + text
        r = self.client.beta.messages.create(
            model=MODEL,
            max_tokens=2000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low"},
            system=SYSTEM[self.lang],
            messages=[{"role": "user", "content": user}],
        )
        if r.stop_reason == "refusal":
            return None, r
        out = "".join(b.text for b in r.content if b.type == "text").strip()
        return " ".join(out.split()), r

    def _flow_worker(self):
        while True:
            _, _, sid, h, prompt, text = self.fq.get()
            with self.lock:
                if h in self.flows or h not in self.fpend:
                    continue
                self.fpend[h] = -1  # in progress: not queued again
            res, err, usage = None, None, None
            try:
                if self.lang == "ko":
                    user = "요청:\n" + prompt + "\n\n응답:\n" + (text or "(없음)")
                else:
                    user = "Request:\n" + prompt + "\n\nReplies:\n" + (text or "(none)")
                r = self.client.beta.messages.create(
                    model=MODEL, max_tokens=2000, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                    output_config={"effort": "low"}, system=FLOW[self.lang], messages=[{"role": "user", "content": user}])
                u = r.usage
                usage = {"in": u.input_tokens, "out": u.output_tokens, "stop": r.stop_reason, "model": r.model}
                lines = [l.strip() for l in "".join(b.text for b in r.content if b.type == "text").splitlines() if l.strip()]
                if r.stop_reason != "refusal" and len(lines) >= 2:
                    res = (lines[0], lines[1])
            except Exception as e:
                err = "flow: " + repr(e)[:200]
            with self.lock:
                self.fpend.pop(h, None)
                if not res:
                    self.failed[h] = time.time() + 600
                else:
                    self.flows[h] = {"a": res[0], "r": res[1], "at": int(time.time())}
                    if len(self.flows) > 4000:  # keep the newest
                        for k in sorted(self.flows, key=lambda k: self.flows[k]["at"])[:1000]:
                            del self.flows[k]
                    tmp = FLOW_CACHE + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as fh:
                        json.dump(self.flows, fh, ensure_ascii=False)
                    os.replace(tmp, FLOW_CACHE)
            with open(LOG, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "sid": sid[:8], "kind": "flow",
                                     "usage": usage, "err": err, "s": res and res[1]}, ensure_ascii=False) + "\n")
            if err:
                time.sleep(30)

    def _worker(self):
        while True:
            sid, h, prompt, text = self.q.get()
            summary, err, usage = None, None, None
            try:
                summary, r = self._call(prompt, text)
                u = r.usage
                usage = {"in": u.input_tokens, "out": u.output_tokens, "stop": r.stop_reason, "model": r.model}
            except anthropic.RateLimitError as e:
                err = "rate limit: " + str(e)[:200]
            except anthropic.APIStatusError as e:
                err = "status %s: %s" % (e.status_code, str(e)[:200])
            except anthropic.APIConnectionError as e:
                err = "connection: " + str(e)[:200]
            except Exception as e:  # if summarizing fails, the board keeps showing the original text
                err = "error: " + repr(e)[:200]
            with self.lock:
                self.pending.discard(h)
                if not summary:
                    self.failed[h] = time.time() + 600  # retry a failed reply after 10 minutes
                if summary:
                    self.cache[sid] = {"h": h, "s": summary, "at": int(time.time())}
                    tmp = CACHE + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as fh:
                        json.dump(self.cache, fh, ensure_ascii=False)
                    os.replace(tmp, CACHE)
            with open(LOG, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "sid": sid[:8],
                                     "usage": usage, "err": err, "s": summary}, ensure_ascii=False) + "\n")
            if err:
                time.sleep(30)  # after an error, pause 30 seconds before the next call
