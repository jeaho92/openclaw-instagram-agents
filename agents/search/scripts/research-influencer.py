#!/usr/bin/env python3
"""Research Agent: CDP 직접 연결로 인플루언서 리서치.

게이트웨이를 거치지 않고 Chrome CDP (port 18801)에 직접 WebSocket 연결.
엠지와 완전히 독립적으로 동시 실행 가능.
"""
import subprocess, json, re, time, random, sys, shlex, threading
import urllib.request, urllib.parse, base64
from pathlib import Path
import websocket

# --- Config ---
SPREADSHEET_ID = "1m_6buHW6SEXwHjg4Wlil5Q4fbg2pnpPwO2crMjezPYI"
MZ_SHEET = "오픈클로"
RESEARCH_SHEET = "오픈클로 리서치 에이전트"
SA_KEY_PATH = Path.home() / ".openclaw" / "credentials" / "research-sheets-sa.json"
EXTRA_AFTER_MATCH = 5
CDP_PORT = 18801

# --- CDP Direct Connection ---
class CDPBrowser:
    """Chrome DevTools Protocol 직접 연결 — 게이트웨이 우회."""

    def __init__(self, port=CDP_PORT):
        self.port = port
        self.ws = None
        self.msg_id = 0
        self._connect()

    def _get_ws_url(self):
        """활성 페이지의 WebSocket URL 가져오기."""
        url = f"http://localhost:{self.port}/json"
        resp = json.loads(urllib.request.urlopen(url, timeout=5).read())
        for page in resp:
            if page.get("type") == "page":
                return page["webSocketDebuggerUrl"]
        raise Exception("No active page found")

    def _connect(self):
        """WebSocket 연결."""
        ws_url = self._get_ws_url()
        self.ws = websocket.create_connection(ws_url, timeout=15)
        # Enable necessary domains
        self._send("Page.enable")
        self._send("Runtime.enable")
        print(f"  🔌 CDP 직접 연결 완료 (port {self.port})", flush=True)

    def _reconnect(self):
        """재연결."""
        try:
            self.ws.close()
        except:
            pass
        time.sleep(1)
        self._connect()

    def _send(self, method, params=None):
        """CDP 명령 전송 + 응답 대기."""
        self.msg_id += 1
        msg = {"id": self.msg_id, "method": method}
        if params:
            msg["params"] = params
        try:
            self.ws.send(json.dumps(msg))
            # Read responses until we get our ID
            deadline = time.time() + 15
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
            print(f"  ⚠️ CDP 에러: {e}, 재연결...", flush=True)
            self._reconnect()
            return {}

    def navigate(self, url):
        """페이지 이동."""
        result = self._send("Page.navigate", {"url": url})
        # Wait for load
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                self.ws.settimeout(max(0.1, deadline - time.time()))
                data = json.loads(self.ws.recv())
                if data.get("method") == "Page.loadEventFired":
                    break
                if data.get("method") == "Page.frameStoppedLoading":
                    break
            except:
                break
        return result

    def evaluate(self, expression):
        """JavaScript 실행."""
        result = self._send("Runtime.evaluate", {
            "expression": expression,
            "returnByValue": True,
            "awaitPromise": False
        })
        value = result.get("result", {}).get("value", "")
        return value if value else ""

    def get_url(self):
        """현재 URL."""
        return self.evaluate("window.location.href") or ""

    def scroll_by(self, x, y):
        """스크롤."""
        self.evaluate(f"window.scrollBy({x}, {y})")

    def press_key(self, key):
        """키 입력 (Escape 등)."""
        key_map = {
            "Escape": {"key": "Escape", "code": "Escape", "keyCode": 27, "windowsVirtualKeyCode": 27},
        }
        ki = key_map.get(key, {"key": key, "code": key, "keyCode": 0, "windowsVirtualKeyCode": 0})
        self._send("Input.dispatchKeyEvent", {
            "type": "keyDown", **ki
        })
        self._send("Input.dispatchKeyEvent", {
            "type": "keyUp", **ki
        })

    def click_element(self, selector):
        """CSS selector로 요소 클릭."""
        self.evaluate(f'''
            (() => {{
                const el = document.querySelector({json.dumps(selector)});
                if (el) el.click();
            }})()
        ''')

    def click_by_text(self, text, tag="button"):
        """텍스트로 요소 클릭."""
        self.evaluate(f'''
            (() => {{
                const els = document.querySelectorAll({json.dumps(tag)});
                for (const el of els) {{
                    if (el.textContent.includes({json.dumps(text)})) {{
                        el.click();
                        return;
                    }}
                }}
            }})()
        ''')

    def get_page_text(self):
        """페이지 텍스트 추출 (snapshot 대체)."""
        return self.evaluate("document.body ? document.body.innerText : ''") or ""

    def get_header_text(self):
        """헤더 영역 텍스트 (프로필 정보)."""
        return self.evaluate('(() => { const h = document.querySelector("header"); return h ? h.innerText : ""; })()') or ""

    def get_reel_grid_items(self):
        """릴스 그리드 아이템 추출 — JS로 직접 파싱."""
        result = self.evaluate(r'''
            (() => {
                const items = [];
                const links = document.querySelectorAll('a[href*="/reel/"]');
                for (const link of links) {
                    const href = link.getAttribute('href') || '';
                    const ariaLabel = link.getAttribute('aria-label') || '';
                    const innerText = link.textContent || '';
                    const combined = ariaLabel + ' ' + innerText;

                    // 여러 패턴으로 조회수 추출
                    const viewMatch = combined.match(/조회수[^\d]*([\d,.]+[만천]?)/) ||
                                     combined.match(/([\d,.]+[만천]?)\s*(회|번|views?)/i) ||
                                     combined.match(/▶\s*([\d,.]+[만천]?)/) ||
                                     combined.match(/([\d,]+[만천]?)\s*조회/);
                    const views = viewMatch ? viewMatch[1] : 'N/A';
                    const rect = link.getBoundingClientRect();
                    if (rect.width > 0 && rect.height > 0) {
                        items.push({href: href, views: views, top: rect.top});
                    }
                }
                return JSON.stringify(items);
            })()
        ''')
        try:
            return json.loads(result) if result else []
        except:
            return []

    def click_reel_link(self, href):
        """릴스 링크 클릭."""
        self.evaluate(f'''
            (() => {{
                const links = document.querySelectorAll('a[href*="/reel/"]');
                for (const link of links) {{
                    if (link.getAttribute('href') === {json.dumps(href)}) {{
                        link.click();
                        return;
                    }}
                }}
            }})()
        ''')

    def get_reel_modal_data(self):
        """릴스 모달에서 좋아요, 날짜 추출 — 여러 패턴 시도."""
        result = self.evaluate(r'''
            (() => {
                const text = document.body.innerText;
                let likes = 'N/A', date = 'N/A';

                // 좋아요 — 여러 패턴
                const patterns = [
                    /좋아요\s*([\d,.]+[만천]?)개/,
                    /좋아요\s*([\d,.]+[만천]?)\s/,
                    /(\d[\d,.]*[만천]?)\s*명이 좋아합니다/
                ];
                for (const p of patterns) {
                    const m = text.match(p);
                    if (m) { likes = m[1]; break; }
                }

                // 좋아요가 버튼 안에 있을 때 (aria-label로 검색)
                if (likes === 'N/A') {
                    const btns = document.querySelectorAll('button, [role="button"]');
                    for (const b of btns) {
                        const label = b.getAttribute('aria-label') || '';
                        const lm = label.match(/좋아요\s*([\d,.]+[만천]?)/);
                        if (lm) { likes = lm[1]; break; }
                    }
                }

                // 날짜 — 여러 패턴
                const datePatterns = [
                    /(\d{4}년\s*\d{1,2}월\s*\d{1,2}일)/,
                    /(\d+일\s*전)/,
                    /(\d+주\s*전)/,
                    /(\d+개월\s*전)/,
                    /(\d+시간\s*전)/,
                    /(\d+분\s*전)/
                ];
                for (const p of datePatterns) {
                    const m = text.match(p);
                    if (m) { date = m[1]; break; }
                }

                // time 요소에서 datetime 추출
                if (date === 'N/A') {
                    const timeEl = document.querySelector('time[datetime]');
                    if (timeEl) date = timeEl.getAttribute('datetime').split('T')[0];
                }

                return JSON.stringify({likes, date});
            })()
        ''')
        try:
            return json.loads(result) if result else {"likes": "N/A", "date": "N/A"}
        except:
            return {"likes": "N/A", "date": "N/A"}

    def close_modal(self):
        """모달 닫기."""
        # Try clicking close button first
        closed = self.evaluate('''
            (() => {
                // aria-label="닫기" 버튼
                const btns = document.querySelectorAll('button[aria-label="닫기"], [role="button"][aria-label="닫기"]');
                for (const b of btns) {
                    const r = b.getBoundingClientRect();
                    if (r.width > 0) { b.click(); return true; }
                }
                // SVG close buttons
                const svgBtns = document.querySelectorAll('svg[aria-label="닫기"]');
                for (const s of svgBtns) {
                    const btn = s.closest('button') || s.closest('[role="button"]');
                    if (btn) { btn.click(); return true; }
                }
                return false;
            })()
        ''')
        if not closed:
            self.press_key("Escape")

    def dismiss_popups(self):
        """팝업 닫기."""
        result = self.evaluate('''
            (() => {
                // 닫기 버튼들
                const btns = document.querySelectorAll('button');
                for (const b of btns) {
                    const txt = b.textContent.trim();
                    const label = b.getAttribute('aria-label') || '';
                    if (txt === '닫기' || label === '닫기' || txt === '✕') {
                        b.click();
                        return 'closed';
                    }
                }
                // 좋아요 목록 모달
                const text = document.body.innerText;
                if (text.includes('이 게시물을 좋아한') || text.includes('님은 이 게시물을')) {
                    return 'escape';
                }
                return '';
            })()
        ''')
        if result == 'escape':
            self.press_key("Escape")
            time.sleep(0.5)
            return True
        return result == 'closed'

    def is_healthy(self):
        """페이지 정상 여부."""
        text = self.get_page_text()
        return bool(text) and len(text) > 50

    def recover(self, target_url):
        """페이지 복구."""
        if self.is_healthy():
            return False
        print("  ⚠️ 페이지 이상 감지 → 복구", flush=True)
        # Force reload
        self.evaluate("location.reload(true)")
        time.sleep(4)
        if self.is_healthy():
            return True
        # Navigate
        self.navigate(target_url)
        time.sleep(4)
        return True


