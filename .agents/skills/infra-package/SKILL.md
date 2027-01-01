---
name: infra-package
description: 홈랩 MiniPC의 PostgreSQL 16 패키지 설치 요청을 검토한다.
---

[접수 절차](../infra-access/SKILL.md)의 operation을 package-pg16-review로 바꿔 로컬 검사한다. 검토 대상은 호스트의 postgresql-16 패키지다. 운영자는 배포판, 서명된 패키지 출처, 정확한 버전, 의존성 변경, 서비스 자동 시작 및 기존 클러스터·포트 충돌을 설치 계획과 대조한다. 패키지 이름이나 설치 명령을 요청 인자로 받지 않는다.

설치 전 현재 패키지 버전·서비스 상태·데이터 복구 지점을 확인하고 해당 변경만 별도 승인받는다. 결과가 계획과 다르면 중단한다. 복구는 기존 상태와 데이터 보존을 기준으로 운영자가 검토하며 자동 제거·purge를 수행하지 않는다.

실행 자격을 갖춘 운영자는 [초기 설정·회수와 실행 절차](../../../tools/infra/access/OPERATIONS.md)를 따른다. 승인된 package 상태 조회는 프로젝트 루트에서 `python3 -I tools/infra/access/run.py package "$request_id"`로 실행한다. 로컬 모의 접수 결과로 실행 권한을 부여하지 않는다.
