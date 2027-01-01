# Ubuntu 24.04 amd64 일회용 빌더

[오프라인 설치](README.md)와 같은 가입 도구 및 마운트 유닛을 별도 일회용 EC2 이미지에 넣는 경로다. 렌더러는 외부 통신 없이 raw user-data만 출력한다. builder.sh.in은 템플릿이므로 직접 실행하지 않는다. 렌더 결과도 빌더 외부에서 실행하지 않는다.

## 입력과 범위

승인된 Canonical Ubuntu 24.04 amd64 새 EC2와 /dev/sda1 암호화 8 GiB gp3 루트 한 개만 대상으로 한다. 시작 담당자가 IMDSv2 필수, hop limit 1, 인스턴스 프로파일·SSH 키 없음, 진입 트래픽 차단, 종료 시 stop, 실행 ID와 독립 회수 기한을 확인한다. 워커용 AMI의 실제 RootDeviceName도 /dev/sda1인지 확인한다. EC2 시작·AMI 생성·회수 권한을 빌더에 넣지 않는다.

이 디렉터리에서 아래 명령을 사용한다. ACCOUNT는 12자리 대상 계정, CA는 독립 검증된 공개 K3s CA의 소문자 64자리 SHA-256이다. RUN은 이번 실행에만 사용하는 1~64자의 영숫자·밑줄·하이픈 조합이다. OUT은 저장소 밖의 새 파일 경로다. -B는 바이트코드 파일 저장을 생략한다. 렌더 성공 시 최대 16,384바이트의 셸 파일이 생성된다. 명령 종료 코드와 파일 크기를 확인하고 실패한 출력은 사용하지 않는다.

```sh
python3 -B render_builder.py --account "$ACCOUNT" --ca-sha256 "$CA" --run "$RUN" > "$OUT"
```

[고정 배포본](README.md) 3개의 SHA-256을 각각 검증한 뒤에만 실행 파일을 설치한다. AWS CLI의 공식 서명 검토는 고정값을 채택한 시점의 사전 검증이다. 빌더는 배포본 해시를 대조한다. K3s, Tailscale, AWS CLI의 버전과 설치된 실행 파일 해시를 확인하고 Tailscale 기본 환경 파일 및 메모리 전용 설정을 배치한다. swap과 코어 덤프를 제한하며 빌더에서는 워커와 Tailscale 서비스를 시작하지 않는다.

## 종료 판정

cloud-final.service가 종료된 후 별도 일회용 systemd 작업이 cloud-init 실행 기록, 기존 machine-id, SSH 호스트 키와 인스턴스별 스크립트를 정리한다. 디스크 동기화 후 콘솔에 정확한 한 줄 `HOMELAB_BUILD_OK RUN`을 출력한다. 성공과 실패 모두 콘솔 출력 후 전원 종료 요청까지 90초를 둔다. 정지 뒤 콘솔 기록을 조회할 수 없는 경우에 대비한 관찰 구간이며, 표식이 안 보이면 정지 자체를 성공으로 간주하지 않는다. 이 문자열은 실행 구분용이며 암호학적 서명을 제공하지 않는다. 해당 실행 ID의 콘솔 성공 기록과 실제 stopped 상태를 모두 확인한 후에만 AMI 생성 후보로 사용할 수 있다.

`HOMELAB_BUILD_FAILED RUN stage`, 표식 누락, 기한 초과, 예상과 다른 인스턴스 상태에서는 AMI 생성을 중단하고 승인된 외부 회수 절차를 따른다. OS의 poweroff만으로 EC2·EBS 회수 완료를 판단하지 않는다.

이 디렉터리에서 `python3 -B -m unittest -v test_builder`를 실행하면 렌더링, 셸 구문, 고정값, 입력 거부, 유닛과 합성 ZIP 전달 검사가 수행된다. 실제 Ubuntu 부팅 및 cloud-init 재실행 검증은 별개다. 첫 워커에서 이전 빌더 스크립트 재실행이 없고 새 userData만 소비됐는지 확인한다.

## 빌더 실행과 재사용

[build_ami.py](build_ami.py)는 빌드 코드를 재사용한다. 기본값은 AWS에 접속하지 않고 생성 요청을 렌더링한 뒤 실행 ID·인스턴스 유형·리전·user-data 해시를 JSON으로 출력한다. 클러스터와 Terraform은 변경하지 않는다. 실제 실행은 별도 비용 승인과 사전 점검이 필요하다. AMI와 스냅샷을 보존하는 승인이 없다면 실험 종료 후 함께 정리한다.

### 준비

- 독립 감시 호스트의 이 디렉터리에서 실행한다. 저장소에 고정한 계정·서울 리전과 [빌더 감시기](../guard/builder_guard.py)의 Ubuntu 원본 AMI를 확인한다. 대상 AMI가 교체되면 원본 소유자·루트 장치·버전·체크섬 검토부터 다시 한다.
- 대상 계정의 기존 서브넷과 같은 VPC의 수신 규칙이 없는 보안 그룹을 사용한다. 예외적으로 사전 검토한 TCP 22 단일 IPv4 원본만 있는 경우 실제 실행에 `--reviewed-ssh-cidr "$CIDR"`를 명시한다. /24보다 넓은 범위는 거부한다. 그룹 자체는 수정하지 않는다.
- 아래 `CA`는 공개 CA의 SHA-256, `SUBNET`과 `SG`는 검토한 AWS 리소스 ID다. 실행마다 UTC 시각과 임의의 8자리 소문자 16진수로 새 RUN을 만든다. 같은 RUN을 감시기와 빌더에 전달한다.

