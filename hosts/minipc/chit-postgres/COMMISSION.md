# 16/chit 최초 구성

nika의 유지보수 시간에 클라이언트와 다른 관리 작업을 중지한다. 총괄은 root만 수정 가능한 위치에 이 디렉터리와 고정 migrations.tar, linux-amd64 Goose v3.26.0 바이너리, PEM 사설 CA 인증서·서버 인증서·무암호 서버 개인키를 준비한다. CA 개인키는 호스트에 복사하지 않는다. 서버 이름 chit-db.internal은 호스트에서 127.0.0.1로만 해석되어야 한다.

개발 머신의 Chit 저장소에서 `git archive ef796f1355dee56757a590cad8b5b45bc6959dc4 apps/api/migrations > migrations.tar`로 입력을 만든다. SHA-256은 `13df4e23ae5b4e2fe11546f554ea1795eb1494de8c1aa785351c8e2b629dd142`이다. 운영 명령을 실행하는 mount namespace에서 DNS 또는 /etc/hosts 매핑을 준비한다.

이 디렉터리에서 아래 파이프의 왼쪽을 총괄의 비밀 공급기로 대체한다. 공급기는 서로 다른 64자리 hex 두 줄을 migrator, API 순으로 stdout에만 쓴다. 터미널 입력, 셸 추적, tee, 환경 변수 내보내기와 세션 녹화를 피한다. sudo의 stdin 로깅이 꺼진 실행 경로를 사용한다. sudo 인증은 먼저 끝낸다.

```sh
secret-provider | sudo -n env -i ./commission.sh /secure/ca.pem /secure/server.pem /secure/server.key /secure/goose /secure/migrations.tar
```

성공 출력은 48개 적용과 API 권한 거부 확인이다. 실패하면 작업을 중지하고 /var/backups/chit-commission을 보존한다. 이 디렉터리가 생긴 뒤에는 재실행을 거부한다. 원본 postgresql.conf와 pg_hba.conf가 모두 있으면 root로 각 파일을 cp -p로 /etc/postgresql/16/chit/ 아래 같은 이름에 복구하고 pg_ctlcluster 16 chit reload 후 peer 접속과 loopback 리스너를 확인한다. 서비스가 멈췄다면 원본 복구 후 start 한다. 별도 보호 저장소로 두 설정과 소유권·권한을 회수한다. DB·역할·마이그레이션 부분 적용 상태는 postgres peer로 조사해 총괄에게 인계한다. 자동 삭제나 재시도는 하지 않는다.

개발 머신의 이 디렉터리에서 `./test-commission.sh /home/user/workspace/project/chit`를 실행하면 로컬 Docker의 네트워크 격리 컨테이너가 같은 tar, Goose, 인증서 검사, SQL과 복구 함수를 시험한다. PostgreSQL 관리 명령과 호스트 식별은 Ubuntu 전용이며 이 Alpine 시험 범위 밖이다.
