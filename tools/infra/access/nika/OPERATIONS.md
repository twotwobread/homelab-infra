# nika 운영 상태 조회 설치와 회수 연습

총괄이 nika의 신뢰 터미널에서 실행한다. 기존 관리자 SSH를 별도 창에 유지하고 재접속도 확인한다. 대상은 Ubuntu 24.04.3의 `tailscale0` 주소 100.64.29.60, TCP 2222, Vault `https://nika.tail132c0e.ts.net:8200`이다. 시스템 CA로 Vault TLS가 검증되고 관리자 콘솔에서 Vault 소유자의 **유효기간이 있는** 자격을 직접 입력할 수 있어야 한다. WSL에서 2222가 막히면 nika에서 실행한다. 기존 관리 접속은 localhost:22에서도 기존 Ed25519 호스트 키로 도달할 수 있어야 한다.

## 검토한 파일 준비

검증한 커밋의 저장소 루트에서 다음 명령으로 상태 조회용 배포 아카이브를 만든다. 마지막 줄의 digest와 커밋을 신뢰 경로로 대조한다. 아카이브에는 비밀과 fixture 설치 정책이 들어가지 않는다.

```bash
rev=$(git rev-parse HEAD)
git -C tools/infra/access archive --format=tar "$rev" -- \
  run.py approve.py console.sh server sudoers sshd.conf approve.hcl role.json \
  nika/host.py nika/vault_owner.py nika/commission.py nika/homelab-status.service \
  > nika-status.tar
sha256sum nika-status.tar
```

nika로 아카이브만 전달한다. nika에서 `digest`에 **독립적으로 대조한 SHA-256**을 지정하고 다음을 실행한다. root가 자기 임시 사본을 검증한 뒤 새 staging에 푼다. 기존 staging 경로가 있으면 중단한다. 같은 검증본을 다시 사용할 때는 staging 준비를 생략한다.

```bash
sudo /bin/bash -eu -c '
  umask 022
  [[ "$1" =~ ^[0-9a-f]{64}$ && ! -e /opt/homelab-status && ! -L /opt/homelab-status ]]
  tmp=$(mktemp /opt/.nika-status.XXXXXXXX)
  trap '\''rm -- "$tmp"'\'' EXIT
  cat > "$tmp"
  echo "$1  $tmp" | sha256sum -c -
  mkdir -m 0755 /opt/homelab-status
  tar --no-same-owner --no-same-permissions -xf "$tmp" -C /opt/homelab-status
' stage "$digest" < nika-status.tar
```

## 한 번의 운영 점검

nika에서 **일반 사용자**로 실행한다. 총괄이 준비한 venv가 승인·실행 도구를 구동한다. root bootstrap은 시스템 Python 표준 라이브러리만 사용한다.

```bash
py="$HOME/.local/state/infra-access-c0e429c7/venv/bin/python3"
"$py" -I /opt/homelab-status/nika/commission.py
```

1. Vault 소유자 자격을 숨김 프롬프트에 한 번 입력한다. 전용 `homelab-ssh` mount와 CA, `status` 서명 role, 정책과 token role `homelab-nika-status`를 만든다. owner의 홈에 공개 CA·설정만 담긴 `.homelab-nika-status.json` 영수증을 보존한다. 이름 충돌, 구성 불일치, 영수증 유실 시 기존 상태를 덮어쓰지 않는다. 부분 생성 시 소유자가 전용 이름들의 상태와 Vault 감사를 검토한 후 복구한다.
2. CA 지문과 관리자 복구 접속을 확인해 승인한다. 하나의 sudo 프로세스가 전용 계정·키·설정·sudo 규칙·systemd unit을 설치하고 이후 pause/resume까지 담당한다. sudo 인증이 필요하면 해당 터미널에서 입력한다. 호스트는 `tailscale0`의 IPv4, 기존 2222 리스너와 파일·계정 충돌, 기본 sshd 및 PAM 경로, 실효 sudo 규칙을 확인한다. 사용자 홈은 비어 있고 root 소유이며 shadow 암호는 `*`로 잠긴다. 기본 sshd의 조건부 Match, 외부 키 공급자, 검토하지 않은 PAM 인증 스택이면 중단한다. 기존 sshd를 수정하거나 재시작하지 않는다.
3. 표시된 전용 호스트 키 지문을 nika의 별도 관리 창에서 `ssh-keygen -lf /etc/homelab-access/known_hosts`로 대조한다. 요청마다 UUID·작업·일회용 공개키를 확인하고 YES를 입력한다. 정상 인증서로 기본 SSH가 실제로 인증을 거부하는지 먼저 확인한 뒤, 전용 SSH에서 package와 database를 각각 조회한다. 결과는 UUID와 상태로만 표시한다.
4. 전용 unit과 자식 세션을 중지하고 부팅 자동 시작을 해제한다. 호스트는 unit의 inactive·disabled 상태와 빈 cgroup을 확인한다. 전용 sshd 설정은 CA 신뢰를 끄고 homelab-ops 로그인을 거부한다. 계정 셸을 nologin으로 바꾸고 해당 sudoers 파일을 제거한 뒤 두 조회의 sudo 권한 거부를 검사한다. Vault 서명 role을 일시 제거해 미리 발급된 서명 토큰으로 서명이 거부되고 TCP 연결도 거부되는지 확인한다. 차단 상태에서 61초를 기다려 기존 승인 자격이 만료되면 같은 CA와 호스트 키로 role과 리스너를 복구한 뒤 새 UUID로 package 조회를 다시 승인한다. 기본 관리자 접속과 실제 DB는 유지된다.
5. 마지막에 `systemctl is-active homelab-status.service`, `systemctl is-enabled homelab-status.service`, `ss -ltn 'sport = :2222'`를 확인한다. 기대값은 active, enabled, 100.64.29.60:2222 한 건이다. 요청 UUID 파일은 `/var/lib/homelab-access`에 남는다. 키·토큰은 기록하거나 전달하지 않는다.

