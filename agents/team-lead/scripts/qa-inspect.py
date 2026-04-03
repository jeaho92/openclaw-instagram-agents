#!/usr/bin/env python3
"""QA Inspector — 도람뿌 (팀장) 데이터 품질 검수 스크립트.

검수 항목:
1. MZ 시트 데이터 완전성 (N/A, 빈값, 중복)
2. 리서치 시트 데이터 완전성
3. MZ→리서치 커버리지 (리서치 안 된 핸들)
4. 리서치 매치 확인 (MZ 시트 "리서치 확인" 여부)
5. 데이터 이상치 감지 (비정상적 수치)
"""
import json, time, random, sys
import urllib.request, urllib.parse, base64
from pathlib import Path
from collections import Counter

SPREADSHEET_ID = "1m_6buHW6SEXwHjg4Wlil5Q4fbg2pnpPwO2crMjezPYI"
MZ_SHEET = "오픈클로"
RESEARCH_SHEET = "오픈클로 리서치 에이전트"
SA_KEY_PATH = Path.home() / ".openclaw" / "credentials" / "google-sheets-sa.json"

# --- Sheets auth ---
_token_cache = {"token": None, "exp": 0}

def get_token():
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

def sheets_read(range_name):
    token = get_token()
    encoded = urllib.parse.quote(range_name)
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{SPREADSHEET_ID}/values/{encoded}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    return json.loads(urllib.request.urlopen(req).read()).get("values", [])


