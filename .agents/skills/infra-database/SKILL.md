---
name: infra-database
description: 홈랩 MiniPC의 PostgreSQL 16 및 R2 암호화 백업·복원 검증 범위를 정한다.
---

[접수 절차](../infra-access/SKILL.md)의 operation을 database-pg16-r2-review로 바꿔 로컬 검사한다. 실제 검증 전 운영자가 호스트·DB 역할·R2 버킷과 prefix·비용 및 접근 범위를 별도 승인한다. 비밀은 운영자의 보안 채널로 공급한다.

서버 메이저 버전 16, TLS 호스트명 및 CA 검증, 앱 역할의 최소 접근 범위를 확인한다. 승인된 백업의 암호화와 R2 전송을 확인하고 별도 격리 DB에 내려받아 복호화·복원한 뒤 스키마와 앱 조회 결과를 비교한다. 실패 시 전환을 중단하고 원본 DB와 기존 백업을 보존한다. 운영 DB 덮어쓰기, 삭제, 이관은 별도 결정이다. 로컬 접수·실제 설치·R2 복원 결과를 요청 ID별로 구분해 비밀 없이 회신한다.

실행 자격을 갖춘 운영자는 [초기 설정·회수와 실행 절차](../../../tools/infra/access/OPERATIONS.md)를 따른다. 승인된 database 상태 조회는 프로젝트 루트에서 `python3 -I tools/infra/access/run.py database "$request_id"`로 실행한다. 로컬 모의 접수 결과로 실행 권한을 부여하지 않는다.
