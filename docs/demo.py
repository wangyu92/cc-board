#!/usr/bin/env python3
"""Serve the board with made-up sessions, for screenshots and trying the UI without Claude Code.

    python3 docs/demo.py [--lang en|ko] [--port 8799]

Nothing is read from ~/.claude; every session below is fake.
"""
import argparse, json, os, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".png": "image/png",
         ".mp4": "video/mp4", ".webmanifest": "application/manifest+json"}
MIN = 60 * 1000

# (name, state, minutes since state change, model, effort, ctx %, cost $, tokens, MB, mode, extra)
TEXT = {
    "en": [
        ("billing-api", "ask", 2, "Opus 5.5", "high", 41, 12.80, 38e6, 412, "acceptEdits",
         {"waitingFor": "permission prompt", "aiSummary": "Q: run the DB migration on staging now?",
          "lastPrompt": "Add proration to the invoice endpoint and migrate old invoices"}),
        ("docs-site", "ask", 7, "Sonnet 5.5", "medium", 18, 2.10, 6e6, 288, "default",
         {"waitingFor": "input needed", "aiSummary": "Q: keep the old /v1 pages or redirect them?",
          "lastPrompt": "Restructure the API reference by resource"}),
        ("flaky-tests", "done", 4, "Opus 5.5", "medium", 33, 8.45, 21e6, 356, "auto",
         {"aiSummary": "Login race fixed, all 412 tests pass",
          "lastPrompt": "Find out why test_login fails one run in ten"}),
        ("release-notes", "done", 22, "Haiku 5.5", "low", 9, 0.31, 1.2e6, 201, "default",
         {"aiSummary": "Draft for v2.4 ready, 3 items need owner check",
          "lastPrompt": "Write release notes from the merged PRs since v2.3"}),
        ("mobile-app", "busy", 11, "Opus 5.5", "high", 57, 21.30, 64e6, 498, "acceptEdits",
         {"currentTool": "Bash: Run iOS UI tests on simulator", "agents": 2,
          "lastPrompt": "Make the onboarding screens work offline"}),
        ("data-pipeline", "busy", 3, "Sonnet 5.5", "medium", 24, 4.75, 15e6, 330, "plan",
         {"currentTool": "Read: etl/jobs/daily_rollup.py",
          "lastPrompt": "Plan how to backfill March without double counting"}),
        ("infra", "shell", 26, "Opus 5.5", "medium", 46, 9.90, 30e6, 377, "default",
         {"lastText": "Terraform apply is running in the background. I will report when it finishes.",
          "lastPrompt": "Move the worker pool to the new subnet"}),
    ],
    "ko": [
        ("결제 API", "ask", 2, "Opus 5.5", "high", 41, 12.80, 38e6, 412, "acceptEdits",
         {"waitingFor": "permission prompt", "aiSummary": "질문: 스테이징 DB 마이그레이션 지금 실행할지",
          "lastPrompt": "청구서 API에 일할 계산 넣고 예전 청구서도 옮겨 줘"}),
        ("문서 사이트", "ask", 7, "Sonnet 5.5", "medium", 18, 2.10, 6e6, 288, "default",
         {"waitingFor": "input needed", "aiSummary": "질문: 옛 /v1 문서를 둘지, 새 주소로 넘길지",
          "lastPrompt": "API 문서를 리소스별로 다시 묶어 줘"}),
        ("불안정한 테스트", "done", 4, "Opus 5.5", "medium", 33, 8.45, 21e6, 356, "auto",
         {"aiSummary": "로그인 경쟁 조건 고침, 테스트 412개 통과",
          "lastPrompt": "test_login이 열 번에 한 번 실패하는 원인 찾아 줘"}),
        ("릴리스 노트", "done", 22, "Haiku 5.5", "low", 9, 0.31, 1.2e6, 201, "default",
         {"aiSummary": "v2.4 초안 완료, 3건은 담당자 확인 필요",
          "lastPrompt": "v2.3 이후 머지된 PR로 릴리스 노트 써 줘"}),
        ("모바일 앱", "busy", 11, "Opus 5.5", "high", 57, 21.30, 64e6, 498, "acceptEdits",
         {"currentTool": "Bash: Run iOS UI tests on simulator", "agents": 2,
          "lastPrompt": "온보딩 화면이 오프라인에서도 되게 해 줘"}),
        ("데이터 파이프라인", "busy", 3, "Sonnet 5.5", "medium", 24, 4.75, 15e6, 330, "plan",
         {"currentTool": "Read: etl/jobs/daily_rollup.py",
          "lastPrompt": "3월 데이터를 중복 없이 다시 채울 계획 세워 줘"}),
        ("인프라", "shell", 26, "Opus 5.5", "medium", 46, 9.90, 30e6, 377, "default",
         {"lastText": "Terraform apply를 백그라운드에서 실행 중입니다. 끝나면 알려 드리겠습니다.",
          "lastPrompt": "워커 풀을 새 서브넷으로 옮겨 줘"}),
    ],
}
IDLE = {"en": ["blog-post", "landing-page", "search-index", "auth-service", "ci-cache", "design-tokens", "old-prototype", "q3-report"],
        "ko": ["블로그 글", "랜딩 페이지", "검색 색인", "인증 서비스", "CI 캐시", "디자인 토큰", "옛 시제품", "3분기 보고서"]}
