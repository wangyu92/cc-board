# cc-board

A status board for many Claude Code sessions, sized for a tablet. It shows which sessions are waiting for you, which just finished, and which are still working, and it chimes when one needs you.

한국어: [README.ko.md](README.ko.md)

![cc-board on an iPad mini, light mode](docs/screenshot.png)

Dark mode: [docs/screenshot-dark.png](docs/screenshot-dark.png). All sessions in the screenshots are made up.

## What it shows

- Sections: Needs you (red) > Just finished (2 h by default, orange) > Working (blue) > Idle (small chips).
- Needs-you cards say why the session is waiting (approval, an answer, an open dialog) and for how long.
- Cards show the session name, the running tool, a one-line summary, the last prompt, the permission mode, context %, model and effort, cost and tokens, memory, and the number of running subagents.
- The header shows counts, today's tokens, 5-hour and weekly limit bars (with when you would run out at the current pace), sound, and keep-awake.
- Tapping a card opens that session on claude.ai/code (for remote sessions).
- Text stays the same size; when the sessions do not fit, the page scrolls. Dark mode follows the device.

## Requirements

- A Linux machine that runs Claude Code, with Docker (compose v2). The board must run on the same machine as the sessions.
- On macOS or without Docker, see "Running without Docker".
- An Anthropic API key, only if you want summaries.

## Install

1. Clone it.
   ```sh
   git clone https://github.com/wangyu92/cc-board.git ~/cc-board
   ```
2. Hook it into your Claude Code statusline. Context %, cost, and limits are only available through the statusline, so this step is needed. In `~/.claude/settings.json`:
   ```json
   "statusLine": {"type": "command", "command": "~/cc-board/hooks/statusline-tee.sh ~/.claude/statusline.sh"}
   ```
   Replace `~/.claude/statusline.sh` with the statusline command you already use. If you have none, leave it out; your terminal statusline will then be empty.
3. Start it. The first run creates `.env` and an access key, then starts the container.
   ```sh
   ~/cc-board/start.sh
   ```
4. Open `http://127.0.0.1:8791` and enter the access key from `~/.config/cc-board/key`. On a tablet, use Share > Add to Home Screen to run it like an app.

The container uses `restart: unless-stopped`, so it comes back after a reboot. Run `./start.sh` again after changing code or `.env`. If you only change `index.html`, open screens reload within 3 seconds without a restart.

## Settings (.env)

| Name | Default | Meaning |
| --- | --- | --- |
| `CCB_HOME` | `$HOME` of the user running start.sh | Home that holds `~/.claude` |
| `CCB_UID`, `CCB_GID` | `id -u`, `id -g` | User the container runs as |
| `CCB_TZ` | Machine time zone | Day boundary for "today" tokens |
| `CCB_HOST`, `CCB_PORT` | `127.0.0.1`, `8791` | Address and port to bind |
| `CCB_AUTH` | `always` | When to require the access key (below) |
| `CCB_LANG` | `en` | Default screen language and summary language (`en`, `ko`) |
| `CCB_SUMMARY_MODEL` | `claude-opus-5-5` | Model for summaries |
| `CCB_DONE_MIN` | `120` | Minutes a finished session stays in "Just finished" |
| `CCB_OLD_HOURS` | `24` | Hours after which an idle session moves to "Idle, older" |
| `CCB_REMIND_MIN` | `5` | Minutes between repeat chimes while a session needs you (`0` = once) |
| `CCB_POLL_SEC` | `3` | Seconds between screen refreshes |
| `CCB_AGENT_STALE_MIN` | `30` | Minutes without activity after which a subagent counts as finished |

## Access key and remote viewing

The board shows parts of your prompts and replies, so do not leave it open without a key. The key is in `~/.config/cc-board/key`. Enter it once and the device remembers it, or open the board with `?key=...`. Ten wrong keys from one IP within 10 minutes block that IP for 15 minutes. Failed attempts go to `~/.cache/cc-board/access.log` and show at the bottom of the screen.

| `CCB_AUTH` | Behavior |
| --- | --- |
| `always` | Every `/api/` request needs the key. |
| `local` | Direct connections from localhost need no key. Requests carrying `X-Real-IP` or `X-Forwarded-For` (through a reverse proxy) still need it. |
| `off` | Never asks for a key. Use only on a network you trust. |

- For viewing from a tablet, a private network such as Tailscale works well. In userspace mode, Tailscale hands tailnet connections to localhost, so `local` opens them without a key.
- To publish it, put an HTTPS reverse proxy in front and make sure the proxy sets `X-Real-IP` or `X-Forwarded-For`. Keep-awake (Wake Lock) only works over HTTPS.
- If you bind `CCB_HOST=0.0.0.0` on a LAN, keep `always`.

