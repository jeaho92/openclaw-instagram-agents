# Architecture

## System Overview

This project implements a **multi-agent Instagram automation system** built on [OpenClaw](https://github.com/nicepkg/openclaw), an open-source AI agent platform. Two autonomous AI agents work in parallel, each controlling its own Chrome browser instance via Chrome DevTools Protocol (CDP) direct connections.

```
                    ┌──────────────────────────────────────┐
                    │            Google Sheets              │
                    │  ┌──────────┐  ┌───────────────────┐ │
                    │  │ MZ Sheet │  │ Research Sheet     │ │
                    │  │ (릴스)    │  │ (인플루언서 분석)   │ │
                    │  └────▲─────┘  └────▲──────────────┘ │
                    └───────┼─────────────┼────────────────┘
                            │             │
            ┌───────────────┼─────────────┼───────────────┐
            │               │             │               │
     ┌──────┴──────┐  ┌────┴───┐   ┌────┴───┐    ┌──────┴──────┐
     │  엠지 (MZ)  │  │  CDP   │   │  CDP   │    │ 서치 (Search)│
     │  Agent      │──│ :18800 │   │ :18801 │──  │  Agent       │
     │  browse-    │  │        │   │        │    │  research-   │
     │  reels.py   │  │ Chrome │   │ Chrome │    │  influencer  │
     └──────┬──────┘  │  (MZ)  │   │(Search)│    └──────┬──────┘
            │         └────────┘   └────────┘           │
            │                                           │
            └───────────── Message Bus ─────────────────┘
                    (openclaw agent --message)
```

## Key Design Decisions

### 1. Hybrid Agent Architecture

**AI agents as "brains", scripts for "muscles".**

Instead of having AI agents perform every browser action through LLM inference (which is slow and expensive), we use deterministic Python scripts for repetitive work:

| Component | Handled by | Why |
|-----------|-----------|-----|
| Browsing reels | Python script | Repetitive, deterministic, no judgment needed |
| Data extraction | JavaScript (via CDP) | DOM parsing is pure logic |
| Sheet writing | Python (Google Sheets API) | Batch operations, token caching |
| Popup recovery | Python script | Pattern matching, rule-based |
| Inter-agent comms | OpenClaw CLI | Agent-to-agent messaging |
| When to research | AI agent | Judgment: which handles are worth investigating |
| Error recovery | AI agent | Complex diagnosis via HEARTBEAT.md |

**Token savings:** A pure AI approach for 100 reels would cost ~$2-5 in API calls. The hybrid approach costs near $0 for the script execution, with AI only invoked for judgment calls.

### 2. CDP Direct Connection (vs Gateway)

**The gateway serialization problem:**

OpenClaw's gateway (port 18789) serializes all browser commands. When two agents send commands simultaneously, one blocks until the other completes:

```
Agent A: navigate → [GATEWAY QUEUE] → Chrome A    (Agent B waits...)
Agent B: evaluate → [GATEWAY QUEUE] → Chrome B    (delayed by ~2s)
```

**The CDP direct solution:**

Each script connects directly to its Chrome instance via WebSocket:

```
Agent A: navigate → [WebSocket :18800] → Chrome A  (instant)
Agent B: evaluate → [WebSocket :18801] → Chrome B  (instant, parallel)
```

**Performance impact:**

| Metric | CLI via Gateway | CDP Direct |
|--------|----------------|------------|
| Command latency | 1-2 seconds | 50-100ms |
| Reels per minute | ~4.5 | ~18-24 |
| Parallelism | Sequential | True parallel |

**Implementation detail:** Chrome must be launched with `--remote-allow-origins=*` flag to accept WebSocket connections from localhost.

### 3. Batch Sheet Writes

Instead of writing to Google Sheets after every reel (which adds ~500ms per reel due to HTTP overhead + JWT token generation), we:

1. Cache the JWT access token (reuse for 1 hour)
2. Accumulate rows in a buffer
3. Flush the buffer every N reels (configurable, default 5)

This reduces sheet API calls from 100 (one per reel) to 20 (one per 5 reels).

### 4. Single-JS-Call Data Extraction

For MZ agent, all reel data (URL, handle, likes, comments, shares) is extracted in **one JavaScript evaluation**:

```javascript
// One CDP call extracts everything — no snapshot needed
(() => {
    const url = window.location.href;
    // Find handle from aria-label of nearest reel link
    // Find likes/comments/shares from consecutive number pattern
    return JSON.stringify({url, handle, likes, comments, shares});
})()
```

This reduces per-reel CDP commands from 3-4 (old CLI approach) to 1-2 (CDP direct).

## Agent Communication

Agents communicate via OpenClaw's built-in agent messaging:

```bash
# MZ notifies Search every 10 reels
openclaw agent --agent research --message "New handles: @user1, @user2. Start research."

# Search reports completion via Telegram
openclaw agent --deliver --reply-channel telegram --reply-to <USER_ID> --message "Research complete!"
```

The HEARTBEAT.md system allows each agent to autonomously monitor its counterpart and self-recover.

## Data Flow

```
1. MZ browses reels feed
   ↓
2. For each reel: extract handle + engagement metrics
   ↓
3. Batch write to MZ Sheet (every 5 reels)
   ↓
4. Every 10 reels: notify Search agent with new handles
   ↓
5. Search reads MZ Sheet for handles to investigate
   ↓
6. For each handle: visit profile → collect followers/bio
   ↓
7. Browse handle's reels tab → find MZ-matched reel
   ↓
8. After match: watch 5 more reels → write to Research Sheet
   ↓
9. Mark MZ Sheet row as "researched"
   ↓
10. Report to user via Telegram
```
