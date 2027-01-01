---
name: infra-access
description: homelab-infra의 MiniPC 호스트 운영 요청을 접수하고 대상·인증·승인 범위를 확인한다.
---

프로젝트 루트에서 요청의 프로젝트와 K3s 외부 MiniPC 대상을 대조한다. Paseo 경로와 ID는 전달 경로다. 실제 신원, SSH 대상 호스트 키, 해당 계정의 인증 상태와 작업별 최소 권한은 홈랩 운영자가 보안 채널에서 독립적으로 확인한다. 인증 실패·승인 누락 시 중단한다. 타 세션의 인증 상태를 차용하지 않는다.

로컬 모의 검사는 루트에서 아래 예제로 실행한다. 새 요청은 새 UUIDv4를 사용하고 동일 요청의 재시도에는 기존 ID를 유지한다.

```sh
python3 tools/infra/preflight.py <<'JSON'
{"project":"homelab-infra","target":"minipc-host","id":"16c44b3c-3efc-4905-9ef7-307c245a43a1","operation":"access-check","authentication":"simulated","approval":"local-dry-run"}
JSON
```

성공은 입력 형식과 로컬 접수만 확인한다. 실패는 비영 종료다. 같은 OS 계정과 홈의 모든 worktree는 0700 디렉터리 ~/.homelab-infra-preflight 안에 빈 0600 ID 파일을 공유한다. 기록을 지우면 재전송 보호가 사라진다. 같은 계정의 세션 간 인증 경계로 사용하지 않는다. 명령·비밀 인자·환경 원문을 전달하지 않는다. 실제 작업은 담당 운영자가 별도 승인 범위를 확정한 뒤 진행한다.

실행 자격을 갖춘 운영자는 [초기 설정·회수와 실행 절차](../../../tools/infra/access/OPERATIONS.md)를 따른다. 승인된 package 상태 조회는 프로젝트 루트에서 `bash tools/infra/access/console.sh package "$request_id"`로 실행한다. 로컬 모의 접수 결과로 실행 권한을 부여하지 않는다.

nika의 운영 설치·두 상태 조회·차단 및 복구는 [운영자 절차](../../../tools/infra/access/nika/OPERATIONS.md)를 따른다.
