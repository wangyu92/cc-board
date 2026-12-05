# cc-board (한국어)

Claude Code 세션 여러 개를 태블릿 한 화면에서 보는 상태판입니다. 사용자의 응답을 기다리는 세션, 방금 작업을 마친 세션, 작업 중인 세션을 카드로 나눠 보여 주고, 확인이 필요한 세션이 생기면 소리로 알립니다.

English: [README.md](README.md)

![아이패드 미니에 띄운 cc-board](docs/screenshot-ko.png)

스크린숏의 세션은 모두 가짜 데이터입니다.

## 보여 주는 것

- 구역: 확인 필요(빨강) > 방금 끝남(기본 2시간, 주황) > 작업 중(파랑) > 쉬는 중(작은 칩).
- 확인 필요 카드: 승인 필요, 답 필요, 대화창 열림 등 기다리는 이유와 기다린 시간.
- 카드: 세션 이름, 현재 도구, 한 줄 요약, 마지막 요청, 권한 모드, context %, 모델과 effort, 비용과 토큰, 메모리, 실행 중인 서브에이전트 수.
- 화면 위쪽: 구역별 세션 수, 오늘 토큰, 5시간과 주간 한도 막대(지금 사용 속도로 계산한 소진 예상 시각), 소리, 화면 꺼짐 방지.
- 카드를 누르면 그 세션의 claude.ai/code 원격 화면을 엽니다(원격 세션일 때).
- 글자 크기는 고정이고, 세션이 한 화면에 다 들어가지 않으면 세로로 스크롤합니다. 기기가 다크 모드면 색만 어둡게 바꿉니다.

## 필요한 것

- Claude Code를 쓰는 Linux 기기와 Docker(compose v2). 상태판은 Claude Code 세션과 같은 기기에서 실행해야 합니다.
- macOS에서 쓰거나 Docker 없이 쓰려면 아래 "Docker 없이 실행"을 봅니다.
- 요약 기능을 쓰려면 Anthropic API 키(선택).

## 설치

1. 내려받습니다.
   ```sh
   git clone https://github.com/wangyu92/cc-board.git ~/cc-board
   ```
2. Claude Code statusline 명령에 저장 스크립트를 등록합니다. context %, 비용, 한도는 statusline으로만 받을 수 있어서 필요합니다. `~/.claude/settings.json`:
   ```json
   "statusLine": {"type": "command", "command": "~/cc-board/hooks/statusline-tee.sh ~/.claude/statusline.sh"}
   ```
   뒤의 `~/.claude/statusline.sh` 자리에 원래 쓰던 statusline 명령을 둡니다. 쓰던 명령이 없으면 이 인수를 빼도 되며, 이때 터미널 statusline은 비어 있습니다.
3. 상태판을 실행합니다. 처음 실행하면 `.env`와 접속 키를 만들고 컨테이너를 시작합니다.
   ```sh
   ~/cc-board/start.sh
   ```
4. 브라우저로 `http://127.0.0.1:8791`을 열고 접속 키(`~/.config/cc-board/key`)를 넣습니다. 태블릿에서는 사파리의 공유 메뉴에서 '홈 화면에 추가'를 고르면 앱처럼 쓸 수 있습니다.

컨테이너는 `restart: unless-stopped` 설정에 따라 기기를 재부팅한 뒤 자동으로 다시 시작됩니다. 코드나 `.env`를 고친 뒤에는 `./start.sh`를 다시 실행합니다. `index.html`만 고치면 재시작하지 않아도 열려 있는 화면이 3초 안에 새로고침됩니다.

## 설정 (.env)

| 이름 | 기본값 | 뜻 |
| --- | --- | --- |
| `CCB_HOME` | 실행한 사용자의 `$HOME` | `~/.claude`가 있는 홈 |
| `CCB_UID`, `CCB_GID` | `id -u`, `id -g` | 컨테이너를 실행할 사용자 |
| `CCB_TZ` | 기기 시간대 | "오늘 토큰"을 세는 기준 |
| `CCB_HOST`, `CCB_PORT` | `127.0.0.1`, `8791` | 서버가 접속을 받을 주소와 포트 |
| `CCB_AUTH` | `always` | 접속 키를 언제 요구할지(아래) |
| `CCB_LANG` | `en` | 화면 기본 언어와 요약 언어(`en`, `ko`) |
| `CCB_SUMMARY_MODEL` | `claude-opus-5-5` | 요약에 쓸 모델 |
| `CCB_DONE_MIN` | `120` | 끝난 세션을 "방금 끝남"에 두는 시간(분) |
| `CCB_OLD_HOURS` | `24` | 쉬는 세션을 마지막 구역으로 옮기는 기준(시간) |
| `CCB_REMIND_MIN` | `5` | 확인 필요가 남아 있을 때 다시 울리는 간격(분, `0`이면 한 번만) |
| `CCB_POLL_SEC` | `3` | 화면을 새로 고치는 간격(초) |
| `CCB_AGENT_STALE_MIN` | `30` | 이 시간(분) 동안 기록이 없는 서브에이전트는 끝난 것으로 봅니다 |

