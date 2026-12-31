# 일회성 CPU 워커 가입 후보

[단일 CPU 계획](../../../docs/plans/karpenter-single-cpu-local.md)의 B1과 B2를 위한 오프라인 후보이다. 실제 AMI, AWS, Tailscale, K3s 가입과 재기동은 미검증이다. 유료 자원과 운영 권한을 변경하지 않는다.

## 기동 경계

[NodeClass](../workers/nodeclass.yaml)의 userData는 AMI에 설치한 homelab-worker-bootstrap만 호출한다. 이 파일과 bootstrap.py를 각각 /usr/local/libexec/homelab-worker-bootstrap과 /usr/local/libexec/homelab-worker.py에 root 소유 실행 파일로 넣고 homelab-worker.service를 /etc/systemd/system에 설치한다. 이미지에서 해당 유닛은 자동 시작하지 않는다. systemctl start 성공은 Node Ready의 증거가 아니다.

1. 런타임 승인, swap 비활성, tmpfs, 바이너리 해시와 버전을 검사한 후 IMDSv2에서 계정·서울 AZ·인스턴스 유형·ID를 확인한다. EC2NodeClass의 IMDSv2 강제, hop limit 1과 worker instance profile은 별도로 대조한다.
2. root 전용 AWS CLI v2로 기존 두 Secrets Manager 경로의 AWSCURRENT를 조회한다. 워커 토큰은 독립 확인한 CA 해시가 붙은 K10 형식의 bootstrap token만 허용한다. 서버 관리자용 토큰, 짧은 토큰, 다른 CA는 거부한다.
3. [status --json](https://github.com/tailscale/tailscale/blob/v1.96.4/cmd/tailscale/cli/status.go)은 NeedsLogin 종료 코드 분기 전에 JSON을 반환한다. NeedsLogin인 경우에만 [Tailscale CLI v1.96.4](https://github.com/tailscale/tailscale/blob/v1.96.4/cmd/tailscale/cli/up.go)에 익명 pipe로 OAuth client_secret을 전달한다. CLI가 file: 인자를 먼저 읽고 OAuth 훅에 전달한다. 해당 [OAuth 구현](https://github.com/tailscale/tailscale/blob/v1.96.4/feature/oauthkey/oauthkey.go)은 client_id를 사용하지 않고 Reusable=false, Ephemeral=true로 auth key를 생성한다. URL 옵션 삽입과 자동 기기 승인은 허용하지 않는다. OAuth 교체와 제한된 auth_keys 권한, 태그·라우트·승인 정책을 먼저 검증한다. 재기동 시 기존 Running 노드의 hostname, 태그, Online, 주소를 재검사한다.
4. [K3s agent v1.36.5+k3s1](https://github.com/k3s-io/k3s/blob/v1.36.5%2Bk3s1/pkg/cli/agent/agent.go)에서 [토큰 파일 읽기](https://github.com/k3s-io/k3s/blob/v1.36.5%2Bk3s1/pkg/util/file.go)는 /proc/self/fd/0으로 연결된 익명 pipe를 사용한다. secret 원문을 argv, 환경, 파일, 콘솔에 남기지 않는다. K3s 출력도 폐기하므로 실패 시 외부에서 등록 상태와 독립 감시 타이머를 확인해야 한다.

## API 경로

K3s 목적지는 SAN과 워커 접근 정책에 맞춘 https://172.30.1.70:6443으로 고정한다. MiniPC의 Tailscale 주소는 사용하지 않는다. tag:k3s-worker에서 MiniPC의 LAN /32 경로를 수락하도록 --accept-routes를 지정한다. 가입 직전에 ip -j -4 route get 172.30.1.70 결과의 목적지, tailscale0 장치 및 워커의 Tailscale IPv4 출발 주소를 확인한다. 다른 경로는 차단한다. 워커의 --node-ip는 Tailscale 주소를 유지한다. 라우팅 확인만으로 API 연결 및 TLS 검증 성공을 판정하지 않는다.

## AMI 선행 조건

- Python 3.11 이상, systemd, findmnt, JSON 출력을 지원하는 /usr/sbin/ip, 고정된 AWS CLI v2와 OAuth 기능이 포함된 Tailscale, K3s가 필요하다. 이미지 빌드에서 배포본 서명·체크섬 및 CLI 전체 의존성을 검증한다. 기존 사용자 설정, kubeconfig, 복제된 Tailscale 상태가 있는 이미지는 사용하지 않는다.
- /etc/homelab/worker.json은 이미지의 root 관리 설정이다. account는 승인된 12자리 계정 문자열, serverIPv4는 [컨트롤러](../controller-values.yaml)와 동일한 MiniPC LAN 주소 172.30.1.70, caSHA256은 독립 확인한 소문자 64자리 CA 해시다. sha256 객체의 키는 /usr/local/bin/k3s, /usr/bin/tailscale, /usr/sbin/tailscaled, /usr/local/bin/aws이며 각 값은 승인된 해당 파일의 SHA-256이다. 운영 설정 파일은 이 저장소에 두지 않는다.
- [K3s 내부 구현](https://github.com/k3s-io/k3s/blob/v1.36.5%2Bk3s1/pkg/agent/config/config.go)은 kubelet, kube-proxy, controller kubeconfig를 생성한다. kubeconfig 파일 생성을 일절 허용하지 않는 제약에서는 실행할 수 없다. 이번 단일 CPU 시험에서 승인한 메모리 파일시스템에 한해 runtimeKubeconfigApproved를 true로 지정한다. 누락 시 AWS 조회 전 종료한다.
- /run/homelab-agent는 root 전용 tmpfs다. K3s 실행 파일 추출에 필요한 exec 마운트, /etc/rancher/node의 노드 암호 휘발성 보관, tailscaled의 메모리 상태, 디버그 로그·코어 덤프 차단을 이미지 검증에 포함한다. 특히 2 GiB 환경에서 containerd 이미지 저장 공간과 메모리 압박을 검증하기 전 부하를 허용하지 않는다. 별도 스토리지를 구성할 때 kubeconfig와 개인키 경로는 제외한다.
- 서비스 재시작은 10분에 3회로 제한한다. 인스턴스 재부팅 시 휘발된 노드 ID와 암호를 자동 재발행하지 않는다. 승인한 중단 기준에 따라 수요를 제거하고 해당 NodeClaim, EC2, EBS, Tailscale 등록 및 노드 암호를 확인해 회수한다.

## 호스트 저장소와 데몬 검증

- 이미지는 /run/homelab-agent, /etc/rancher/node, /var/lib/kubelet, /var/lib/tailscale에 root 소유 별도 tmpfs를 데몬 시작 전에 마운트한다. 첫 경로는 exec가 필요하다. 시스템 swap은 끈다. 서비스 재시작 때도 노드 암호와 클라이언트 키가 유지되도록 마운트를 해제하지 않는다. K3s와 kubelet에 별도 영속 마운트나 symlink를 추가하지 않는다.
- /var/lib/homelab-containerd는 암호화된 루트 볼륨의 ext4 또는 overlay 호환 XFS 디렉터리다. tmpfs 마운트 후 이 디렉터리를 /run/homelab-agent/agent/containerd에 bind mount한다. 이미지 snapshot이 RAM에 쌓이는 것을 막는다. 사전 검사는 bind 원본과 장치·파일시스템을 대조한다. 실제 암호화, overlay, 이미지 크기, 시스템과 kubelet의 메모리 여유는 AMI에서 추가 검증한다.
- tailscaled-volatile.conf를 /etc/systemd/system/tailscaled.service.d/에 설치한다. [데몬](https://github.com/tailscale/tailscale/blob/v1.96.4/cmd/tailscaled/tailscaled.go)의 실행 경로·인자, 메모리 상태, 로그 전송 금지와 표준 출력·오류의 /dev/null 연결을 검사한다. 기동 전 디스크에 저장된 노드 신원은 허용하지 않는다.
- AWS CLI는 프로필·자격 파일·HOME을 /dev/null로 격리하고 TMPDIR을 위 tmpfs로 한정한다. AWS CLI v2.41.2에서 버전과 오프라인 input skeleton 출력을 확인했다. 실계정의 임시 자격 및 SecretString 사용 시 파일 쓰기 여부는 이미지에서 합성 응답과 파일 접근 추적으로 추가 검증한다.

## 런타임 파일 권한

가입 서비스는 umask 0077로 자격을 준비하고 네 개 tmpfs의 root 전용 접근 권한(0700)을 확인한다. stdin에 익명 pipe를 연결하고 로그 출력을 차단한 뒤 K3s로 exec하기 직전에만 umask를 0022로 전환한다. containerd에 0077이 상속되면 이미지 루트가 0700으로 풀려 비특권 Pod가 /bin/sh에 접근할 수 없었던 문제를 방지한다. 기존 자격 디렉터리의 권한은 변경하지 않는다.

회귀 검사는 0077로 시작한 자식의 실제 exec 이후 umask와 익명 pipe 전달, 외부 읽기 권한이 열린 tmpfs의 거부를 함께 확인한다. 기존에 잘못 풀린 스냅샷의 권한은 소급 수정하지 않는다. 새 이미지에서 비특권 HTTP Pod의 실행과 응답을 다시 검증한다.

## 로컬 검사

이 디렉터리에서 `python3 -B -m unittest -v`로 바이트코드 파일 생성 없이 합성 입력과 실제 익명 pipe 전달을 검사한다. 11개 검사 성공을 기대한다. `sh -n homelab-worker-bootstrap`은 systemd를 시작하지 않고 셸 구문만 검사하며 성공 시 출력이 없다.
