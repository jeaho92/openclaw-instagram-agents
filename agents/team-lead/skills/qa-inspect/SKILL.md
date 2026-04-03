---
name: qa-inspect
description: 팀원 에이전트들의 데이터 품질 검수 및 관리감독. "검수해", "QA 해", "데이터 확인해", "팀원들 잘하고 있어?" 같은 요청에 사용.
---

# QA Inspect 스킬

1팀의 데이터 품질을 검수하고, 문제가 있으면 팀원(엠지/서치)에게 재작업을 지시한다.

## 사용법

```bash
python3 ~/.openclaw/workspace-team-lead/scripts/qa-inspect.py
```

## 검수 항목

### MZ 시트 (엠지 담당)
- N/A 비율: 20% 초과 시 경고
- 빈 핸들: 핸들 없는 행 감지
- 중복 URL: 같은 릴스 중복 기록 감지
- 리서치 확인 여부: 서치가 처리했는지 확인

### 리서치 시트 (서치 담당)
- N/A 비율: 30% 초과 시 경고
- 데이터 완전성: 조회수, 날짜, 좋아요 누락 감지
- 핸들 커버리지: MZ 핸들 중 리서치 안 된 것 확인

### 교차 검증
- MZ→리서치 커버리지: 누락 핸들 목록
- MZ 매치 검증: 리서치에서 매치 제대로 찾았는지
- 데이터 이상치: 랜덤 샘플로 비정상 수치 감지

## 결과

- `~/.openclaw/workspace-team-lead/qa-result.json`에 JSON 저장
- 이슈 있으면 팀원에게 지시 메시지 전송
- 심각하면 재호에게 텔레그램 보고

## 후속 조치

이슈 발견 시 도람뿌가 할 일:
1. 엠지 N/A 많으면 → `openclaw agent --agent main --message "N/A 데이터 많아. 스크립트 점검해."`
2. 서치 누락 핸들 → `openclaw agent --agent research --message "다음 핸들 리서치 안 됐어: @xxx, @yyy"`
3. 심각한 문제 → 재호에게 텔레그램 보고