```bash
RUN="build-$(date -u +%Y%m%dT%H%M%SZ)-$(openssl rand -hex 4)"
python3 -B build_ami.py "$RUN" --ca-sha256 "${CA:?}" --subnet "${SUBNET:?}" --sg "${SG:?}"
```

### 비용 승인 후에만 실제 실행

1. Python 3.11 이상과 boto3, AWS CLI v2, systemd 사용자 타이머를 준비한다. CLI와 SDK가 같은 계정과 리전을 사용하도록 설정한다. IAM에서 승인된 실험 태그와 사용 범위를 제한하고 자격 유효기간과 절전 설정을 확인한다. 빌더에는 인스턴스 프로필과 SSH 키를 지정하지 않는다.
2. 아래 첫 명령은 RUN의 상태를 조회한다. 기존 대상이 없고 조회가 성공한 경우에만 두 번째 명령으로 감시기를 등록한다. `--confirm-reap`은 35분 경과 또는 빌더 중복 감지 시 실제 종료를 허용한다. 아래 예시는 타이머 시작 후 1초에 최초 실행하고 매 실행 종료 후 22초 뒤에 반복한다. 사용자 세션 종료·호스트 절전·자격 만료·네트워크 장애 시 시간 제한은 보장되지 않는다.

```bash
GUARD="$(realpath ../guard/builder_guard.py)"
python3 -B "$GUARD" "${RUN:?}"
systemd-run --user --unit="$RUN" --on-active=1s --on-unit-inactive=22s \
  --timer-property=AccuracySec=1s --property=TimeoutStartSec=110s \
  --setenv=AWS_IGNORE_CONFIGURED_ENDPOINT_URLS=true \
  "$(command -v python3)" -B "$GUARD" "$RUN" --confirm-reap "$RUN"
journalctl --user -u "$RUN.service" -n 8 --no-pager
```

3. 첫 타이머 실행에서 `dry_run=false`, `seen=[]`과 성공을 확인한다. 감시기의 표준 상태 경로와 위 인자 순서를 유지한다. 8분 이내 아래 명령을 실행하면 시작 전 계정·기존 인스턴스·네트워크·회수 타이머·최근 상태 기록과 EC2 DryRun 응답을 확인한다. 응답이 유실돼도 같은 요청을 자동 재시도하지 않는다.

```bash
python3 -B build_ami.py "${RUN:?}" --ca-sha256 "${CA:?}" \
  --subnet "${SUBNET:?}" --sg "${SG:?}" --confirm-build "$RUN"
```

4. 공개 IPv4, 암호화 gp3 8 GiB, IMDSv2 필수, hop limit 1, 표준 크레딧의 온디맨드 t3.small 한 대를 요청한다. 빌더가 실행 중이거나 종료 중일 때 본 성공 표식을 메모리에 보관한다. 콘솔에 실패 표식이 있으면 중단한다. 25분 이내 성공 표식과 실제 정지, 감시기 관찰과 루트 볼륨 구성을 확인하고 30분 전에 AMI 생성을 요청한다.
5. 정상 및 예외 경로에서 계정·태그·빌더 신원을 다시 대조해 종료를 요청한다. 생성된 비공개 AMI와 그 루트 스냅샷의 소유자·태그·원본 볼륨·암호화·크기·준비 상태와 EC2 종료를 확인하면 ID를 JSON으로 출력한다. AMI 준비 대기는 RUN 기준 최대 45분이다. AMI 메타데이터 확인 후 워커의 실제 부팅 검증도 필요하다.
6. **오류가 나도 새 RUN으로 다시 실행하지 않는다.** 응답 유실이나 타임아웃 뒤에는 `HomelabRun` 및 `HomelabExperiment=karpenter-cpu-image` 태그로 EC2·EBS·ENI·AMI·스냅샷을 직접 대조한다. 빌더 종료와 EBS·ENI 부재가 확인된 뒤에만 `systemctl --user stop "$RUN.timer"`로 해당 타이머를 해제한다. 빌드 도구는 AMI와 스냅샷을 삭제하지 않는다. 워커와 시작 템플릿 회수 후 실행 태그·소유자·실제 AMI 매핑을 대조하고 승인된 AMI 등록 해제와 스냅샷 삭제 후 각각 부재를 검증한다.

### 오프라인 검사

이 디렉터리에서 `python3 -B -m unittest -v test_build_ami`로 기본 dry-run, 명시적 실행 확인, 타이머와 이력, 성공 표식 보존, 잘못된 계정·수신 규칙·종료 직전 프로필 및 이미지 메타데이터 거부를 모의 검사한다. 이 검사는 boto3 설치나 실제 AWS 자격을 사용하지 않는다.
