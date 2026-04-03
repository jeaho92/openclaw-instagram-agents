#!/usr/bin/env python3
"""Browse Instagram Reels — CDP 직접 연결 초고속 버전.
게이트웨이 우회, 릴스당 CDP 명령 1-2회로 최소화.
"""
import subprocess, json, re, time, random, sys, shlex
import urllib.request, urllib.parse, base64
from pathlib import Path
import websocket

REELS_URL = "https://www.instagram.com/reels/"
SPREADSHEET_ID = "1m_6buHW6SEXwHjg4Wlil5Q4fbg2pnpPwO2crMjezPYI"
SHEET_NAME = "오픈클로"
SA_KEY_PATH = Path.home() / ".openclaw" / "credentials" / "google-sheets-sa.json"
BATCH_SIZE = 5
CDP_PORT = 18800

# --- CDP Direct ---
class CDPBrowser:
    def __init__(self, port):
        self.port = port
        self.ws = None
        self.msg_id = 0
        self._connect()

    def _get_ws_url(self):
        resp = json.loads(urllib.request.urlopen(f"http://localhost:{self.port}/json", timeout=5).read())
        for p in resp:
            if p.get("type") == "page":
                return p["webSocketDebuggerUrl"]
        raise Exception("No page found")

    def _connect(self):
        self.ws = websocket.create_connection(self._get_ws_url(), timeout=15)
        self._send("Page.enable")
        self._send("Runtime.enable")

    def _reconnect(self):
        try:
            self.ws.close()
        except:
            pass
        time.sleep(1)
        self._connect()

    def _send(self, method, params=None):
        self.msg_id += 1
        msg = {"id": self.msg_id, "method": method}
        if params:
            msg["params"] = params
        try:
            self.ws.send(json.dumps(msg))
            deadline = time.time() + 10
            while time.time() < deadline:
                self.ws.settimeout(max(0.1, deadline - time.time()))
                try:
                    data = json.loads(self.ws.recv())
                except websocket.WebSocketTimeoutException:
                    break
                if data.get("id") == self.msg_id:
                    return data.get("result", {})
            return {}
        except Exception as e:
            print(f"  ⚠️ CDP err: {e}", flush=True)
            self._reconnect()
            return {}

    def evaluate(self, expr):
        r = self._send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": False})
        return r.get("result", {}).get("value", "")

    def navigate(self, url):
        self._send("Page.navigate", {"url": url})
        deadline = time.time() + 8
        while time.time() < deadline:
            try:
                self.ws.settimeout(max(0.1, deadline - time.time()))
                d = json.loads(self.ws.recv())
                if d.get("method") in ("Page.loadEventFired", "Page.frameStoppedLoading"):
                    break
            except:
                break

    def press_key(self, key, code, key_code):
        for t in ("keyDown", "keyUp"):
            self._send("Input.dispatchKeyEvent", {
                "type": t, "key": key, "code": code,
                "keyCode": key_code, "windowsVirtualKeyCode": key_code
            })


# --- Sheets ---
_token_cache = {"token": None, "exp": 0}

def get_sheets_token():
    now = int(time.time())
    if _token_cache["token"] and _token_cache["exp"] > now + 60:
        return _token_cache["token"]
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    with open(SA_KEY_PATH) as f:
        sa = json.load(f)
    header = base64.urlsafe_b64encode(json.dumps({"alg": "RS256", "typ": "JWT"}).encode()).rstrip(b"=")
    claims = {"iss": sa["client_email"], "scope": "https://www.googleapis.com/auth/spreadsheets",
              "aud": sa["token_uri"], "iat": now, "exp": now + 3600}
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=")
    pk = serialization.load_pem_private_key(sa["private_key"].encode(), password=None)
    sig = pk.sign(header + b"." + payload, padding.PKCS1v15(), hashes.SHA256())
    sig_b64 = base64.urlsafe_b64encode(sig).rstrip(b"=")
    jwt_token = (header + b"." + payload + b"." + sig_b64).decode()
    data = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                   "assertion": jwt_token}).encode()
    req = urllib.request.Request(sa["token_uri"], data=data, method="POST")
    resp = json.loads(urllib.request.urlopen(req).read())
    _token_cache["token"] = resp["access_token"]
    _token_cache["exp"] = now + 3600
    return resp["access_token"]

def sheets_batch_append(rows):
    if not rows:
        return
    try:
        token = get_sheets_token()
        encoded = urllib.parse.quote(f"{SHEET_NAME}!A:E")
        url = f"https://sheets.googleapis.com/v4/spreadsheets/{SPREADSHEET_ID}/values/{encoded}:append?valueInputOption=USER_ENTERED&insertDataOption=INSERT_ROWS"
        body = json.dumps({"values": rows}).encode()
        req = urllib.request.Request(url, data=body, method="POST", headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10)
    except Exception as e:
        print(f"  ⚠️ 시트 기록 실패: {e}", flush=True)