# --- Sheets helpers (token caching) ---
_token_cache = {"token": None, "exp": 0}

def get_access_token():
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

def sheets_read(token, range_name):
    encoded = urllib.parse.quote(range_name)
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{SPREADSHEET_ID}/values/{encoded}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    return json.loads(urllib.request.urlopen(req).read()).get("values", [])

def sheets_append(token, sheet, values):
    encoded = urllib.parse.quote(f"{sheet}!A:I")
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{SPREADSHEET_ID}/values/{encoded}:append?valueInputOption=USER_ENTERED&insertDataOption=INSERT_ROWS"
    body = json.dumps({"values": values}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req).read())

def sheets_update_cell(token, range_name, value):
    encoded = urllib.parse.quote(range_name)
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{SPREADSHEET_ID}/values/{encoded}?valueInputOption=USER_ENTERED"
    body = json.dumps({"values": [[value]]}).encode()
    req = urllib.request.Request(url, data=body, method="PUT", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req).read())


# --- Data collection ---
def get_mz_data(token):
    rows = sheets_read(token, f"{MZ_SHEET}!A:F")
    url_to_row = {}
    handles = []
    seen_handles = set()
    for i, row in enumerate(rows):
        if i == 0:
            continue
        if len(row) >= 5 and row[0].startswith("http"):
            url_to_row[row[0]] = i + 1
            handle = row[4].lstrip("@")
            if handle and handle not in seen_handles:
                seen_handles.add(handle)
                handles.append(handle)
    return url_to_row, handles