## Summaries (optional)

Needs-you and just-finished cards can show a one-line summary of the last prompt and reply, made with the Claude API.

- Summaries turn on when `~/.config/anthropic/api_key` (mode 600) exists. Without Docker, the server also reads `ANTHROPIC_API_KEY`. Without a key the board runs without summaries.
- The last prompt and reply are sent to the Anthropic API, and this costs API credits. Each reply is summarized once. Calls and token counts are logged in `~/.cache/cc-board/summary.log`.
- To show your remaining balance, write your Console balance and its time to `~/.cache/cc-board/balance.json`, for example `{"balance": 12.34, "at": "2026-12-01 09:00:00"}`. The board subtracts summary costs since then.

## Reply box (optional, off by default)

With `CCB_SEND` on, each card gets a Reply button. The text you send is typed into that session's tmux pane and Enter is pressed, exactly as if you typed it at the terminal. Only sessions started inside tmux can receive replies.

Because the session acts on what you type, anyone who can use the board can then drive your sessions. Keep it off unless you need it.

- `CCB_SEND=local`: only direct connections (localhost, or a Tailscale userspace tailnet connection) can send. Requests through a reverse proxy cannot.
- `CCB_SEND=on`: anyone with the access key can send.

To turn it on, add to `.env` and run `./start.sh`:

```
CCB_SEND=local
CCB_TMUX_DIR=/tmp/tmux-1000
COMPOSE_FILE=docker-compose.yml:docker-compose.send.yml
```

`CCB_TMUX_DIR` is the folder of your tmux socket (`${TMUX_TMPDIR:-/tmp}/tmux-$(id -u)`). Before typing, the server checks that the pane still runs that session's process. Cross-site posts are refused.

## Try it with fake data

`python3 docs/demo.py` serves the board with made-up sessions at `http://127.0.0.1:8799`, without reading `~/.claude`. Add `--lang ko` for Korean. The screenshots were made this way.

## Running without Docker

Docker Desktop on macOS cannot see host processes, so every session would look dead. On macOS, or without Docker, run the server directly. Python 3.8 or later is enough; add `pip install anthropic` for summaries.

```sh
CCB_AUTH=always python3 -I ~/cc-board/server.py
```

The memory bar reads Linux `/proc`, so it is missing on macOS. Start-on-boot is up to you (launchd or systemd). This has been tested on Linux only, not yet on macOS.

## Where the data comes from

1. `~/.claude/sessions/*.json`: session name, state (busy, shell, idle, waiting), why it is waiting, remote session ID. Dead pids are skipped.
2. `~/.cache/cc-board/<sessionId>.json`: the statusline JSON saved by the hook (context %, cost, limits, model, effort). It may be missing while a session is quiet; context % is then estimated from the transcript.
3. `~/.claude/projects/*/<sessionId>.jsonl`: the end of the transcript (last prompt, running tool, last reply, permission mode). `tokens.py` counts tokens incrementally (`~/.cache/cc-board/tokens.state`).
4. `<sessionId>/subagents/`: running subagents and workflow agents. Agents with no activity for 30 minutes (`CCB_AGENT_STALE_MIN`) are not counted.

Items 1 and 3 are undocumented Claude Code internals. If Claude Code changes their format, some values may go blank; the board is written to keep running anyway.

## Files

| File | Role |
| --- | --- |
| `server.py` | HTTP server, session data, access key |
| `transcript.py` | Reads the end of each transcript |
| `tokens.py` | Token counts per session and per day |
| `summarizer.py` | One-line summaries with the Claude API (optional) |
| `index.html` | The whole UI (no build step) |
| `hooks/statusline-tee.sh` | Saves the statusline JSON |
| `docs/demo.py` | Demo server with fake sessions |
| `start.sh`, `docker-compose.yml`, `Dockerfile` | Running it |
| `docker-compose.send.yml` | Extra mount for the reply box (optional) |

## Screen options

- `?lang=en` or `?lang=ko` switches the language on that device and remembers it. Otherwise `CCB_LANG` decides.
- `?open=app` opens sessions in the Claude desktop app, `?open=web` opens them on claude.ai. Saved on that device. By default Mac and Windows use the app and other devices use the web.
- `?theme=a|c|0` picks another design; `?theme=auto` returns to the default (paper layout that follows dark mode).
- Sound: two high notes when a session needs you, one low note when one finishes. While a session still needs you, it chimes again every 5 minutes (`CCB_REMIND_MIN`). Browsers require one tap on the sound button before it can play.

## License

MIT. See [LICENSE](LICENSE).