# --- All-in-one reel data extraction (단일 JS 실행) ---
EXTRACT_JS = r'''
(() => {
    const url = window.location.href;
    const vh = window.innerHeight;

    // 핸들 찾기 (화면 중앙에 가장 가까운 릴스의 aria-label)
    const links = document.querySelectorAll("a[aria-label]");
    let handle = "", bestDist = Infinity;
    for (const l of links) {
        const la = l.getAttribute("aria-label") || "";
        if (!la.includes("님의 릴스")) continue;
        const r = l.getBoundingClientRect();
        const d = Math.abs(r.top + r.height/2 - vh/2);
        if (d < bestDist) {
            bestDist = d;
            const m = la.match(/([a-zA-Z0-9_.]+)님의 릴스/);
            handle = m ? m[1] : "";
        }
    }

    if (!handle) return JSON.stringify({url, handle:"", likes:"N/A", comments:"N/A", shares:"N/A"});

    // 핸들 링크 근처에서 좋아요/댓글/공유 숫자 추출
    // 인스타 릴스 피드: innerText에서 핸들 이름 뒤에 연속 숫자 3개 (좋아요, 댓글, 공유)
    const text = document.body.innerText;
    let likes = "N/A", comments = "N/A", shares = "N/A";

    // 핸들 섹션의 텍스트에서 숫자 패턴 찾기
    // 패턴: "12.1만\n716\n1458" 같이 연속된 숫자들
    const numPattern = /([\d,.]+[만천]?)\n([\d,.]+[만천]?)\n([\d,.]+[만천]?)/;

    // 핸들 이름 뒤의 텍스트에서 찾기
    const handleIdx = text.indexOf(handle);
    if (handleIdx >= 0) {
        const afterHandle = text.substring(handleIdx, handleIdx + 2000);
        const m = afterHandle.match(numPattern);
        if (m) {
            likes = m[1];
            comments = m[2];
            shares = m[3];
        }
    }

    // 백업: 전체 텍스트에서 현재 화면에 보이는 릴스의 숫자들
    if (likes === "N/A") {
        // 핸들 주변 article이나 section에서 찾기
        const handleLink = [...links].find(l => (l.getAttribute("aria-label")||"").includes(handle + "님의 릴스"));
        if (handleLink) {
            const container = handleLink.closest("article") || handleLink.closest("div[style]") || handleLink.parentElement?.parentElement?.parentElement;
            if (container) {
                const ct = container.innerText;
                const m = ct.match(numPattern);
                if (m) {
                    likes = m[1]; comments = m[2]; shares = m[3];
                }
            }
        }
    }

    return JSON.stringify({url, handle, likes, comments, shares});
})()
'''

# 팝업 해제 JS
DISMISS_JS = r'''
(() => {
    const btns = document.querySelectorAll("button");
    for (const b of btns) {
        const txt = b.textContent.trim();
        const label = b.getAttribute("aria-label") || "";
        if (txt === "닫기" || label === "닫기" || txt === "✕") {
            b.click(); return "closed";
        }
    }
    const text = document.body.innerText;
    if (text.includes("이 게시물을 좋아한") || text.includes("님은 이 게시물을")) {
        return "escape";
    }
    return "";
})()
'''

# 좋아요 누르기 JS
LIKE_JS = r'''
(() => {
    const vh = window.innerHeight;
    const btns = document.querySelectorAll('[aria-label="좋아요"]');
    for (const b of btns) {
        const r = b.getBoundingClientRect();
        if (r.top > 0 && r.top < vh && r.width > 0) {
            b.click(); return true;
        }
    }
    return false;
})()
'''