def get_researched_handles(token):
    rows = sheets_read(token, f"{RESEARCH_SHEET}!A:A")
    handles = set()
    for r in rows:
        if r and r[0].startswith("@"):
            handles.add(r[0].lstrip("@"))
    return handles


def collect_profile_info(cdp, handle):
    """CDP로 프로필 정보 수집."""
    profile_url = f"https://www.instagram.com/{handle}/"
    cdp.navigate(profile_url)
    time.sleep(2)
    cdp.recover(profile_url)
    cdp.dismiss_popups()

    raw = cdp.get_header_text()
    lines = raw.split("\n")

    followers = "N/A"
    for line in lines:
        m = re.search(r'팔로워 ([\d,.]+[만천]?)', line)
        if m:
            followers = m.group(1)
            break

    bio_lines = []
    for line in lines:
        line = line.strip()
        if not line or line == handle:
            continue
        if re.match(r'^게시물 [\d,.]+', line):
            continue
        if re.match(r'^팔로워 [\d,.]+', line):
            continue
        if re.match(r'^팔로우 [\d,.]+', line):
            continue
        if line in ["팔로우", "메시지 보내기", "비슷한 계정"]:
            continue
        bio_lines.append(line)

    profile_info = "\n".join(bio_lines)
    return followers, profile_info


