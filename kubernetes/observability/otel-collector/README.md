# 업무 로그 수집 신청

두 로컬 노드에서 Agent는 승인된 이벤트 전용 stdout을 읽는다. 기존 probe 외에 업무를 등록하려면 다음 조건을 모두 충족한다.

1. `monitoring` namespace에서 Pod 이름이 `obs-optin-`으로 시작하도록 업무 워크로드를 배치한다. Deployment는 생성되는 Pod 이름에 이 접두사가 붙도록 이름을 정한다.
2. 이벤트를 출력하는 컨테이너 이름을 `safe-events`로 지정한다. Agent의 업무 허용 경로는 `/var/log/pods/monitoring_obs-optin-*_*/safe-events/*.log`이다. 이 이름 규약을 사용하는 업무들은 Loki에서 공통 서비스 이름 `obs-optin`으로 조회한다.
3. 처리 중인 trace의 ID로 아래 형식 한 줄을 stdout에 쓴다. 런타임이 CRI 헤더를 붙이므로 애플리케이션은 본문만 출력한다.

```text
request_completed trace_id=0123456789abcdef0123456789abcdef
```

허용 이벤트는 `request_completed`와 `request_failed`다. 이벤트와 `trace_id=` 사이에는 공백 하나를 쓰고, ID는 모두 0인 값을 제외한 소문자 16진수 32자리로 쓴다. stderr, 분할 행, 추가 필드, 자유 형식 메시지는 필터에서 제외한다. 이벤트 본문에 요청 내용, 헤더, 사용자 식별자, 토큰을 기록하지 않는다. Agent는 새로 발견한 파일의 끝부터 읽으므로 수집 확인용 이벤트는 Agent가 파일을 연 뒤 발생시킨다.

Loki에서 `{service_name="obs-optin"}`으로 조회한다. 로그 본문에는 이벤트 이름이 남고 `trace_id`는 구조화된 메타데이터에서 같은 Tempo trace를 찾는 데 사용한다.
