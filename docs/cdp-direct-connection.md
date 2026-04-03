# CDP Direct Connection

## Problem

OpenClaw's browser gateway serializes all browser commands through a single port (18789). When two agents (MZ + Search) both try to control their respective Chrome instances, commands queue up:

```
Timeline:
0ms    MZ: evaluate(extract_js)  → gateway → Chrome:18800
50ms   Search: navigate(url)     → gateway → BLOCKED (waiting for MZ)
1200ms MZ response returns       → gateway free
1250ms Search: navigate executes → gateway → Chrome:18801
2400ms Search response returns
```

**Result:** Each agent waits for the other. Effective speed is halved (or worse with many commands).

## Solution

Bypass the gateway entirely. Connect each Python script directly to its Chrome instance via WebSocket using the Chrome DevTools Protocol (CDP).

### Step 1: Launch Chrome with Remote Origins

Chrome blocks WebSocket connections from localhost by default. Add the flag:

```bash
/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome \
  --remote-debugging-port=18800 \
  --user-data-dir=~/.openclaw/browser/openclaw/user-data \
  --remote-allow-origins=* \
  # ... other flags
```

### Step 2: Discover WebSocket URL

```python
import urllib.request, json

# Get active page's WebSocket URL
resp = json.loads(urllib.request.urlopen("http://localhost:18800/json").read())
for page in resp:
    if page["type"] == "page":
        ws_url = page["webSocketDebuggerUrl"]
        # ws://localhost:18800/devtools/page/XXXXX
        break
```

### Step 3: Connect and Send Commands

```python
import websocket, json

ws = websocket.create_connection(ws_url, timeout=15)

# Enable domains
ws.send(json.dumps({"id": 1, "method": "Page.enable"}))
ws.recv()

# Navigate
ws.send(json.dumps({
    "id": 2,
    "method": "Page.navigate",
    "params": {"url": "https://www.instagram.com/reels/"}
}))
ws.recv()

# Evaluate JavaScript
ws.send(json.dumps({
    "id": 3,
    "method": "Runtime.evaluate",
    "params": {
        "expression": "document.title",
        "returnByValue": True
    }
}))
result = json.loads(ws.recv())
print(result["result"]["result"]["value"])
```

### Step 4: Handle Events

CDP sends many event messages (Page.loadEventFired, Runtime.consoleAPICalled, etc.) alongside command responses. The client must filter by message ID:

```python
def send_command(ws, method, params=None):
    msg_id = next_id()
    ws.send(json.dumps({"id": msg_id, "method": method, "params": params or {}}))

    deadline = time.time() + 10
    while time.time() < deadline:
        data = json.loads(ws.recv())
        if data.get("id") == msg_id:  # Our response
            return data.get("result", {})
        # else: it's an event, skip it
    return {}
```

## CDP Commands Used

| Action | CDP Method | Notes |
|--------|-----------|-------|
| Navigate | `Page.navigate` | Wait for `Page.loadEventFired` |
| Evaluate JS | `Runtime.evaluate` | `returnByValue: true` for simple values |
| Key press | `Input.dispatchKeyEvent` | keyDown + keyUp pair |
| Get URL | `Runtime.evaluate` | `window.location.href` |
| Scroll | `Runtime.evaluate` | `window.scrollBy(0, height)` |
| Click element | `Runtime.evaluate` | `element.click()` via JS |

## Performance Results

Measured on Instagram Reels browsing (100 reels):

| Approach | Reels/min | Latency/command | Parallelism |
|----------|----------|-----------------|-------------|
| OpenClaw CLI | ~4.5 | 1-2 sec | None (gateway serialized) |
| CDP Direct | ~18-24 | 50-100ms | Full parallel |

**4-5x speedup** from eliminating:
1. Subprocess spawn overhead (~200ms per command)
2. Gateway routing overhead (~100ms per command)
3. Gateway serialization (wait for other agent's commands)

## Dependencies

```bash
pip install websocket-client
```

Only standard library + `websocket-client` needed. No OpenClaw SDK required for the scripts themselves.