def browse_influencer_reels(cdp, handle, mz_urls):
    """CDP로 인플루언서 릴스 브라우징."""
    reels_url = f"https://www.instagram.com/{handle}/reels/"
    cdp.navigate(reels_url)
    time.sleep(2)
    cdp.recover(reels_url)
    cdp.dismiss_popups()

    reels = []
    matched_url = None
    remaining_after_match = None
    seen_hrefs = set()
    no_new_count = 0
    MAX_NO_NEW = 3

    while no_new_count < MAX_NO_NEW:
        grid_items = cdp.get_reel_grid_items()
        new_items = [g for g in grid_items if g["href"] not in seen_hrefs]

        if not new_items:
            cdp.scroll_by(0, 800)
            time.sleep(1)
            no_new_count += 1
            continue

        no_new_count = 0

        for item in new_items:
            seen_hrefs.add(item["href"])
            cdp.dismiss_popups()

            # Click reel thumbnail
            cdp.click_reel_link(item["href"])
            time.sleep(1.5)

            # Get URL
            url = cdp.get_url()
            if "/reel/" not in url and "/reels/" not in url:
                time.sleep(2)
                url = cdp.get_url()

            # Wait for modal content to load, then get data
            time.sleep(0.5)
            modal_data = cdp.get_reel_modal_data()

            # Check MZ match
            url_normalized = url.replace("/reels/", "/reel/").rstrip("/") + "/"
            is_mz_match = False
            for mz_url in mz_urls:
                mz_normalized = mz_url.replace("/reels/", "/reel/").rstrip("/") + "/"
                if url_normalized == mz_normalized:
                    is_mz_match = True
                    break

            if is_mz_match and matched_url is None:
                matched_url = url
                remaining_after_match = EXTRA_AFTER_MATCH
                print(f"    🎯 MZ 매치! {url} → 다음 {EXTRA_AFTER_MATCH}개 더 확인", flush=True)

            reels.append({
                "url": url,
                "views": item.get("views", "N/A"),
                "likes": modal_data.get("likes", "N/A"),
                "date": modal_data.get("date", "N/A"),
                "mz_match": is_mz_match
            })

            # Close modal
            cdp.close_modal()
            time.sleep(0.3)

            # Verify back on profile
            check_url = cdp.get_url()
            if "/reel/" in check_url:
                cdp.press_key("Escape")
                time.sleep(0.5)

            # Count down AFTER match
            if remaining_after_match is not None and not is_mz_match:
                remaining_after_match -= 1
                if remaining_after_match <= 0:
                    print(f"    ✋ MZ 매치 후 {EXTRA_AFTER_MATCH}개 완료, 종료", flush=True)
                    return reels, matched_url

        # Scroll for more
        cdp.scroll_by(0, 800)
        time.sleep(1.5)

    return reels, matched_url


