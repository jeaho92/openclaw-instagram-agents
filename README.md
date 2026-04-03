# OpenClaw Instagram Multi-Agent System

> Three autonomous AI agents organized as a team — browsing Instagram Reels, researching influencers, and QA-inspecting data quality — all controlled via Chrome DevTools Protocol direct connections.

## Overview

This project demonstrates a **production multi-agent system** built on [OpenClaw](https://github.com/nicepkg/openclaw) that automates Instagram influencer analysis. Three agents operate as **"Team 1"**, with a team lead supervising two workers, communicating through OpenClaw's agent messaging system and recording results to Google Sheets.

### Team 1 (1팀)

| Role | Agent | Name | Responsibility |
|------|-------|------|---------------|
| **Team Lead** | 🐉 도람뿌 (Dorambbu) | `team-lead` | QA inspection, data quality auditing, rework orders |
| **Worker** | 🦞 엠지 (MZ) | `main` | Reels browsing & engagement data collection (CDP :18800) |
| **Worker** | 🔍 서치 (Search) | `research` | Influencer deep research & profiling (CDP :18801) |

### Performance

| Metric | Value |
|--------|-------|
| MZ browsing speed | **~20 reels/minute** |
| Search profiling speed | **~1 influencer/minute** (with 10-20 reels each) |
| Parallelism | **True parallel** (CDP direct, no gateway serialization) |
| Data completeness | Handle, likes, comments, shares, followers, bio, reel views, dates |

## Architecture

```
                    ┌──────────────────────┐
                    │  🐉 도람뿌 (Team Lead)│
                    │  qa-inspect.py       │
                    │  Data QA + Rework    │
                    └──┬──────────────┬────┘
                       │ inspect      │ inspect
                       │ & command    │ & command
               ┌───────▼───┐   ┌─────▼──────┐
               │ 🦞 엠지    │   │ 🔍 서치     │
               │ browse-   │   │ research-  │
               │ reels.py  │   │ influencer │
               └─────┬─────┘   └─────┬──────┘
                     │               │
              CDP :18800       CDP :18801
                     │               │
               ┌─────▼─────┐  ┌─────▼──────┐
               │Chrome (MZ)│  │Chrome(Srch)│
               └─────┬─────┘  └─────┬──────┘
                     │               │
                     └───────┬───────┘
                             ▼
                    ┌────────────────┐
                    │ Google Sheets  │
                    │ MZ + Research  │
                    └────────────────┘
```

For detailed architecture docs, see [docs/architecture.md](docs/architecture.md).

## How It Works

### MZ Agent (엠지) — Reels Browser

1. Opens Instagram Reels feed (`/reels/`)
2. For each reel, executes a **single JavaScript evaluation** that extracts:
   - Current URL
   - Influencer handle (from `aria-label`)
   - Likes, comments, shares (from consecutive number pattern in DOM text)
3. Scrolls to next reel via `ArrowDown` key + `scrollBy`
4. Batch-writes to Google Sheets every 5 reels (with JWT token caching)
5. Every 10 reels, notifies Search agent with new handles
6. Auto-recovers from popups, page crashes, and stuck states

**Speed:** ~20 reels/minute (0.4-0.7s per reel)

### Search Agent (서치) — Influencer Researcher

1. Reads MZ Sheet for new influencer handles
2. For each handle:
   - Visits profile page → extracts followers, bio, category
   - Navigates to reels tab → scrolls to load more reels
   - Clicks each reel thumbnail → extracts views, likes, date from modal
   - When a reel URL matches one from MZ Sheet → marks it as "researched"
   - Watches 5 more reels after the match, then moves on
3. Writes all data to Research Sheet
4. Reports completion via Telegram

**Speed:** ~1 influencer/minute (including 10-20 reels per profile)

### Team Lead (도람뿌) — QA Inspector

1. Reads both MZ Sheet and Research Sheet via Google Sheets API
2. Runs 5-point quality inspection:
   - **MZ data completeness:** N/A ratio, empty handles, duplicate URLs
   - **Research data completeness:** N/A ratio, missing fields
   - **MZ→Research coverage:** Handles in MZ sheet not yet researched
   - **Match verification:** MZ matches properly flagged in Research sheet
   - **Anomaly detection:** Random sample checks for abnormal data
3. If issues found:
   - Sends rework orders to MZ or Search via `openclaw agent --message`
   - Reports critical issues to user via Telegram
4. Outputs JSON report to `qa-result.json`

**Runs on:** HEARTBEAT schedule (every 10-15 minutes)

## Key Innovation: CDP Direct Connection

The biggest performance breakthrough was **bypassing OpenClaw's gateway** and connecting directly to Chrome via WebSocket.

| Approach | Commands/sec | Reels/min |
|----------|-------------|----------|
| OpenClaw CLI (subprocess) | ~1 | ~4.5 |
| **CDP Direct (WebSocket)** | **~20** | **~18-24** |

See [docs/cdp-direct-connection.md](docs/cdp-direct-connection.md) for implementation details.

## Project Structure

```
openclaw-instagram-agents/
├── README.md
├── config/
│   └── openclaw.example.json        # OpenClaw config template (sanitized)
├── agents/
│   ├── mz/                          # MZ Agent (Reels Browser)
│   │   ├── IDENTITY.md              # Agent identity (name, emoji, role)
│   │   ├── HEARTBEAT.md             # Autonomous health checks
│   │   ├── SOUL.md                  # Agent personality framework
│   │   ├── AGENTS.md                # Workspace behavior rules
│   │   ├── BOOTSTRAP.md             # First-run onboarding
│   │   ├── USER.md                  # Human operator info
│   │   ├── TOOLS.md                 # Local config (accounts, APIs)
│   │   ├── scripts/
│   │   │   └── browse-reels.py      # CDP direct reels browser
│   │   └── skills/
│   │       └── browse-reels/
│   │           └── SKILL.md         # Skill definition
│   ├── search/                      # Search Agent (Researcher)
│   │   ├── IDENTITY.md
│   │   ├── HEARTBEAT.md
│   │   ├── SOUL.md
│   │   ├── AGENTS.md
│   │   ├── BOOTSTRAP.md
│   │   ├── USER.md
│   │   ├── TOOLS.md
│   │   ├── scripts/
│   │   │   └── research-influencer.py  # CDP direct researcher
│   │   └── skills/
│   │       └── research-influencer/
│   │           └── SKILL.md
│   └── team-lead/                   # Team Lead (QA Inspector)
│       ├── IDENTITY.md              # Dorambbu identity
│       ├── HEARTBEAT.md             # Periodic QA checks
│       ├── SOUL.md
│       ├── AGENTS.md
│       ├── BOOTSTRAP.md
│       ├── USER.md
│       ├── TOOLS.md
│       ├── scripts/
│       │   └── qa-inspect.py        # Data quality inspection
│       └── skills/
│           └── qa-inspect/
│               └── SKILL.md
└── docs/
    ├── architecture.md              # System architecture deep-dive
    ├── cdp-direct-connection.md     # CDP implementation guide
    └── speed-optimization.md        # Performance optimization journey
```

## Setup

### Prerequisites

- [OpenClaw](https://github.com/nicepkg/openclaw) v2026.3.28+
- Python 3.12+
- Google Chrome
- `websocket-client` Python package
- `cryptography` Python package (for Google Sheets JWT)
- Google Sheets API service account
- Instagram account(s)
- Telegram bot (optional, for notifications)

### Installation

1. **Install dependencies:**

```bash
pip install websocket-client cryptography
```

2. **Configure OpenClaw:**

Copy `config/openclaw.example.json` to `~/.openclaw/openclaw.json` and fill in your:
- Telegram bot token
- Telegram user ID

3. **Set up browser profiles:**

```bash
# Create two Chrome profiles
mkdir -p ~/.openclaw/browser/openclaw/user-data
mkdir -p ~/.openclaw/browser/research/user-data
```

4. **Launch Chrome instances with CDP enabled:**

```bash
# MZ browser (port 18800)
google-chrome --remote-debugging-port=18800 \
  --user-data-dir=~/.openclaw/browser/openclaw/user-data \
  --remote-allow-origins=* \
  --no-first-run --disable-sync

# Research browser (port 18801)
google-chrome --remote-debugging-port=18801 \
  --user-data-dir=~/.openclaw/browser/research/user-data \
  --remote-allow-origins=* \
  --no-first-run --disable-sync
```

5. **Log in to Instagram** in each browser manually (one-time setup).

6. **Set up Google Sheets:**

- Create a Google Cloud service account with Sheets API access
- Save the JSON key to `~/.openclaw/credentials/google-sheets-sa.json`
- Create a spreadsheet and share it with the service account email
- Update the `SPREADSHEET_ID` in both scripts

7. **Copy agent files:**

```bash
# MZ agent
cp -r agents/mz/* ~/.openclaw/workspace/

# Search agent
cp -r agents/search/* ~/.openclaw/workspace-research/
```

### Running

```bash
# Start both agents simultaneously
python3 ~/.openclaw/workspace/scripts/browse-reels.py 100 &
python3 ~/.openclaw/workspace-research/scripts/research-influencer.py &

# Or let OpenClaw manage them via skills
openclaw agent --agent main --message "릴스 100개 봐"
openclaw agent --agent research --message "리서치 시작해"
```

## OpenClaw Agent Framework

This project uses OpenClaw's agent workspace structure:

| File | Purpose |
|------|---------|
| `SOUL.md` | Agent personality and core values |
| `IDENTITY.md` | Name, emoji, role definition |
| `AGENTS.md` | Workspace behavior rules (memory, safety, communication) |
| `HEARTBEAT.md` | Autonomous health check instructions |
| `BOOTSTRAP.md` | First-run onboarding conversation guide |
| `USER.md` | Information about the human operator |
| `TOOLS.md` | Local configuration (accounts, APIs, credentials) |
| `skills/*/SKILL.md` | Skill definitions (triggers, usage, data schema) |

The framework gives each agent a persistent identity, memory system, and behavioral guidelines. Agents can autonomously:
- Monitor script health via heartbeat checks
- Communicate with each other via `openclaw agent --message`
- Report to the user via Telegram
- Self-recover from errors using multi-step recovery procedures

## Data Schema

### MZ Sheet (릴스 데이터)

| Column | Type | Example |
|--------|------|---------|
| URL | string | `https://www.instagram.com/reels/DWgU1d3AQZX/` |
| Likes | string | `6만` |
| Comments | string | `182` |
| Shares | string | `1264` |
| Handle | string | `@kople_magazine` |
| Research Flag | string | `리서치 확인` (added by Search agent) |

### Research Sheet (인플루언서 분석)

| Column | Type | Example |
|--------|------|---------|
| Handle | string | `@eeru_eeru_` |
| Followers | string | `1만` |
| Profile Info | string | Bio, category, contact |
| Reel URL | string | `https://www.instagram.com/reel/DWlsOXvk7TM/` |
| Views | string | `11.7만` |
| Post Date | string | `2026-03-25` or `2일 전` |
| Likes | string | `1382` |
| MZ Match | string | `O` (if matches MZ sheet URL) |
| Research Date | string | `2026-04-03 20:38` |

## Optimization Techniques

1. **CDP Direct Connection** — 50ms vs 1-2s per browser command ([details](docs/cdp-direct-connection.md))
2. **Single-JS Extraction** — All reel data in one `Runtime.evaluate` call
3. **JWT Token Caching** — Reuse Google Sheets auth token for 1 hour
4. **Batch Sheet Writes** — Write 5 rows at once instead of 1
5. **Minimal Sleep Times** — 0.4-0.7s between reels (just enough for page transition)
6. **Combined Scroll** — ArrowDown + scrollBy for reliable reel advancement

See [docs/speed-optimization.md](docs/speed-optimization.md) for the full optimization journey from 1 reel/min to 20+ reels/min.

## Limitations & Future Work

- **Instagram rate limiting:** At 20+ reels/min, Instagram may throttle or flag the account. Currently mitigated with occasional likes (5% chance) and periodic pauses.
- **DOM structure changes:** Instagram frequently updates its DOM. The JavaScript extraction selectors may need updating.
- **Single machine:** Both Chrome instances run on the same machine. Could be distributed across machines for even more parallelism.
- **No persistent WebSocket reconnection:** If Chrome crashes, the CDP connection drops and the script needs to restart.

## License

MIT

## Credits

Built with [OpenClaw](https://github.com/nicepkg/openclaw) — an open-source AI agent platform.
