#!/usr/bin/env python3
"""Research Agent: Investigate influencers recorded by MZ agent.

Process per handle:
1. Read handle from '오픈클로' sheet
2. Visit influencer profile → collect followers, bio, category, contact (all in one column)
3. Go to their reels tab → browse reels one by one from top
4. For each reel: record 조회수, 게시일, 좋아요 to research sheet
5. When a reel URL matches one in MZ sheet:
   - Mark that row in MZ sheet (add "리서치 확인" flag)
   - Watch 5 more reels after the match, then stop this handle
6. Move to next handle until all MZ handles are done
"""
import subprocess, json, re, time, random, sys
import urllib.request, urllib.parse, urllib.error, base64
from pathlib import Path
from playwright.sync_api import sync_playwright
import pyotp

# --- Config ---
SPREADSHEET_ID = "1m_6buHW6SEXwHjg4Wlil5Q4fbg2pnpPwO2crMjezPYI"
MZ_SHEET = "오픈클로"
RESEARCH_SHEET = "오픈클로 리서치 에이전트"
SA_KEY_PATH = Path.home() / ".openclaw" / "credentials" / "research-sheets-sa.json"
EXTRA_AFTER_MATCH = 5

IG_AUTH_PATH = Path.home() / ".openclaw" / "credentials" / "instagram-auth.json"
GOOGLE_TOTP_PATH = Path.home() / ".openclaw" / "credentials" / "research-google-totp.json"

CDP_PORT = 18801
BROWSER_DATA_DIR = str(Path.home() / ".research-browser")
CHROME_PATH = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

# --- Global browser state ---
_pw = None
_browser = None
_page = None

