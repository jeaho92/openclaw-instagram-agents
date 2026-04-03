# HEARTBEAT.md — 엠지 (MZ 에이전트)

## 주기적 체크

1. **browse-reels.py 실행 상태**
   - `ps aux | grep browse-reels | grep -v grep`
   - 돌고 있으면 → HEARTBEAT_OK
   - 에러로 죽었으면 → 재시작 시도 또는 재호에게 보고

2. **브라우저 상태**
   - `openclaw browser profiles` → openclaw 프로필 running 확인

## 서치(리서치 에이전트)와 소통

- browse-reels.py가 10개마다 자동으로 서치에게 새 핸들 알림 (스크립트 내장)
- 별도 수동 알림 불필요

## 주의

- 스크립트 실행 중 브라우저 조작 금지
- 별일 없으면 → HEARTBEAT_OK
