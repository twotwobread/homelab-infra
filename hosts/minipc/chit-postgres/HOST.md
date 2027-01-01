# Chit 호스트 PostgreSQL 설치와 복구

Ubuntu 24.04와 PostgreSQL 16 패키지 기준의 **신규 전용 클러스터** 절차다. 실제 호스트 버전과 디스크 여유를 확인하고 운영 변경 승인을 받은 뒤 진행한다. 아래 명령은 MiniPC에서 단계별로 실행한다. 공유 디스크의 장애나 전원 중단은 K3s와 DB 모두에 영향을 준다.

## 승인된 설치 범위

운영자가 MiniPC nika에서 다른 관리자·자동 패키지 작업이 없는 점검 시간을 확보한다. 기존 비표준 경로의 데이터, 중지된 컨테이너·별도 볼륨도 운영 인벤토리에서 확인한다. 스크립트는 호스트 이름, OS, 표준 경로, 프로세스, 5432 소켓 및 APT 계획을 검사한다. 운영자가 검증된 커밋의 [install.sh](install.sh)를 검토하고 다른 사용자가 수정할 수 없는 경로에 둔 후 해당 디렉터리에서 직접 실행한다.

```sh
sudo /usr/bin/env -i ./install.sh
```

빈 환경과 인자 없는 실행만 수용한다. Ubuntu 24.04에서 실측한 신규 8개 패키지와 PG 16.16-0ubuntu0.24.04.1을 기준으로 한다. 설치 영수증은 `/var/lib/chit-pg16-install`에 남는다. 성공 시 빈 16/chit만 manual로 시작하고 127.0.0.1:5432를 확인한다. 실패 시 패키지와 데이터를 보존하고 재시도를 중단한다. 강제 종료·전원 장애 시 관리자가 영수증의 original.conf와 /etc/postgresql-common/createcluster.conf를 대조해 원래 설정을 복구한다.

아래 초기화·정책·백업·마이그레이션은 별도 승인 이후의 절차다.

## 초기화와 권한 확인

MiniPC에서 검토한 [bootstrap.sql](bootstrap.sql)이 있는 디렉터리로 이동한다. 데이터베이스 생성은 단일 트랜잭션으로 감쌀 수 없으므로 실패 시 객체 목록부터 대조한다. 기존 역할이 있으면 자동 재실행을 거부한다.

```sh
sudo -u postgres psql -X -h /var/run/postgresql -p 5432 -d postgres -f - < bootstrap.sql
sudo -u postgres psql -X -h /var/run/postgresql -p 5432 -d chit
```

위 대화형 psql에서 다음을 실행한다. 서로 다른 임의의 암호를 안전한 저장소에서 관리하고 터미널 명령줄, Git, 로그에 기록하지 않는다.

```text
\password chit_migrator
\password chit_api
\dx pgcrypto
\q
```

Chit의 검증된 릴리스에 포함된 Goose 마이그레이션을 전용 계정 `chit_migrator`로 DB `chit`에 실행한다. 호스트의 루프백 또는 승인된 SSH 포워딩만 사용한다. API를 연결하기 전에 마이그레이션 계정으로 아래 SQL을 실행한다. 이 단계는 Goose 버전 테이블이 새로 생성될 때마다 필요하다.

```sql
REVOKE ALL ON TABLE public.goose_db_version FROM chit_api;
SELECT has_schema_privilege('chit_api', 'public', 'CREATE'),
       has_table_privilege('chit_api', 'public.goose_db_version', 'UPDATE');
```

두 결과가 모두 false여야 한다. API에는 `chit_api` 자격 증명만 제공한다. 새 운영 테이블에는 기본 DML 권한이 부여되므로 관리용 테이블은 별도로 권한을 회수한다. 연결 테스트에서 API 계정의 앱 조회 성공과 DDL 거부를 확인한다.

## 운영 연결 전 조건

- 운영자가 별도 신뢰 채널에서 CA 지문을 대조한 뒤 공개 CA PEM을 앱에 읽기 전용 파일로 마운트하고 `sslrootcert`로 경로를 지정한다. 서버 개인키는 DB 호스트에서 postgres 소유 0600으로 관리하고 CA 서명키는 발급 측에 보관한다. API에는 CA와 API 계정 자격만 공급한다.
- 인수 기록에서 Chit bc83a8e의 SQL Up 48개와 논리 복원이 확인됐다. 실제 Goose 실행, Vault·R2 인증, 암호화 백업과 격리 물리 복원은 미검증이다.

- `/etc/pgbackrest/pgbackrest.conf`의 stanza `chit`에서 실제 외부 백업과 격리된 복구를 확인한다. 데이터와 별도로 서버 설정과 복호화 키의 복구 절차도 준비한다.
- 호스트에서 관찰한 **실제** K3s 출발지와 DB 전용 사설 주소를 확인한다. Pod가 노드 주소로 변환되는 경우 CIDR만으로 워크로드를 구분할 수 없다. Pod 송신 정책과 호스트 방화벽을 함께 제한한다.
- 승인된 사설 주소에만 추가로 바인딩한다. TLS 인증서와 CA를 준비하고 pg_hba.conf에는 해당 출발지만 `hostssl`, DB `chit`, 역할 `chit_api`, `scram-sha-256`으로 허용한다. 클라이언트는 인증서 SAN과 일치하는 DNS 이름 및 `sslmode=verify-full`을 사용한다. 평문, 잘못된 CA, 다른 출발지와 원격 마이그레이션 계정의 접근 거부를 확인한다. 인터넷과 Ingress에 DB를 공개하지 않는다.
- 운영 승인 후 `/etc/postgresql/16/chit/start.conf`를 `auto`로 변경하고 `sudo systemctl daemon-reload`를 실행한다. 자동 기동과 실제 앱 연결은 점검 시간에 검증한다.

## 중단과 롤백

초기화 오류 시 해당 클러스터의 생성 단계와 역할, DB 소유자를 확인한다. 신규 클러스터임을 확인한 경우에만 MiniPC에서 `sudo pg_ctlcluster 16 chit stop`으로 중지하고 `pg_lsclusters`에서 down을 확인한다. 자동 기동을 설정했다면 start.conf를 manual로 되돌리고 systemd를 다시 읽는다. 기존 클러스터와 데이터, 백업은 보존한다.

운영 연결 이후에는 쓰기 유입을 차단하고 변경 전 설정과 접근 규칙을 복원한다. 이전 DB로 되돌릴 경우 마지막 쓰기 이후 데이터 차이부터 대조한다. 데이터 복구는 별도 경로에서 수행하고 검증된 복구본으로만 전환한다. 기존 DB를 덮어쓰거나 자동으로 삭제하지 않는다.

## 로컬 리허설

이 저장소 루트에서 아래 명령을 실행한다. Chit 저장소의 확인한 커밋과 로컬 Docker 이미지 `postgres:16-alpine`이 필요하다. 임시 DB는 네트워크를 차단하고 종료 시 제거한다.

```sh
hosts/minipc/chit-postgres/smoke.sh "$CHIT_CHECKOUT" "$CHIT_COMMIT"
```

초기화 재실행 거부, 트랜잭션형 SQL Up 구문, 런타임 계정의 쓰기와 DDL 거부, 합성 행의 논리 복원을 검사한다. 실제 Goose 버전 기록, MiniPC 접속 권한과 [R2 물리 복구](R2.md)는 별도 검증 대상이다.