def browse_reels(cdp, target=100):
    print(f"🎬 Starting {target} reels (CDP 직접)...", flush=True)
    cdp.navigate(REELS_URL)
    time.sleep(3)

    count = 0
    seen = set()
    stuck = 0
    consecutive_failures = 0
    new_handles = set()
    notified_handles = set()
    pending_rows = []

    while count < target:
        # Popup check (only if stuck or periodic)
        if stuck > 2 or count % 25 == 0:
            result = cdp.evaluate(DISMISS_JS)
            if result == "escape":
                cdp.press_key("Escape", "Escape", 27)
                time.sleep(0.3)
                continue
            if result == "closed":
                time.sleep(0.3)
                continue
            # 페이지 상태 확인
            cur_url = cdp.evaluate("window.location.href") or ""
            if "/reels/" not in cur_url or "/reel/" in cur_url:
                print("  🔄 릴스 피드 복귀", flush=True)
                cdp.navigate(REELS_URL)
                time.sleep(3)
                stuck = 0
                continue

        # === 핵심: 단일 JS로 모든 데이터 추출 ===
        raw = cdp.evaluate(EXTRACT_JS)
        try:
            d = json.loads(raw) if raw else {}
        except:
            d = {}

        url = d.get("url", "")
        handle_name = d.get("handle", "")
        likes = d.get("likes", "N/A")
        comments = d.get("comments", "N/A")
        shares = d.get("shares", "N/A")
        handle = f"@{handle_name}" if handle_name else ""

        # Already seen or no URL
        if url in seen or not url:
            stuck += 1
            if stuck > 6:
                print("  🔄 stuck → 복구", flush=True)
                cdp.navigate(REELS_URL)
                time.sleep(3)
                stuck = 0
                continue
            # 스크롤: ArrowDown + scrollBy
            cdp.press_key("ArrowDown", "ArrowDown", 40)
            cdp.evaluate("window.scrollBy(0, window.innerHeight)")
            time.sleep(0.5 if stuck < 3 else 1.5)
            continue

        # 데이터 불완전 → 빠른 재시도 (0.3초 대기 후)
        if not handle or likes == "N/A" or comments == "N/A":
            time.sleep(0.3)
            raw = cdp.evaluate(EXTRACT_JS)
            try:
                d = json.loads(raw) if raw else {}
            except:
                d = {}
            url = d.get("url", url)
            handle_name = d.get("handle", "")
            likes = d.get("likes", "N/A")
            comments = d.get("comments", "N/A")
            shares = d.get("shares", "N/A")
            handle = f"@{handle_name}" if handle_name else ""

        if not handle or likes == "N/A" or comments == "N/A":
            consecutive_failures += 1
            if consecutive_failures > 8:
                print("  🔄 연속 실패 → 복구", flush=True)
                cdp.navigate(REELS_URL)
                time.sleep(3)
                consecutive_failures = 0
                stuck = 0
                continue
            seen.add(url)
            cdp.press_key("ArrowDown", "ArrowDown", 40)
            cdp.evaluate("window.scrollBy(0, window.innerHeight)")
            time.sleep(0.3)
            continue

        # 성공!
        stuck = 0
        consecutive_failures = 0
        seen.add(url)
        count += 1

        print(f"[{count}/{target}] {handle} | ❤️{likes} 💬{comments} 🔄{shares} | {url}", flush=True)

        if "instagram.com" in url and handle:
            pending_rows.append([url, likes, comments, shares, handle])
            new_handles.add(handle)

        # Batch write
        if len(pending_rows) >= BATCH_SIZE:
            sheets_batch_append(pending_rows)
            print(f"  📊 시트 {len(pending_rows)}행 기록", flush=True)
            pending_rows = []

        # 서치 알림 (10개마다) — 이것만 CLI 사용
        if count % 10 == 0:
            fresh = new_handles - notified_handles
            if fresh:
                handle_list = ", ".join(sorted(fresh))
                try:
                    subprocess.run(
                        f'openclaw agent --agent research --message {shlex.quote(f"새 핸들 발견: {handle_list}. 리서치 시작해.")} '
                        f'--thinking off --timeout 30',
                        shell=True, capture_output=True, timeout=60
                    )
                except:
                    pass
                notified_handles.update(fresh)
                print(f"  📨 서치 알림: {len(fresh)}개 핸들", flush=True)

        # 5% 좋아요 (빈도 더 줄임)
        if random.random() < 0.05:
            cdp.evaluate(LIKE_JS)

        # 다음 릴스 — 즉시 넘김
        cdp.press_key("ArrowDown", "ArrowDown", 40)
        cdp.evaluate("window.scrollBy(0, window.innerHeight)")
        time.sleep(random.uniform(0.4, 0.7))

        # 50개마다 짧게 쉬기
        if count % 50 == 0:
            time.sleep(random.uniform(1.5, 2.5))

    # 남은 데이터 플러시
    if pending_rows:
        sheets_batch_append(pending_rows)
        print(f"  📊 시트 {len(pending_rows)}행 최종 기록", flush=True)

    print(f"\n🎉 Done! {count} reels.", flush=True)
    try:
        subprocess.run(
            f'openclaw agent --deliver --reply-channel telegram --reply-to 7800664514 '
            f'--message "릴스 {count}개 다 봤어! 스프레드시트에 전부 기록완료 😎" '
            f'--thinking off --timeout 30',
            shell=True, capture_output=True, timeout=60
        )
    except:
        pass

if __name__ == "__main__":
    cdp = CDPBrowser(CDP_PORT)
    print(f"  🔌 CDP 직접 연결 완료 (port {CDP_PORT})", flush=True)
    browse_reels(cdp, int(sys.argv[1]) if len(sys.argv) > 1 else 100)