Owner 권한은 전용 SSH mount 생성·설정, 전용 ACL과 token role 관리, 해당 role을 통한 토큰 발급, 자기 자격 조회 및 위 구성 읽기가 필요하다. 일상 서명 토큰에는 전용 status 정책 하나만 붙고 default 정책·갱신 없이 최대 60초·1회로 제한된다. 일반 요청자에게 owner 또는 발급 권한을 배포하지 않는다. 기존 인증 backend나 관리자 정책은 수정하지 않는다.

일상 조회는 venv를 활성화하고 `bash /opt/homelab-status/console.sh --nika package "$request_id"`를 실행한다. database도 같은 방식이다. 공개 요청을 검토한 다음 owner 자격은 발급기 프롬프트에만 입력한다. 발급기→승인기→실행기는 익명 파이프를 사용한다.

## 중단·복구

실패 메시지가 나오면 현재 단계에서 멈춘다. 계정·키·감사 기록을 삭제하거나 초기화하지 않는다. 부분 설치된 파일, 사용자, 기존 unit이나 2222 점유 충돌은 총괄이 소유권을 대조한다. 복구를 위해 기존 관리 sshd를 변경하지 않는다. 호스트는 회수 대상의 UID·CA·호스트 공개키를 root 소유 paused 기록에 결합한다. 중간에 끊긴 전환은 같은 지문으로 pause를 다시 실행해 회수를 마친다. 검토본과 파일 내용·소유권이 다르면 충돌을 먼저 조사한다. resume은 온전히 회수된 동일 설치에서만 전용 설정, 셸, sudoers를 복원한다. 활성화 직후 PID나 호스트 키 지문 확인이 실패해도 전용 권한을 다시 회수한다. apply로 회수 상태를 해제할 수 없다. 현재 상태는 관리 창에서 `systemctl status homelab-status.service`와 2222 리스너로 확인한다.

서비스와 권한 회수가 끝나면 root 소유 `/etc/homelab-access/paused`(0600)에 요청 UUID별 감사 파일의 SHA-256을 보관한다. 반복 pause와 resume은 이 기준본을 대조한다. 파일을 분실하거나 내용이 달라지면 리스너를 닫아 둔 상태에서 원본 기록을 원래 이름·소유자·권한으로 복원한 뒤 resume한다. 링크나 특수 파일도 거부한다. 최초 스냅샷 생성에 실패했거나 이전 버전의 pause 기록에 스냅샷이 없으면 권한 회수를 유지하고 운영자가 백업·감사 근거를 검토한다. 재시도로 기준본을 만들거나 pause 기록을 삭제하지 않는다.

수동 제어는 이미 확인한 CA 공개키와 지문을 사용한다. nika의 동일 owner 계정에서 아래 명령을 **한 단계씩** 실행한다. host.py의 check는 기동된 unit의 파일·계정·sudo·리스너와 MainPID를 검증한다. Vault verify는 영수증과 일치하는 활성 서명 구성에서만 성공한다.

```bash
dir=/opt/homelab-status/nika
ca=/etc/homelab-access/ca.pub
fp=$(ssh-keygen -lf "$ca" | awk '{print $2}')
sudo /usr/bin/python3 -I "$dir/host.py" check "$ca" "$fp"
"$py" -I "$dir/vault_owner.py" verify
sudo /usr/bin/python3 -I "$dir/host.py" pause "$ca" "$fp"
"$py" -I "$dir/vault_owner.py" pause
sleep 61
"$py" -I "$dir/vault_owner.py" resume
sudo /usr/bin/python3 -I "$dir/host.py" resume "$ca" "$fp"
```

pause 직후 관리 창에서 아래 읽기 전용 검사를 실행할 수 있다. 순서대로 sudo 허가 없음, 셸 `/usr/sbin/nologin`, `trustedusercakeys none`과 `denyusers homelab-ops`를 확인한다. `ca.pub`는 복구용 공개키로 보존된다.

```bash
sudo -l -U homelab-ops
getent passwd homelab-ops | cut -d: -f7
sudo /usr/sbin/sshd -T -f /etc/homelab-access/sshd.conf \
  -C user=homelab-ops,host=nika,addr=100.64.29.60 | grep -E '^(trustedusercakeys|denyusers) '
```

회수 상태를 유지하려면 두 pause 후 멈춘다. 이미 발행한 SSH 인증서는 Vault role 삭제 후에도 만료까지 유효하므로 호스트를 먼저 차단한다. CA·호스트 키·감사 기록은 복구에 재사용한다. 영구 철거는 별도 소유권 검토 대상이다.

## 검증자 실행 경로

저장소 루트에서 `bash tools/infra/access/fixture.sh --nika`로 실제 Vault dev TLS·기본 sshd·전용 sshd·sudo·PG16을 사용하는 격리 점검을 수행한다. 이 Docker 시험은 관리망 주소를 loopback으로 대체하고 전용 sshd를 전경 프로세스로 중지·재시작한다. 실제 systemd 부팅 및 Tailscale ACL은 위 VM/호스트 실행 절차에서 확인한다. 기존 회귀는 `bash tools/infra/access/fixture.sh`와 `python3 tools/infra/test_preflight.py`로 수행한다. VM에서 운영 bootstrap 전체를 연습하려면 전용 격리 DNS·신뢰 CA·Vault와 nika 호스트명, 지정된 인터페이스·주소·Ubuntu 릴리스 및 기본 관리자 SSH를 준비한다. VM이 운영 Vault에 연결되는 경로는 차단한다.