def qa_inspect():
    print("🐉 도람뿌 QA 검수 시작\n", flush=True)
    issues = []
    stats = {}

    # === 1. MZ 시트 검수 ===
    print("📋 [1/5] MZ 시트 (엠지) 검수...", flush=True)
    mz_rows = sheets_read(f"{MZ_SHEET}!A:F")

    if len(mz_rows) <= 1:
        issues.append("🚨 MZ 시트가 비어있음 — 엠지가 데이터를 못 수집했을 가능성")
    else:
        mz_data = mz_rows[1:]  # skip header if exists
        total_mz = len(mz_data)
        stats["mz_total"] = total_mz

        # N/A 및 빈값 체크
        na_count = 0
        empty_handle = 0
        mz_urls = []
        mz_handles = set()
        mz_handles_list = []

        for i, row in enumerate(mz_data):
            url = row[0] if len(row) > 0 else ""
            likes = row[1] if len(row) > 1 else ""
            comments = row[2] if len(row) > 2 else ""
            shares = row[3] if len(row) > 3 else ""
            handle = row[4] if len(row) > 4 else ""
            research_flag = row[5] if len(row) > 5 else ""

            if "N/A" in [likes, comments, shares]:
                na_count += 1
            if not handle or handle.strip() == "":
                empty_handle += 1
            if url:
                mz_urls.append(url)
            if handle:
                h = handle.lstrip("@")
                mz_handles.add(h)
                mz_handles_list.append(h)

        # 중복 URL
        url_counts = Counter(mz_urls)
        duplicates = {u: c for u, c in url_counts.items() if c > 1}

        na_pct = (na_count / total_mz * 100) if total_mz > 0 else 0
        stats["mz_na_count"] = na_count
        stats["mz_na_pct"] = round(na_pct, 1)
        stats["mz_empty_handle"] = empty_handle
        stats["mz_duplicates"] = len(duplicates)
        stats["mz_unique_handles"] = len(mz_handles)

        print(f"  총 {total_mz}행, N/A {na_count}개 ({na_pct:.1f}%), 빈 핸들 {empty_handle}개, 중복 URL {len(duplicates)}개", flush=True)
        print(f"  고유 핸들: {len(mz_handles)}개", flush=True)

        if na_pct > 20:
            issues.append(f"⚠️ MZ 시트 N/A 비율 {na_pct:.1f}% — 엠지 데이터 수집 품질 저하")
        if empty_handle > 0:
            issues.append(f"⚠️ MZ 시트 빈 핸들 {empty_handle}개 — 엠지가 핸들을 못 가져온 릴스 있음")
        if len(duplicates) > 3:
            issues.append(f"⚠️ MZ 시트 중복 URL {len(duplicates)}개 — 엠지가 같은 릴스를 여러 번 기록")
            for u, c in list(duplicates.items())[:3]:
                print(f"    중복: {u} ({c}번)", flush=True)

        # 리서치 확인 비율
        researched = sum(1 for row in mz_data if len(row) > 5 and row[5].strip())
        stats["mz_researched"] = researched
        research_pct = (researched / total_mz * 100) if total_mz > 0 else 0
        print(f"  리서치 확인: {researched}/{total_mz} ({research_pct:.1f}%)", flush=True)

    # === 2. 리서치 시트 검수 ===
    print(f"\n📋 [2/5] 리서치 시트 (서치) 검수...", flush=True)
    research_rows = sheets_read(f"{RESEARCH_SHEET}!A:I")

    if len(research_rows) <= 1:
        issues.append("🚨 리서치 시트가 비어있음 — 서치가 작업을 못 했을 가능성")
    else:
        res_data = research_rows[1:]
        total_res = len(res_data)
        stats["research_total"] = total_res

        res_na = 0
        res_handles = set()
        empty_followers = 0
        empty_views = 0

        for row in res_data:
            handle = row[0] if len(row) > 0 else ""
            followers = row[1] if len(row) > 1 else ""
            views = row[4] if len(row) > 4 else ""
            date = row[5] if len(row) > 5 else ""
            likes = row[6] if len(row) > 6 else ""

            if handle:
                res_handles.add(handle.lstrip("@"))
            if "N/A" in [views, date, likes]:
                res_na += 1
            if handle and not followers:
                pass  # followers only on first row per handle
            if views == "N/A" or not views:
                empty_views += 1

        res_na_pct = (res_na / total_res * 100) if total_res > 0 else 0
        stats["research_na_count"] = res_na
        stats["research_na_pct"] = round(res_na_pct, 1)
        stats["research_handles"] = len(res_handles)

        print(f"  총 {total_res}행, N/A {res_na}개 ({res_na_pct:.1f}%)", flush=True)
        print(f"  리서치 완료 핸들: {len(res_handles)}개", flush=True)

        if res_na_pct > 30:
            issues.append(f"⚠️ 리서치 시트 N/A 비율 {res_na_pct:.1f}% — 서치 데이터 수집 품질 저하")

    # === 3. 커버리지 확인 ===
    print(f"\n📋 [3/5] MZ→리서치 커버리지...", flush=True)
    if 'mz_handles' in dir() and 'res_handles' in dir():
        not_researched = mz_handles - res_handles
        stats["not_researched"] = len(not_researched)

        if not_researched:
            print(f"  리서치 안 된 핸들: {len(not_researched)}개", flush=True)
            for h in sorted(not_researched)[:10]:
                print(f"    - @{h}", flush=True)
            if len(not_researched) > 5:
                issues.append(f"⚠️ 리서치 미완료 핸들 {len(not_researched)}개 — 서치에게 재작업 필요")
        else:
            print(f"  모든 MZ 핸들이 리서치 완료! ✅", flush=True)

    # === 4. MZ 매치 검증 ===
    print(f"\n📋 [4/5] MZ 매치 검증...", flush=True)
    if 'res_data' in dir():
        match_count = sum(1 for row in res_data if len(row) > 7 and row[7] == "O")
        stats["research_matches"] = match_count
        print(f"  MZ 매치 릴스: {match_count}개", flush=True)

        if 'res_handles' in dir() and match_count == 0 and len(res_handles) > 3:
            issues.append("⚠️ 리서치 시트에 MZ 매치가 하나도 없음 — 매치 로직 오류 가능성")

    # === 5. 랜덤 샘플 데이터 이상치 ===
    print(f"\n📋 [5/5] 데이터 이상치 체크...", flush=True)
    if 'mz_data' in dir() and len(mz_data) > 5:
        samples = random.sample(mz_data, min(5, len(mz_data)))
        anomalies = 0
        for row in samples:
            likes = row[1] if len(row) > 1 else ""
            comments = row[2] if len(row) > 2 else ""
            # 이상치: 좋아요=0인데 댓글 많거나, 공유가 좋아요보다 많거나
            try:
                def parse_num(s):
                    s = s.replace(",", "").replace(".", "")
                    if "만" in s: return float(s.replace("만", "")) * 10000
                    if "천" in s: return float(s.replace("천", "")) * 1000
                    return float(s)
                l_num = parse_num(likes) if likes and likes != "N/A" else 0
                s_num = parse_num(shares) if shares and shares != "N/A" else 0
                # 공유수가 좋아요의 5배 이상이면 이상
                if s_num > l_num * 5 and l_num > 100:
                    anomalies += 1
                    print(f"  🔍 이상치: likes={likes}, shares={shares} — {row[0] if row else ''}", flush=True)
            except:
                pass

        if anomalies > 0:
            issues.append(f"⚠️ 데이터 이상치 {anomalies}개 발견 — 랜덤 샘플 검수에서")

    # === 결과 출력 ===
    print(f"\n{'='*60}", flush=True)
    print(f"🐉 도람뿌 QA 검수 결과", flush=True)
    print(f"{'='*60}", flush=True)

    print(f"\n📊 통계:", flush=True)
    for k, v in stats.items():
        print(f"  {k}: {v}", flush=True)

    if issues:
        print(f"\n🚨 발견된 이슈 ({len(issues)}개):", flush=True)
        for issue in issues:
            print(f"  {issue}", flush=True)
    else:
        print(f"\n✅ 이슈 없음 — 모든 데이터 정상!", flush=True)

    # JSON 결과 (에이전트가 파싱 가능)
    result = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "stats": stats,
        "issues": issues,
        "status": "ISSUES_FOUND" if issues else "ALL_CLEAR"
    }

    result_path = Path.home() / ".openclaw/workspace-team-lead/qa-result.json"
    with open(result_path, "w") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"\n📄 상세 결과: {result_path}", flush=True)
    return result


if __name__ == "__main__":
    qa_inspect()