## 접속 키와 외부 접속

상태판은 세션의 요청과 응답 일부를 보여 주므로 키 없이 열어 두지 않습니다. 키는 `~/.config/cc-board/key`에 있고, 한 번 입력하면 그 기기에 저장됩니다. `?key=...`로 열어도 됩니다. 같은 IP에서 10분 안에 키를 10번 틀리면 그 IP를 15분 동안 차단하고, 틀린 시도는 `~/.cache/cc-board/access.log`와 화면 아래에 남습니다.

| `CCB_AUTH` | 동작 |
| --- | --- |
| `always` | 모든 `/api/` 요청에 키를 요구합니다. |
| `local` | localhost에서 온 직접 접속만 키 없이 엽니다. `X-Real-IP`나 `X-Forwarded-For`가 붙은 요청(리버스 프록시 경유)은 키를 요구합니다. |
| `off` | 키를 묻지 않습니다. 믿을 수 있는 망에서만 씁니다. |

- 태블릿에서 보려면 Tailscale 같은 사설망을 권합니다. Tailscale이 userspace 모드면 tailnet 접속이 localhost를 거쳐 들어오므로 `local`에서 키 없이 열립니다.
- 공개 주소로 열려면 HTTPS 리버스 프록시를 앞에 두고, 프록시가 `X-Real-IP`나 `X-Forwarded-For`를 붙이는지 확인합니다. 화면 꺼짐 방지(Wake Lock)는 HTTPS에서만 작동합니다.
- `CCB_HOST=0.0.0.0`으로 같은 망에 열 때는 `always`로 둡니다.

## 요약 (선택)

확인 필요와 방금 끝남 카드는 마지막 요청과 응답을 Claude API로 한 줄 요약해 보여 줍니다.

- 키 파일 `~/.config/anthropic/api_key`(권한 600)가 있으면 켜집니다. Docker 없이 실행할 때는 `ANTHROPIC_API_KEY` 환경변수도 읽습니다. 키가 없으면 요약 기능 없이 작동합니다.
- 마지막 요청과 응답 원문을 Anthropic API로 보내며 API 요금이 듭니다. 같은 응답은 한 번만 요약하고, 호출과 토큰 수는 `~/.cache/cc-board/summary.log`에 남습니다.
- 화면 위쪽에 잔액을 보이려면 `~/.cache/cc-board/balance.json`에 `{"balance": 12.34, "at": "2026-12-01 09:00:00"}`처럼 Console 잔액과 그 시각을 적습니다. 그 뒤 요약 비용을 빼서 보여 줍니다.

## 답장 칸 (선택, 기본은 꺼짐)

`CCB_SEND`를 켜면 카드마다 답장 버튼이 생깁니다. 보낸 글은 그 세션의 tmux 창에 입력되고 Enter까지 눌립니다. 터미널에서 직접 친 것과 같습니다. tmux 안에서 띄운 세션에만 보낼 수 있습니다.

세션은 입력받은 글대로 움직이므로, 상태판을 쓸 수 있는 사람은 세션을 조종할 수 있게 됩니다. 필요할 때만 켭니다.

- `CCB_SEND=local`: 직접 접속(localhost, Tailscale userspace의 tailnet 접속)에서만 보낼 수 있습니다. 리버스 프록시를 거친 요청은 보낼 수 없습니다.
- `CCB_SEND=on`: 접속 키가 있으면 어디서든 보낼 수 있습니다.

켜려면 `.env`에 아래를 넣고 `./start.sh`를 실행합니다.

```
CCB_SEND=local
CCB_TMUX_DIR=/tmp/tmux-1000
COMPOSE_FILE=docker-compose.yml:docker-compose.send.yml
```

