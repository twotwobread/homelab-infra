# 로컬 PG16 물리 복구 리허설

Linux amd64와 로컬 Docker 소켓을 사용한다. 실행마다 네트워크가 없는 새 컨테이너를 만들고 내부 루프백으로 TLS 연결을 검사한다. 데이터와 키는 컨테이너 tmpfs에 생성한다. 호스트 포트, 호스트 데이터 마운트, 운영 자격 증명은 필요 없다.

## 이미지 준비

이 디렉터리에서 아래 Bash를 실행한다. 빌드할 때만 Goose 공식 바이너리와 Alpine 패키지를 내려받는다. 임시 빌드 컨텍스트에는 Goose만 들어가며 Dockerfile이 SHA-256을 검사한다. posix 이미지만으로 기본 검사를 실행할 수 있다.

```bash
(
  set -eu
  ctx=$(mktemp -d)
  trap 'rm -rf -- "$ctx"' EXIT
  curl -fLsS https://github.com/pressly/goose/releases/download/v3.26.0/goose_linux_x86_64 -o "$ctx/goose"
  docker --host unix:///var/run/docker.sock build --target drill -t chit-pg16-drill:posix -f drill/Dockerfile "$ctx"
  # 선택 사항. 로컬 chit-minio와 chit-minio-init에 각각 /usr/local/bin/minio와 mc가 있어야 한다.
  if docker --host unix:///var/run/docker.sock image inspect chit-minio:latest chit-minio-init:latest >/dev/null 2>&1; then
    docker --host unix:///var/run/docker.sock build --target s3 -t chit-pg16-drill:s3 -f drill/Dockerfile "$ctx"
  fi
)
```

## 실행과 판정

같은 위치에서 다음 명령을 실행한다. 첫 인자는 지정 커밋을 가진 Chit 체크아웃이다. 스크립트는 ee307e4의 `apps/api/migrations`만 git archive로 읽는다. 두 번째 인자가 posix이면 로컬 저장소, s3이면 컨테이너 안에 만든 TLS MinIO 버킷을 사용한다.

```bash
./rehearse.sh /home/user/workspace/project/chit posix
./rehearse.sh /home/user/workspace/project/chit s3
```

각 실행은 처음 생성한 PG16에서 초기화 재실행 거부, Goose 48개 적용, API DML과 DDL·이력 SELECT/DELETE·시퀀스 SELECT/nextval 거부를 확인한다. SAN·CA를 검증하는 연결이 성공하고 잘못된 CA·호스트명과 평문 연결이 각각 예상 사유로 실패해야 한다.

pgBackRest의 WAL 보관 확인과 암호화 전체 백업을 마친 뒤 원본을 중지하고 잘못된 키로 복원 실패를 확인한다. 올바른 키로 별도 빈 데이터 경로에 복원해 PostgreSQL이 복구를 끝낼 때까지 기다린다. 실행 중인 데이터 경로와 아카이브 꺼짐, 합성 행과 API 권한을 다시 확인한다. 마지막 PASS와 종료 코드 0이 합격 조건이다. 생성한 컨테이너와 임시 파일은 종료 시 정리한다. 강제 종료로 남은 경우 해당 실행의 컨테이너 ID와 마운트를 확인한 뒤 그 인스턴스만 회수한다.

운영 Vault·SSH·MiniPC, 원격 R2와 앱 배포는 별도 승인 범위다. 이 리허설은 전체 백업 직후의 물리 복원을 검사한다. 운영 적용 조건과 이전 절차는 [호스트 절차](HOST.md)와 [백업 절차](R2.md)를 따른다.
