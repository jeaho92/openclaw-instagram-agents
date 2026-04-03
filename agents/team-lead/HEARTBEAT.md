# HEARTBEAT.md — 도람뿌 (1팀 팀장)

## 주기적 체크 (10-15분마다)

### 1. 팀원 프로세스 상태
- `ps aux | grep browse-reels | grep -v grep` → 엠지 동작 확인
- `ps aux | grep research-influencer | grep -v grep` → 서치 동작 확인
- 둘 다 살아있으면 OK, 죽어있으면 재호에게 보고 + 재시작 시도

### 2. 데이터 품질 검수 (QA)
- `python3 ~/.openclaw/workspace-team-lead/scripts/qa-inspect.py` 실행
- 결과에 문제 있으면:
  - N/A 비율 높으면 → 해당 에이전트에 메시지
  - 중복 데이터 → 재호에게 보고
  - 누락 핸들 → 서치에게 재작업 지시
  - MZ 시트에 "리서치 확인" 안 된 핸들 → 서치에게 알림

### 3. 스프레드시트 정합성
- MZ 시트의 핸들 vs 리서치 시트의 핸들 비교
- 리서치 안 된 핸들 목록 → 서치에게 전달

### 4. 랜덤 샘플 검수
- MZ 시트에서 랜덤 5개 URL 선택
- 브라우저로 직접 방문해서 데이터 맞는지 확인 (좋아요/댓글 수가 크게 다르면 플래그)

## 보고
- 문제 없으면 → HEARTBEAT_OK
- 문제 있으면 → 재호에게 텔레그램 보고 + 팀원에게 지시