IDLE_MIN = [45, 130, 260, 480, 700, 1100, 2900, 5800]


def snapshot(lang):
    now = int(time.time() * 1000)
    out = []
    for i, (name, state, ago, model, effort, ctx, cost, tok, mb, mode, extra) in enumerate(TEXT[lang]):
        s = {"id": "demo-%d" % i, "name": name, "fresh": False, "since": now - ago * MIN, "modelName": model, "effort": effort,
             "ctxPct": ctx, "costUsd": cost, "rssMB": mb, "permMode": mode, "lastTurnSec": 40 + i * 37,
             "tokens": [int(tok * .002), int(tok * .05), int(tok * .94), int(tok * .008)],
             "status": {"ask": "waiting", "done": "idle", "busy": "busy", "shell": "shell"}[state]}
        if state == "busy":
            s["turnStartedAt"] = now - ago * MIN
        s.update(extra)
        out.append(s)
    for i, name in enumerate(IDLE[lang]):
        out.append({"id": "idle-%d" % i, "name": name, "status": "idle", "since": now - IDLE_MIN[i] * MIN,
                    "rssMB": 180 + i * 9, "modelName": "Sonnet 5.5"})
    hour = 3600
    t = time.time()
    return {"now": now, "sessions": out, "uiVer": 1, "sec": {}, "api": None,
            "limits": {"five_hour": {"used_percentage": 46, "resets_at": t + 2.2 * hour},
                       "seven_day": {"used_percentage": 61, "resets_at": t + 2.5 * 24 * hour}},
            "mem": {"pct": 58, "usedGB": 9.3, "totalGB": 16, "swapPct": 4},
            "tokensToday": [210000, 9800000, 402000000, 2600000]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", default="en", choices=["en", "ko"])
    ap.add_argument("--port", type=int, default=8799)
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *x):
            pass

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/api/sessions":
                body, ctype = json.dumps(snapshot(a.lang), ensure_ascii=False).encode(), "application/json"
            else:
                name = "index.html" if path == "/" else path.lstrip("/")
                f = os.path.join(ROOT, name)
                if "/" in name or not os.path.isfile(f):
                    self.send_response(404); self.end_headers(); return
                body = open(f, "rb").read()
                if name == "index.html":
                    body = body.replace(b"__CCB_LANG__", a.lang.encode())
                ctype = TYPES.get(os.path.splitext(name)[1], "application/octet-stream")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    print("demo on http://%s:%d (lang=%s)" % (a.host, a.port, a.lang), flush=True)
    ThreadingHTTPServer((a.host, a.port), H).serve_forever()


if __name__ == "__main__":
    main()