# --- Browser lifecycle ---
def launch_browser():
    """전용 Chrome을 CDP 포트 18801에서 실행하고 Playwright로 연결"""
    global _pw, _browser, _page

    # 이미 연결되어 있으면 확인
    if _page and not _page.is_closed():
        try:
            _page.evaluate("1+1")
            return
        except Exception:
            pass

    # 기존 포트에 Chrome이 떠있는지 확인
    try:
        resp = urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json/version", timeout=2)
        resp.read()
        print(f"  🔗 기존 Chrome (:{CDP_PORT}) 감지, 연결 중...", flush=True)
    except Exception:
        # Chrome 시작
        print(f"  🚀 Chrome 시작 (CDP :{CDP_PORT})...", flush=True)
        subprocess.Popen([
            CHROME_PATH,
            f"--remote-debugging-port={CDP_PORT}",
            f"--user-data-dir={BROWSER_DATA_DIR}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-timer-throttling",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # Chrome 준비 대기
        for _ in range(15):
            time.sleep(1)
            try:
                resp = urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json/version", timeout=2)
                resp.read()
                break
            except Exception:
                continue
        else:
            raise RuntimeError(f"Chrome이 :{CDP_PORT}에서 시작되지 않음")

    # Playwright CDP 연결
    if not _pw:
        _pw = sync_playwright().start()
    _browser = _pw.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP_PORT}")
    contexts = _browser.contexts
    if contexts and contexts[0].pages:
        # chrome:// 내부 페이지 제외하고 실제 탭 찾기
        pages = contexts[0].pages
        real_pages = [p for p in pages if not p.url.startswith("chrome://")]
        if real_pages:
            _page = real_pages[0]
            for extra in real_pages[1:]:
                try:
                    extra.close()
                except Exception:
                    pass
        else:
            _page = _browser.new_page()
    else:
        _page = _browser.new_page()

    # 탭이 응답하는지 확인
    try:
        _page.evaluate("1+1")
    except Exception:
        _page = _browser.new_page()

    print(f"  ✅ 브라우저 연결 완료", flush=True)


def ensure_page():
    """페이지가 살아있는지 확인, 아니면 재연결"""
    global _page, _browser
    try:
        if _page and not _page.is_closed():
            _page.evaluate("1+1")
            return
    except Exception:
        pass

    print("  🔄 브라우저 재연결 시도...", flush=True)
    try:
        if _browser:
            _browser.close()
    except Exception:
        pass
    launch_browser()


def close_browser():
    global _pw, _browser, _page
    try:
        if _browser:
            _browser.close()
    except Exception:
        pass
    try:
        if _pw:
            _pw.stop()
    except Exception:
        pass
    _pw = _browser = _page = None


def login_instagram():
    """인스타그램 로그인 (이미 로그인 상태면 스킵)"""
    ensure_page()
    _page.goto("https://www.instagram.com/", wait_until="domcontentloaded", timeout=30000)
    _wait_for_render()

    # 이미 로그인 상태 확인: 로그인 폼이 없으면 스킵
    url = _page.url
    if "/accounts/login" not in url:
        try:
            login_input = _page.locator('input[name="username"]')
            if not login_input.is_visible(timeout=3000):
                print("  ✅ 이미 인스타그램 로그인 상태", flush=True)
                return
        except Exception:
            print("  ✅ 이미 인스타그램 로그인 상태", flush=True)
            return

    print("  🔐 인스타그램 로그인 시작...", flush=True)
    with open(IG_AUTH_PATH) as f:
        creds = json.load(f)

    # 로그인 페이지로 이동
    if "/accounts/login" not in _page.url:
        _page.goto("https://www.instagram.com/accounts/login/", wait_until="domcontentloaded", timeout=30000)
        time.sleep(2)

    # 쿠키 동의 팝업 처리
    try:
        cookie_btn = _page.locator('button:has-text("Allow all cookies"), button:has-text("모든 쿠키 허용"), button:has-text("Allow essential")').first
        if cookie_btn.is_visible(timeout=2000):
            cookie_btn.click()
            time.sleep(1)
    except Exception:
        pass

    # 아이디/비밀번호 입력
    _page.fill('input[name="username"]', creds["username"])
    _page.fill('input[name="password"]', creds["password"])
    _page.click('button[type="submit"]')
    print("  📧 아이디/비밀번호 입력 완료", flush=True)
    time.sleep(5)

    # 보안 코드 필요 여부 확인
    page_text = _page.evaluate("document.body.innerText")
    current_url = _page.url

    if "suspicious" in current_url or "challenge" in current_url or "보안 코드" in page_text or "인증 코드" in page_text or "security code" in page_text.lower():
        print("  🔒 보안 코드 요청 감지 → Gmail에서 코드 가져오기", flush=True)
        _handle_ig_verification()
    elif "two_factor" in current_url or "2단계" in page_text:
        print("  🔒 2FA 감지", flush=True)
        _handle_ig_verification()

    # "나중에 하기" 등 팝업 처리
    time.sleep(2)
    _dismiss_login_popups()

    # 로그인 확인
    final_url = _page.url
    if "/accounts/login" not in final_url:
        print("  ✅ 인스타그램 로그인 성공!", flush=True)
    else:
        print("  ⚠️ 로그인 상태 불확실 — 계속 진행", flush=True)


def _handle_ig_verification():
    """인스타그램 보안 코드를 Gmail 웹에서 가져와 입력"""
    # 이메일로 전송 버튼이 있으면 클릭
    try:
        email_btn = _page.locator('button:has-text("이메일"), button:has-text("email"), button:has-text("Send")').first
        if email_btn.is_visible(timeout=3000):
            email_btn.click()
            time.sleep(3)
    except Exception:
        pass

    # Gmail 웹에서 인증 코드 읽기
    time.sleep(10)  # 이메일 도착 대기
    code = _fetch_ig_code_from_gmail()

    if code:
        print(f"  📬 인증코드 수신: {code}", flush=True)
        # 코드 입력 필드 찾기
        code_input = _page.locator('input[name="security_code"], input[name="verificationCode"], input[placeholder*="코드"], input[placeholder*="code"], input[type="number"]').first
        try:
            code_input.fill(code)
            time.sleep(1)
            # 확인 버튼
            submit_btn = _page.locator('button[type="submit"], button:has-text("확인"), button:has-text("Confirm"), button:has-text("Submit")').first
            submit_btn.click()
            time.sleep(5)
            print("  ✅ 인증코드 입력 완료", flush=True)
        except Exception as e:
            print(f"  ⚠️ 인증코드 입력 실패: {e}", flush=True)
    else:
        print("  ❌ Gmail에서 인증코드를 찾지 못함", flush=True)


def _fetch_ig_code_from_gmail():
    """Gmail 웹에서 인스타그램 인증 코드를 가져옴"""
    new_page = _browser.contexts[0].new_page()
    try:
        new_page.goto("https://mail.google.com/", wait_until="domcontentloaded", timeout=30000)
        time.sleep(3)

        # Google 로그인 필요한 경우
        if "accounts.google.com" in new_page.url:
            print("  📧 Google 로그인 중...", flush=True)
            with open(IG_AUTH_PATH) as f:
                creds = json.load(f)

            # 이메일 입력
            try:
                new_page.fill('input[type="email"]', creds["recovery_email"])
                new_page.click('#identifierNext')
                time.sleep(3)
            except Exception:
                pass

            # 비밀번호 입력
            try:
                new_page.fill('input[type="password"]', creds["password"])
                new_page.click('#passwordNext')
                time.sleep(3)
            except Exception:
                pass

            # Google TOTP 인증
            page_text = new_page.evaluate("document.body.innerText")
            if "2단계" in page_text or "인증" in page_text or "verification" in page_text.lower():
                with open(GOOGLE_TOTP_PATH) as f:
                    totp_data = json.load(f)
                totp = pyotp.TOTP(totp_data["secret_b32"])
                code = totp.now()
                print(f"  🔑 Google TOTP 코드 생성: {code}", flush=True)
                try:
                    new_page.fill('input[type="tel"]', code)
                    new_page.click('#totpNext')
                    time.sleep(5)
                except Exception:
                    # 다른 형태의 TOTP 입력
                    totp_input = new_page.locator('input[name="totpPin"], input[type="tel"]').first
                    totp_input.fill(code)
                    new_page.keyboard.press("Enter")
                    time.sleep(5)

        # Gmail 로드 대기
        time.sleep(3)

        # 인스타그램 메일 검색
        new_page.goto("https://mail.google.com/mail/u/0/#search/from%3Ainstagram+newer_than%3A1h",
                      wait_until="domcontentloaded", timeout=30000)
        time.sleep(5)

        # 최신 메일 클릭
        try:
            first_row = new_page.locator('tr.zA').first
            first_row.click()
            time.sleep(3)
        except Exception:
            print("  ⚠️ 인스타그램 메일을 찾지 못함", flush=True)
            return None

        # 메일 본문에서 6자리 코드 추출
        body_text = new_page.evaluate("document.body.innerText")
        m = re.search(r'\b(\d{6})\b', body_text)
        if m:
            return m.group(1)

        # 코드 패턴이 다른 경우
        m = re.search(r'(?:코드|code|인증)[:\s]*(\d{6})', body_text, re.IGNORECASE)
        if m:
            return m.group(1)

        return None
    except Exception as e:
        print(f"  ⚠️ Gmail 접근 오류: {e}", flush=True)
        return None
    finally:
        new_page.close()


def _dismiss_login_popups():
    """로그인 후 나오는 각종 팝업 처리"""
    for _ in range(3):
        try:
            page_text = _page.evaluate("document.body.innerText")
            # "나중에 하기" / "Not Now"
            later_btn = _page.locator('button:has-text("나중에 하기"), button:has-text("Not Now"), button:has-text("Not now")').first
            if later_btn.is_visible(timeout=2000):
                later_btn.click()
                time.sleep(2)
                continue
        except Exception:
            pass
        break


def goto(url):
    ensure_page()
    try:
        _page.goto(url, wait_until="domcontentloaded", timeout=30000)
    except Exception as e:
        # HTTP 에러(404, 403 등) 또는 타임아웃 → 페이지 이동 실패로 처리
        if "ERR_HTTP_RESPONSE_CODE_FAILURE" in str(e) or "net::" in str(e):
            return  # 실패해도 계속 진행 (caller에서 URL 체크로 판별)
        raise
    _wait_for_render()


def _wait_for_render(timeout=10):
    """SPA 렌더링 대기 — body.textContent가 충분히 찰 때까지"""
    for _ in range(timeout * 2):
        try:
            length = _page.evaluate("document.body ? document.body.textContent.length : 0")
            if length > 500:
                return
        except Exception:
            pass
        time.sleep(0.5)


def js(expression):
    ensure_page()
    return _page.evaluate(expression)


def content():
    ensure_page()
    return _page.content()


# --- Sheets helpers ---
_token_cache = {"token": None, "expires_at": 0}
TOKEN_EXPIRY_MARGIN = 300

def get_access_token():
    now = int(time.time())
    if _token_cache["token"] and now < _token_cache["expires_at"] - TOKEN_EXPIRY_MARGIN:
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
    access_token = json.loads(urllib.request.urlopen(req).read())["access_token"]
    _token_cache["token"] = access_token
    _token_cache["expires_at"] = now + 3600
    return access_token


def _sheets_request(req, retries=3):
    for attempt in range(retries):
        try:
            return json.loads(urllib.request.urlopen(req).read())
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries - 1:
                wait = 2 ** attempt * 5
                print(f"  [WARN] Sheets API 429 → {wait}초 대기 (재시도 {attempt+1}/{retries})", flush=True)
                time.sleep(wait)
                continue
            raise


def sheets_read(token, range_name):
    encoded = urllib.parse.quote(range_name)
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{SPREADSHEET_ID}/values/{encoded}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    return _sheets_request(req).get("values", [])


def sheets_append(token, sheet, values):
    encoded = urllib.parse.quote(f"{sheet}!A:H")
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{SPREADSHEET_ID}/values/{encoded}:append?valueInputOption=USER_ENTERED&insertDataOption=INSERT_ROWS"
    body = json.dumps({"values": values}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    return _sheets_request(req)


def sheets_update_cell(token, range_name, value):
    encoded = urllib.parse.quote(range_name)
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{SPREADSHEET_ID}/values/{encoded}?valueInputOption=USER_ENTERED"
    body = json.dumps({"values": [[value]]}).encode()
    req = urllib.request.Request(url, data=body, method="PUT", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    return _sheets_request(req)


# --- Page helpers ---
def is_page_healthy():
    try:
        url = _page.url
        body_len = js("document.body ? document.body.textContent.length : 0")
        return "instagram.com" in url and body_len > 500
    except Exception:
        return False


def recover_page(target_url):
    if is_page_healthy():
        return False

    print("  ⚠️ 페이지 이상 감지 → 복구 시작", flush=True)

    # Step 1: 새로고침
    print("  🔄 Step 1: 새로고침", flush=True)
    try:
        _page.reload(wait_until="domcontentloaded", timeout=15000)
        _wait_for_render()
    except Exception:
        pass
    if is_page_healthy():
        print("  ✅ 새로고침으로 복구 완료", flush=True)
        return True

    # Step 2: URL 재접속
    print("  🔄 Step 2: URL 재접속", flush=True)
    try:
        goto(target_url)
    except Exception:
        pass
    if is_page_healthy():
        print("  ✅ 재접속으로 복구 완료", flush=True)
        return True

    # Step 3: 브라우저 재연결
    print("  🔄 Step 3: 브라우저 재연결", flush=True)
    ensure_page()
    try:
        goto(target_url)
    except Exception:
        pass
    if is_page_healthy():
        print("  ✅ 브라우저 재연결로 복구 완료", flush=True)
        return True

    print("  ❌ 복구 실패 — 계속 시도", flush=True)
    return True


def dismiss_popups():
    try:
        # "닫기" 버튼 또는 X 버튼 클릭
        close_btn = _page.locator('button:has-text("닫기"), [aria-label="닫기"], button:has-text("✕")').first
        if close_btn.is_visible(timeout=500):
            close_btn.click()
            time.sleep(0.5)
            return True
    except Exception:
        pass
    try:
        # 좋아요 모달 등 ESC로 닫기
        body_text = js("document.body.textContent.slice(0, 3000)")
        if any(kw in body_text for kw in ['이 게시물을 좋아한', '님은 이 게시물을']):
            _page.keyboard.press("Escape")
            time.sleep(0.5)
            return True
    except Exception:
        pass
    return False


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
            confirmed = len(row) >= 6 and row[5].strip() == "리서치 확인"
            if handle and handle not in seen_handles and not confirmed:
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


def collect_profile_info(handle):
    profile_url = f"https://www.instagram.com/{handle}/"
    goto(profile_url)
    time.sleep(random.uniform(2, 3))
    recover_page(profile_url)
    dismiss_popups()

    raw = js('(() => { const h = document.querySelector("header"); return h ? h.textContent : ""; })()')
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


def get_grid_reels(seen_hrefs):
    """그리드에서 릴스 href + 조회수 수집"""
    try:
        dom_rows = js(r'''(() => {
            const out = [];
            // /username/reel/ID 또는 /reel/ID 패턴
            const anchors = Array.from(document.querySelectorAll('a[href]'));
            for (const a of anchors) {
                const href = a.href || '';
                if (!href) continue;
                if (!/\/reel\/[A-Za-z0-9_\-]+/.test(href)) continue;
                const txt = (a.innerText || a.getAttribute('aria-label') || a.textContent || '').replace(/\s+/g, ' ').trim();
                const m = txt.match(/([\d,.]+\s*[만천억]?)/);
                out.push({ href, views: m ? m[1].replace(/\s+/g, '') : '' });
            }
            return out;
        })()''')
    except Exception:
        return []

    grid_reels = []
    seen_ids = set()
    for row in dom_rows:
        href = row.get('href', '').strip()
        if not href:
            continue
        # 릴스 ID 추출로 중복 제거
        reel_id_match = re.search(r'/reel/([A-Za-z0-9_\-]+)', href)
        if not reel_id_match:
            continue
        reel_id = reel_id_match.group(1)
        normalized = f"https://www.instagram.com/reel/{reel_id}/"
        if normalized in seen_hrefs or reel_id in seen_ids:
            continue
        seen_ids.add(reel_id)
        views = (row.get('views') or '').strip() or '미노출'
        grid_reels.append({"views": views, "href": href, "normalized": normalized, "reel_id": reel_id})
    return grid_reels


def extract_reel_data_from_modal():
    """그리드 클릭(모달) 또는 직접 URL 방문 후 좋아요, 게시일 추출"""
    likes = "N/A"
    post_date = "N/A"

    # 컨텐츠 로딩 대기: article 또는 dialog 등장, 최대 8초
    for _ in range(16):
        try:
            count = _page.locator('article, [role="dialog"]').count()
            if count > 0:
                break
        except Exception:
            pass
        time.sleep(0.5)

    # 좋아요 로딩까지 추가 대기 (좋아요 텍스트가 나올 때까지)
    tc = ""
    for _ in range(10):
        try:
            tc = js("document.body.textContent")
            if re.search(r'좋아요|likes', tc, re.IGNORECASE):
                break
        except Exception:
            pass
        time.sleep(0.5)
    if not tc:
        try:
            tc = js("document.body.textContent")
        except Exception:
            tc = ""

    # 좋아요 패턴 (모달 + 풀스크린 플레이어 모두 처리)
    like_patterns = [
        r'좋아요\s*([\d,.]+[만천억]?)개',        # 모달: "좋아요 774개"
        r'좋아요([\d,.]+[만천억]?)',              # 풀스크린: "좋아요31" (숫자 바로 붙음)
        r'([\d,.]+[만천억]?)개의 좋아요',         # "774개의 좋아요"
        r'([\d,.]+[만천억]?)\s*좋아요',           # "774 좋아요"
        r'([\d,.]+[만천억]?)\s*likes',            # 영어: "774 likes"
        r'likes\s*[\n\r]?\s*([\d,.]+[만천억]?)', # "likes\n774"
    ]
    for pat in like_patterns:
        m = re.search(pat, tc, re.IGNORECASE)
        if m:
            likes = m.group(1).strip()
            break

    # 게시일: time[datetime] 속성 (가장 신뢰도 높음)
    try:
        for loc in _page.locator('time[datetime]').all()[:5]:
            dt = loc.get_attribute('datetime', timeout=2000)
            if dt and len(dt) >= 10:
                post_date = dt[:10]
                break
    except Exception:
        pass

    # 게시일 fallback: 한국어 날짜 텍스트
    if post_date == "N/A":
        m = re.search(r'(\d{4}년 \d{1,2}월 \d{1,2}일)', tc)
        if m:
            post_date = m.group(1)

    return likes, post_date


def browse_influencer_reels(handle, mz_urls):
    """인플루언서 릴스 탭에서 릴스를 순회하며 데이터 수집"""
    reels_url = f"https://www.instagram.com/{handle}/reels/"
    goto(reels_url)
    time.sleep(random.uniform(2, 3))
    recover_page(reels_url)
    dismiss_popups()

    reels = []
    matched_url = None
    remaining_after_match = None
    seen_hrefs = set()
    no_new_count = 0
    MAX_NO_NEW = 3

    while no_new_count < MAX_NO_NEW:
        grid_reels = get_grid_reels(seen_hrefs)

        if not grid_reels:
            js("window.scrollBy(0, 800)")
            time.sleep(random.uniform(1, 1.5))
            no_new_count += 1
            continue

        no_new_count = 0

        for gr in grid_reels:
            seen_hrefs.add(gr["normalized"])
            dismiss_popups()

            # 그리드 썸네일 클릭 → 모달로 열기
            try:
                thumb = _page.locator(f'a[href*="{gr["reel_id"]}"]').first
                thumb.click(timeout=5000)
            except Exception:
                goto(gr["href"])
            time.sleep(random.uniform(1.5, 2))

            url = js("window.location.href")
            reel_id_cur = gr["reel_id"]

            # 모달/풀스크린에서 데이터 추출
            likes, post_date = extract_reel_data_from_modal()

            # 게시일 N/A이면 /p/ID/ URL에서 time[datetime] 추출 시도
            if post_date == "N/A":
                try:
                    goto(f"https://www.instagram.com/p/{reel_id_cur}/")
                    time.sleep(random.uniform(1.5, 2))
                    times_found = []
                    for loc in _page.locator('time[datetime]').all()[:20]:
                        try:
                            dt = loc.get_attribute('datetime', timeout=1000)
                            if dt and len(dt) >= 10:
                                times_found.append(dt[:10])
                        except Exception:
                            pass
                    if times_found:
                        post_date = min(times_found)
                    # /p/ 방문 후 좋아요도 N/A면 다시 추출 시도
                    if likes == "N/A":
                        tc2 = js("document.body.textContent")
                        for pat in [r'좋아요\s*([\d,.]+[만천억]?)개', r'좋아요([\d,.]+[만천억]?)']:
                            m = re.search(pat, tc2)
                            if m:
                                likes = m.group(1).strip()
                                break
                    # 원래 릴스 탭으로 복귀
                    goto(f"https://www.instagram.com/{handle}/reels/")
                    time.sleep(random.uniform(1, 1.5))
                except Exception:
                    pass

            # MZ 매치 확인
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
                "views": gr["views"],
                "likes": likes,
                "date": post_date,
                "mz_match": is_mz_match
            })

            # 모달 닫기 (ESC 또는 닫기 버튼)
            try:
                close_btn = _page.locator('[aria-label="닫기"], button:has-text("닫기")').first
                if close_btn.is_visible(timeout=1000):
                    close_btn.click()
                else:
                    _page.keyboard.press("Escape")
            except Exception:
                _page.keyboard.press("Escape")
            time.sleep(random.uniform(0.5, 1.0))

            # 매치 후 카운트다운
            if remaining_after_match is not None and not is_mz_match:
                remaining_after_match -= 1
                if remaining_after_match <= 0:
                    print(f"    ✋ MZ 매치 후 {EXTRA_AFTER_MATCH}개 완료, 종료", flush=True)
                    return reels, matched_url

        # 더 로드
        js("window.scrollBy(0, 800)")
        time.sleep(random.uniform(1.5, 2.5))

    return reels, matched_url


# --- N/A retry ---
def retry_na_entries(token):
    """리서치 시트에서 N/A 값이 있는 행을 재수집"""
    rows = sheets_read(token, f"{RESEARCH_SHEET}!A:H")
    if len(rows) <= 1:
        return

    na_profiles = {}
    na_reels = []

    for i, row in enumerate(rows):
        if i == 0:
            continue
        row_num = i + 1

        if len(row) >= 2 and row[1] == "N/A":
            handle = row[0].lstrip("@")
            if handle not in na_profiles:
                na_profiles[handle] = []
            na_profiles[handle].append(row_num)

        has_url = len(row) >= 4 and row[3].startswith("http")
        if not has_url:
            continue
        missing = []
        if len(row) >= 5 and row[4] == "N/A":
            missing.append("E")
        if len(row) >= 6 and row[5] == "N/A":
            missing.append("F")
        if len(row) >= 7 and row[6] == "N/A":
            missing.append("G")
        if missing:
            # A열에서 핸들 저장 (row[0] = "@handle" or "handle")
            row_handle = row[0].lstrip("@") if row else ""
            na_reels.append((row_num, row_handle, row[3], missing))

    if not na_profiles and not na_reels:
        return

    print(f"\n🔄 N/A 재수집: 프로필 {len(na_profiles)}개, 릴스 {len(na_reels)}개", flush=True)

    for handle, row_nums in na_profiles.items():
        print(f"  👥 @{handle} 프로필 재수집...", flush=True)
        followers, _ = collect_profile_info(handle)
        if followers != "N/A":
            token = get_access_token()
            for rn in row_nums:
                sheets_update_cell(token, f"{RESEARCH_SHEET}!B{rn}", followers)
            print(f"    ✅ 팔로워: {followers}", flush=True)
        else:
            print(f"    ⚠️ 재수집 실패, 여전히 N/A", flush=True)
        time.sleep(random.uniform(1, 2))

    for row_num, row_handle, url, missing in na_reels:
        # 개별 릴스 URL이 아니면 스킵 (프로필 릴스 탭 URL 등)
        if url.rstrip("/").endswith("/reels"):
            print(f"  ⏭️ Row {row_num} 스킵 (릴스 탭 URL): {url[:60]}", flush=True)
            continue
        if "/reel/" not in url:
            print(f"  ⏭️ Row {row_num} 스킵 (개별 릴스 URL 아님): {url[:60]}", flush=True)
            continue

        print(f"  📹 Row {row_num} @{row_handle} 재수집 ({','.join(missing)}): {url[:60]}", flush=True)

        # 조회수(E)만 missing인 경우: 모달로 수집 불가 → 조사일시만 업데이트 후 스킵
        if set(missing) == {"E"}:
            print(f"    ⏭️ Row {row_num}: 조회수만 N/A (모달 수집 불가), 조사일시 업데이트", flush=True)
            token = get_access_token()
            sheets_update_cell(token, f"{RESEARCH_SHEET}!H{row_num}", time.strftime("%Y-%m-%d %H:%M"))
            continue

        # 릴스 ID 추출
        reel_id = url.rstrip("/").split("/reel/")[-1].split("/")[0]

        # 핸들 결정: URL에서 먼저 추출, 없으면 Sheet A열 사용
        handle_match = re.search(r'instagram\.com/([^/]+)/reel/', url)
        handle = handle_match.group(1) if handle_match else row_handle

        # Step 1: 직접 URL → 릴스 존재 확인 + 풀스크린에서 좋아요 추출
        goto(url)
        time.sleep(random.uniform(2, 3))
        try:
            final_url = js("window.location.href")
        except Exception:
            final_url = ""

        # 릴스가 삭제됐으면 profile page로 리다이렉트됨
        if reel_id not in final_url:
            print(f"    ⏭️ Row {row_num}: 릴스 삭제", flush=True)
            token = get_access_token()
            sheets_update_cell(token, f"{RESEARCH_SHEET}!H{row_num}", time.strftime("%Y-%m-%d %H:%M"))
            time.sleep(random.uniform(0.5, 1))
            continue

        # 풀스크린에서 좋아요 추출 (좋아요N 패턴 포함)
        likes, post_date = extract_reel_data_from_modal()

        # Step 2: F(게시일) N/A이면 /p/ID/ URL에서 time[datetime] 추출 시도
        if "F" in missing and post_date == "N/A":
            try:
                goto(f"https://www.instagram.com/p/{reel_id}/")
                time.sleep(random.uniform(2, 3))
                # 가장 이른 time[datetime]이 게시일
                times_found = []
                for loc in _page.locator('time[datetime]').all()[:20]:
                    try:
                        dt = loc.get_attribute('datetime', timeout=1000)
                        if dt and len(dt) >= 10:
                            times_found.append(dt[:10])
                    except Exception:
                        pass
                if times_found:
                    post_date = min(times_found)  # 가장 이른 날짜 = 게시일
            except Exception:
                pass

        print(f"    → 좋아요: {likes}, 게시일: {post_date}", flush=True)

        # Step 3: 여전히 N/A이면 그리드 클릭→모달 방식 (최대 15 스크롤)
        need_modal = ("G" in missing and likes == "N/A") or ("F" in missing and post_date == "N/A")
        if need_modal and handle:
            goto(f"https://www.instagram.com/{handle}/reels/")
            time.sleep(random.uniform(2, 3))
            dismiss_popups()
            clicked = False
            for scroll_try in range(15):
                try:
                    if _page.locator(f'a[href*="{reel_id}"]').count() > 0:
                        _page.locator(f'a[href*="{reel_id}"]').first.scroll_into_view_if_needed(timeout=2000)
                        _page.locator(f'a[href*="{reel_id}"]').first.click(timeout=5000)
                        time.sleep(random.uniform(1.5, 2))
                        clicked = True
                        break
                except Exception:
                    pass
                js("window.scrollBy(0, 800)")
                time.sleep(random.uniform(0.8, 1.2))

            if clicked:
                likes2, post_date2 = extract_reel_data_from_modal()
                if likes2 != "N/A": likes = likes2
                if post_date2 != "N/A": post_date = post_date2
                print(f"    → [모달] 좋아요: {likes}, 게시일: {post_date}", flush=True)
                try:
                    _page.keyboard.press("Escape")
                except Exception:
                    pass

        # ⚠️ 모달이 열린 상태에서 dismiss_popups/recover_page 호출 금지
        token = get_access_token()
        now = time.strftime("%Y-%m-%d %H:%M")

        updated = False
        if "F" in missing and post_date != "N/A":
            sheets_update_cell(token, f"{RESEARCH_SHEET}!F{row_num}", post_date)
            updated = True
        if "G" in missing and likes != "N/A":
            sheets_update_cell(token, f"{RESEARCH_SHEET}!G{row_num}", likes)
            updated = True
            print(f"    ✅ Row {row_num} G={likes} 기록 완료", flush=True)

        if not updated:
            print(f"    ❌ Row {row_num}: 수집 실패 (좋아요={likes}, 게시일={post_date})", flush=True)

        sheets_update_cell(token, f"{RESEARCH_SHEET}!H{row_num}", now)
        time.sleep(random.uniform(1, 2))

    print(f"  ✅ N/A 재수집 완료", flush=True)


# --- Main ---
def research_agent():
    launch_browser()
    login_instagram()
    token = get_access_token()

    # N/A 재수집 먼저 실행
    retry_na_entries(token)

    mz_url_to_row, mz_handles = get_mz_data(token)
    already_done = get_researched_handles(token)
    todo = [h for h in mz_handles if h not in already_done]

    if not todo:
        print("✅ MZ 시트의 모든 핸들 리서치 완료!", flush=True)
        return

    print(f"🔍 리서치 에이전트 시작: {len(todo)}명", flush=True)
    print(f"   타겟: {', '.join('@' + h for h in todo)}", flush=True)
    print(f"   MZ 릴스 URL: {len(mz_url_to_row)}개", flush=True)

    existing = sheets_read(token, f"{RESEARCH_SHEET}!A1:H1")
    if not existing:
        sheets_append(token, RESEARCH_SHEET,
                      [["핸들", "팔로워", "프로필정보", "릴스URL", "조회수", "게시일", "좋아요", "조사일시"]])

    total_reels = 0

    for idx, handle in enumerate(todo):
        print(f"\n[{idx+1}/{len(todo)}] @{handle} 리서치 시작", flush=True)

        followers, profile_info = collect_profile_info(handle)
        print(f"  👥 팔로워: {followers}", flush=True)
        if profile_info:
            short = profile_info.replace("\n", " | ")[:80]
            print(f"  📝 {short}", flush=True)

        reels, matched_url = browse_influencer_reels(handle, list(mz_url_to_row.keys()))
        print(f"  📹 릴스 {len(reels)}개 분석 완료", flush=True)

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
                now
            ])
            total_reels += 1

        if not rows:
            rows = [[f"@{handle}", followers, profile_info, "", "", "", "", now]]

        token = get_access_token()
        sheets_append(token, RESEARCH_SHEET, rows)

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
            pause = random.uniform(1, 2)
            print(f"  ☕ {pause:.0f}초 쉬는 중...", flush=True)
            time.sleep(pause)

    print(f"\n🎉 리서치 전체 완료! {len(todo)}명, 릴스 {total_reels}개", flush=True)


if __name__ == "__main__":
    try:
        research_agent()
    finally:
        close_browser()