# --- Main ---
def research_agent():
    token = get_access_token()

    mz_url_to_row, mz_handles = get_mz_data(token)
    already_done = get_researched_handles(token)
    todo = [h for h in mz_handles if h not in already_done]

    if not todo:
        print("✅ MZ 시트의 모든 핸들 리서치 완료!", flush=True)
        return

    print(f"🔍 리서치 에이전트 시작 (CDP 직접 연결): {len(todo)}명", flush=True)
    print(f"   타겟: {', '.join('@' + h for h in todo)}", flush=True)
    print(f"   MZ 릴스 URL: {len(mz_url_to_row)}개", flush=True)

    # CDP 직접 연결
    cdp = CDPBrowser(CDP_PORT)

    # Write headers if empty
    existing = sheets_read(token, f"{RESEARCH_SHEET}!A1:I1")
    if not existing:
        sheets_append(token, RESEARCH_SHEET,
                      [["핸들", "팔로워", "프로필정보", "릴스URL", "조회수", "게시일", "좋아요", "MZ매치", "조사일시"]])

    total_reels = 0

    for idx, handle in enumerate(todo):
        print(f"\n[{idx+1}/{len(todo)}] @{handle} 리서치 시작", flush=True)

        # Step 1: Profile info
        followers, profile_info = collect_profile_info(cdp, handle)
        print(f"  👥 팔로워: {followers}", flush=True)
        if profile_info:
            short = profile_info.replace("\n", " | ")[:80]
            print(f"  📝 {short}", flush=True)

        # Step 2: Browse reels
        reels, matched_url = browse_influencer_reels(cdp, handle, mz_url_to_row)
        print(f"  📹 릴스 {len(reels)}개 분석 완료", flush=True)

        # Step 3: Record to research sheet
        now = time.strftime("%Y-%m-%d %H:%M")
        rows = []
        for ri, reel in enumerate(reels):
            rows.append([
                f"@{handle}",
                followers if ri == 0 else "",
                profile_info if ri == 0 else "",
                reel["url"],
                reel["views"],
                reel["date"],
                reel["likes"],
                "O" if reel["mz_match"] else "",
                now if ri == 0 else ""
            ])
            total_reels += 1

        if not rows:
            rows = [[f"@{handle}", followers, profile_info, "", "", "", "", "", now]]

        token = get_access_token()
        sheets_append(token, RESEARCH_SHEET, rows)

        # Step 4: Mark MZ sheet if match found
        if matched_url:
            matched_normalized = matched_url.replace("/reels/", "/reel/").rstrip("/") + "/"
            for mz_url, row_num in mz_url_to_row.items():
                mz_normalized = mz_url.replace("/reels/", "/reel/").rstrip("/") + "/"
                if matched_normalized == mz_normalized:
                    sheets_update_cell(token, f"{MZ_SHEET}!F{row_num}", "리서치 확인")
                    print(f"  📌 MZ 시트 Row {row_num} '리서치 확인' 표시 완료", flush=True)
                    break

        print(f"  ✅ @{handle} 완료!", flush=True)

        if idx < len(todo) - 1:
            time.sleep(1)

    print(f"\n🎉 리서치 전체 완료! {len(todo)}명, 릴스 {total_reels}개", flush=True)

    # Telegram 알림 (이건 openclaw CLI 사용 — 브라우저가 아니라 무관)
    msg = f"리서치 완료! {len(todo)}명 인플루언서 전부 분석했어\\n총 {total_reels}개 릴스 기록 📊"
    try:
        subprocess.run(
            f'openclaw agent --deliver --reply-channel telegram --reply-to 7800664514 '
            f'--message {shlex.quote(msg)} --thinking off --timeout 30',
            shell=True, capture_output=True, timeout=60
        )
        print("📱 Telegram 전송", flush=True)
    except:
        pass

if __name__ == "__main__":
    research_agent()
