# Speed Optimization Journey

This document traces the iterative performance improvements made to the MZ (reels browsing) agent.

## Iteration 0: Pure AI Agent

**Approach:** AI agent directly controls browser via OpenClaw commands, processes each reel with LLM inference.

- **Speed:** ~1 reel/min
- **Cost:** ~$0.02-0.05 per reel (LLM tokens)
- **Problem:** Every action requires an LLM turn — navigate, read, extract, decide, write. Massive token waste for repetitive work.

## Iteration 1: Script-Based Browsing

**Change:** Move repetitive browsing to a Python script. AI agent only invoked for judgment calls.

```python
# 4 CLI calls per reel
url = run("openclaw browser evaluate --fn '() => window.location.href'")
handle = run("openclaw browser evaluate --fn '() => ...'")
snap = run("openclaw browser snapshot --efficient")
run("openclaw browser press ArrowDown")
```

- **Speed:** ~2-3 reels/min
- **Bottleneck:** 4 subprocess spawns per reel, each taking 1-2 seconds

## Iteration 2: Combined JS Evaluation

**Change:** Merge URL + handle extraction into a single JS call.

```python
# 2-3 CLI calls per reel (down from 4)
combined = js_eval('() => { return url + "|" + handle; }')
snap = snapshot()  # For likes/comments/shares
scroll_next()
```

- **Speed:** ~3-4 reels/min
- **Bottleneck:** Still using CLI subprocess for each command

## Iteration 3: Batch Sheet Writes

**Change:** Instead of writing to Google Sheets after every reel, accumulate and write every 5-10 reels.

```python
# Before: 1 HTTP request per reel (JWT + write)
sheets_append(token, row)

# After: 1 HTTP request per 5 reels, with token caching
pending_rows.append(row)
if len(pending_rows) >= BATCH_SIZE:
    sheets_batch_append(pending_rows)
```

- **Speed:** ~4.5 reels/min
- **Bottleneck:** Gateway serialization (Search agent competing for gateway)

## Iteration 4: CDP Direct Connection

**Change:** Bypass OpenClaw gateway entirely. Connect directly to Chrome via WebSocket CDP.

```python
# Before: subprocess + gateway per command (~1-2s each)
run("openclaw browser evaluate --fn '...'")

# After: WebSocket message (~50-100ms each)
cdp.evaluate("...")
```

- **Speed:** ~18-24 reels/min
- **Key insight:** Gateway was serializing commands from both agents

## Iteration 5: Single-JS All-In-One Extraction

**Change:** Extract ALL reel data (URL, handle, likes, comments, shares) in a single JavaScript evaluation. No need for separate snapshot.

```javascript
// One JS call returns everything
(() => {
    const url = window.location.href;
    // ... find handle from aria-label
    // ... find likes/comments/shares from text pattern
    return JSON.stringify({url, handle, likes, comments, shares});
})()
```

- **Speed:** ~18-24 reels/min (maintained, with better reliability)
- **Calls per reel:** 1 evaluate + 1 keypress = 2 CDP commands total

## Summary

| Iteration | Approach | Reels/min | Improvement |
|-----------|----------|----------|-------------|
| 0 | Pure AI | ~1 | Baseline |
| 1 | Script + CLI | ~2-3 | 2-3x |
| 2 | Combined JS | ~3-4 | 3-4x |
| 3 | Batch sheets | ~4.5 | 4.5x |
| 4 | CDP direct | ~18-24 | **18-24x** |
| 5 | All-in-one JS | ~18-24 | Reliability++ |

**Total improvement: ~20x from the initial approach.**

## Key Takeaways

1. **Subprocess overhead is real.** Each `subprocess.run()` call costs 200-500ms just for process creation. When you need 3-4 calls per item across 100 items, that's 60-200 seconds of pure overhead.

2. **Gateway serialization is a hidden bottleneck.** Even with separate browser profiles, a shared gateway turns parallel work into sequential work.

3. **JavaScript can replace snapshots.** Instead of taking an accessibility tree snapshot and parsing it in Python, run targeted DOM queries directly in the browser. Faster and more reliable.

4. **Batch I/O operations.** Network calls to external APIs (Google Sheets) should be batched. Token caching alone saves ~500ms per batch.

5. **Measure, don't guess.** Each iteration was driven by observing actual bottlenecks, not theoretical optimization.