`CCB_TMUX_DIR`는 tmux 소켓이 있는 폴더입니다(`${TMUX_TMPDIR:-/tmp}/tmux-$(id -u)`). 서버는 입력하기 전에 그 창에서 아직 해당 세션이 돌고 있는지 확인하고, 다른 사이트에서 보낸 요청은 거절합니다.

## 가짜 데이터로 미리 보기

`python3 docs/demo.py --lang ko`를 실행하면 `~/.claude`를 읽지 않고 가짜 세션으로 상태판을 `http://127.0.0.1:8799`에 보여 줍니다. 스크린숏도 이 방법으로 찍었습니다.

## Docker 없이 실행

macOS의 Docker Desktop은 호스트 프로세스를 볼 수 없어 세션이 모두 꺼진 것으로 보입니다. macOS나 Docker가 없는 기기에서는 서버를 직접 실행합니다. 직접 실행은 Linux에서만 확인했고, macOS에서는 아직 시험하지 않았습니다. Python 3.8 이상이 필요하고, 요약을 쓰려면 `pip install anthropic`으로 패키지를 설치합니다.

```sh
CCB_AUTH=always python3 -I ~/cc-board/server.py
```

메모리 막대는 Linux `/proc`을 읽으므로 macOS에서는 빠집니다. 재부팅 뒤 자동 실행은 launchd나 systemd에 직접 등록합니다.

## 데이터 출처

1. `~/.claude/sessions/*.json`: 세션 이름, 상태(busy, shell, idle, waiting), 기다리는 이유, 원격 세션 ID. 프로세스가 종료된 세션은 건너뜁니다.
2. `~/.cache/cc-board/<sessionId>.json`: statusline 스크립트가 저장한 JSON(context %, 비용, 한도, 모델, effort). 세션에 한동안 활동이 없으면 이 파일이 없을 수 있고, 이때 context %는 transcript로 어림합니다.
3. `~/.claude/projects/*/<sessionId>.jsonl`: transcript 끝부분(마지막 요청, 현재 도구, 마지막 응답, 권한 모드). 토큰은 `tokens.py`가 읽은 위치부터 이어 읽어 셉니다(`~/.cache/cc-board/tokens.state`).
4. `<sessionId>/subagents/`: 실행 중인 서브에이전트와 workflow 에이전트 수. 30분(`CCB_AGENT_STALE_MIN`) 넘게 기록이 없는 에이전트는 뺍니다.

1번과 3번은 Claude Code의 공개되지 않은 내부 파일입니다. Claude Code가 형식을 바꾸면 일부 값이 비어 보일 수 있지만, 상태판은 계속 작동합니다.

## 파일

| 파일 | 하는 일 |
| --- | --- |
| `server.py` | HTTP 서버, 세션 정보 모으기, 접속 키 |
| `transcript.py` | transcript 끝부분 읽기 |
| `tokens.py` | 세션별, 날짜별 토큰 세기 |
| `summarizer.py` | Claude API 한 줄 요약(선택) |
| `index.html` | 화면 전부(빌드 없음) |
| `hooks/statusline-tee.sh` | statusline JSON 저장 |
| `docs/demo.py` | 가짜 세션을 보여 주는 미리 보기 서버 |
| `start.sh`, `docker-compose.yml`, `Dockerfile` | 실행 |
| `docker-compose.send.yml` | 답장 칸용 추가 마운트(선택) |

## 화면 옵션

- 주소 끝 `?lang=ko` 또는 `?lang=en`으로 이 기기의 화면 언어를 바꾸고, 고른 언어를 이 기기에 저장합니다. 고른 적이 없으면 `CCB_LANG`을 따릅니다.

- 주소 끝 `?open=app`으로 세션을 Claude 데스크톱 앱에서, `?open=web`으로 claude.ai에서 엽니다. 이 기기에 저장되고, 고른 적이 없으면 맥과 윈도우는 앱, 다른 기기는 웹으로 엽니다.
- 주소 끝 `?theme=a|c|0`으로 다른 디자인을 고르고, `?theme=auto`로 기본(종이 배치, 다크 모드 따라감)으로 돌아옵니다.
- 소리: 확인 필요가 되면 높은 음 두 번, 끝나면 낮은 음 하나. 확인 필요가 남아 있으면 5분(`CCB_REMIND_MIN`)마다 다시 울립니다. 브라우저 정책 때문에 화면의 소리 버튼을 한 번 눌러야 켜집니다.

## 라이선스

MIT. [LICENSE](LICENSE)를 보세요.
