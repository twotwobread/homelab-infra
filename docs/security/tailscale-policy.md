# Tailscale 정책 템플릿

## 출처와 상태

[정책 예제](../../network/tailscale/policy.hujson.example)는 2026-11-20 검증에 사용한 직접 연결 구성을 반영한다. 관리 노트북에서 Pi의 Tailscale 주소로 SSH 접속했고, 두 온프레미스 노드와 EC2 사이의 파드 HTTP 및 EC2의 클러스터 DNS를 확인했다. [검증 기록](../validation/k3s-seoul-ec2-vxlan.md)

이 템플릿은 기기 등록·경로 광고·경로 승인을 수행하지 않는다. placeholder가 남은 상태로는 적용할 수 없다. IP 주소 자체는 인증 비밀이 아니지만 환경 정보를 분리하고 재사용하기 위해 템플릿화했다.

## 허용 범위

| 출발지 | 목적지 | 허용 |
| --- | --- | --- |
| 관리 노트북, iPhone, iPad | minipc Tailscale IPv4 | TCP 22, 443, 6767, 8443, 8200 |
| 관리 노트북 | minipc Tailscale IPv4 | TCP 2222 (운영 미적용·실접속 미검증) |
| Pi Tailscale IPv4 | minipc Tailscale IPv4 | TCP 8200 (Vault) |
| 관리 노트북 | minipc LAN IPv4 | TCP 22, 6443 |
| 관리 노트북 | Pi Tailscale IPv4 | TCP 22 |
| iPhone, iPad, minipc | 관리 노트북 | TCP 22, 6767 |
| EC2 워커 태그 | minipc LAN IPv4 | TCP 6443, UDP 8472 |
| minipc Tailscale 및 LAN IPv4, Pi LAN IPv4, EC2 워커 태그 | EC2 워커 태그 | UDP 8472 |
| EC2 워커 태그 | Pi LAN IPv4 | UDP 8472 |
| minipc Tailscale IPv4 | EC2 워커 태그 | TCP 10250 (kubelet) |

- TCP 2222 변경을 되돌릴 때는 적용 전 백업과 대조하여 전용 grant 한 개와 해당 2222 정책 테스트만 제거한다. 기존 grant와 테스트를 보존하고 정책 검증 후 기존 관리 SSH 접속을 확인한다.
- `hosts`는 정책 내부의 주소 별칭이며 MagicDNS나 SSH config 설정이 아니다.
- Windows가 VPN을 담당하며 WSL은 그 경로로 접속한다.
- 기존 LAN 주소를 유지하기 위해 minipc가 자기 LAN IPv4의 `/32` 경로를 광고하고 관리 화면에서 승인해야 한다. 현재 사용자는 해당 구성의 연결 성공을 보고했다.
- Flannel은 온프레미스 노드의 LAN 주소를 사용한다. Pi도 자기 LAN 주소 한 개를 /32로 광고하고 승인한다. EC2는 승인된 경로를 수락한다. UDP 규칙은 실제 VXLAN 출발지와 목적지 주소에 맞춘다.
- 일반 LAN으로 직접 전달되는 트래픽은 이 정책의 통제 대상이 아니다.
- 같은 사용자 계정의 새 기기라도 지정 출발지 주소가 아니면 이 규칙으로 접근할 수 없다. 기기 삭제·재등록 시 주소 매핑을 확인한다.
- Tailscale SSH 정책은 없으며 기존 OpenSSH 인증을 사용한다.
- TCP 6443 접근 허용은 Kubernetes 인증/RBAC를 우회하지 않는다.

## Pi에서 MiniPC Vault 접근

두 호스트 로그에서 Pi의 Tailscale IPv4에서 MiniPC의 Vault TCP 8200으로 향하는 패킷이 ACL에 의해 차단됐다는 운영 보고를 반영했다. 이 grant는 같은 Pi 주소를 사용하는 프로세스에도 적용된다. Vault TLS와 인증·인가, [Vault Secrets Operator의 MiniPC 고정 배치](../../kubernetes/vault-secrets/README.md)는 유지한다.

적용 전 현재 정책을 백업하고 두 별칭이 각 호스트의 Tailscale IPv4인지 대조한다. 기존 정책에 Pi 전용 grant 한 개와 관련 tests만 병합한다. 저장 전 전체 정책 테스트에서 TCP 8200 허용과 다른 포트·UDP·Pi LAN 및 워커 출발지 거부를 확인한다. 기존 규칙과 충돌하면 적용을 보류한다. 롤백 시 백업과 대조해 이번 grant와 관련 tests만 제거하고 전체 테스트를 다시 검증한다.

## Mesh에서 워커 CPU 지표 수집

[혼합 환경 실험](../validation/karpenter-cpu-autoscale.md)에서 Metrics Server가 워커 kubelet을 조회할 때 시간 초과가 발생했다. 기존 UDP 8472 규칙은 Flannel의 VXLAN용이다. 예제에 아래 항목을 별도로 추가했다. 2026-11-20 검증 범위에는 이 경로가 포함되지 않는다.

```json
{"src": ["minipc"], "dst": ["tag:k3s-worker"], "ip": ["tcp:10250"]}
```

- Metrics Server가 MiniPC에서 실행되고 워커로 가는 패킷의 출발지가 SNAT 등을 거쳐 MiniPC의 Tailscale IPv4가 되는 경우를 대상으로 한다. 같은 주소로 나가는 다른 Pod나 호스트 프로세스도 이 포트에 도달할 수 있다. kubelet의 TLS와 인증·인가는 유지한다.
- MiniPC LAN 주소나 Pod 주소가 보존되거나 Metrics Server가 Pi 등 다른 노드로 이동하면 이 규칙으로 연결을 보장하지 않는다. 수집 Pod의 배치와 실제 출발 주소부터 확인한다. 기존 VXLAN grant의 여러 출발지에 TCP 10250을 일괄 추가하거나 워커의 인터넷 인바운드를 열지 않는다.
- 저장소 루트에서 `python3 -B network/tailscale/test_policy.py`로 바이트코드 파일을 남기지 않고 예제의 워커 및 Pi Vault grant와 정책 테스트 구성을 검사한다. 모든 검사가 통과하면 `OK`가 표시된다. 이 검사는 실제 tailnet의 유효 권한을 평가하지 않는다.
- 기존 정책을 백업하고 주소 별칭을 확인한 뒤 해당 grant와 관련 [정책 테스트](https://tailscale.com/docs/reference/syntax/policy-file#tests)를 병합한다. 테스트에서 MiniPC의 TCP 10250 허용, 같은 포트의 UDP 거부, 다른 출발지의 TCP 거부를 확인한다. 기존 허용 규칙과 충돌하면 적용을 중단하고 범위를 검토한다.
- 승인된 워커 시험에서 `homelab` context의 `kube-system` Metrics Server 로그와 `karpenter-poc`의 PodMetrics를 대조한다. 워커와 MiniPC 양쪽 Ready Pod의 CPU 표본이 연속 갱신되는지 확인한다. API 프록시 성공이나 HPA 평균값만으로 판단하지 않는다.
- 되돌릴 때는 추가한 grant와 이에 의존하는 테스트만 이전 상태로 복구한다. 기존 SSH, K3s API, UDP 8472 권한과 경로 광고를 유지한다. 워커 지표가 누락된 동안 자동 축소에 의존하지 않는다.

## 구성 재현과 롤백

다음은 사용자가 실행할 운영 절차다. 이 문서 작성 과정에서 서버 변경을 실행하지 않았다.

1. Windows에는 공식 Tailscale 클라이언트를 설치하고 개인 계정으로 로그인한다. WSL에는 중복 설치하지 않는다. https://tailscale.com/download/windows
2. minipc OS에는 배포판에 맞는 공식 패키지를 설치한다. 설치 명령은 공식 안내를 확인한다. https://tailscale.com/download/linux
3. 기존 LAN SSH로 minipc에 접속하여 등록한다. 로그인 URL과 인증 정보는 저장소나 채팅에 남기지 않는다.

```bash
# minipc에서 실행
sudo tailscale up
tailscale status
tailscale ip -4
```

4. 기존 LAN IP로 SSH/API를 사용하기 위해 한 주소만 광고한다. placeholder는 실제 LAN IPv4로 치환한다. 이 명령은 기존 광고 경로 목록을 설정하므로 다른 경로가 있으면 함께 검토한다.

```bash
sudo tailscale set --advertise-routes=<MINIPC_LAN_IPV4>/32
```

5. 관리 화면의 minipc 기기에서 해당 subnet route를 승인한다. Windows의 route 수락 상태와 WSL 도달성을 확인한다. Windows는 일반적으로 subnet route를 기본 수락한다.
6. 아래 정책을 적용한다. 기존 LAN IP를 사용하므로 SSH config와 kubeconfig endpoint, API TLS SAN을 VPN 전용으로 변경하지 않는다. kubeconfig의 로딩 방식과 context는 기존 환경에 맞춘다.

이번 경로의 목적지는 router 자신인 minipc의 LAN 주소다. 다른 LAN 장치로 forwarding하는 일반 subnet router 구성과 구분하며, IP forwarding sysctl을 변경했다고 주장하지 않는다. 추후 다른 호스트로 확장할 때는 forwarding·SNAT·방화벽을 별도 검토한다.

문제 발생 시 minipc의 로컬 콘솔 또는 유지 중인 LAN SSH에서 다음을 사용할 수 있다.

```bash
# 현재 설계처럼 광고 경로가 이 한 개뿐인 경우 광고 해제
sudo tailscale set --advertise-routes=

# 필요할 때만 VPN 연결 해제 (VPN SSH 세션은 끊어짐)
sudo tailscale down
```

관리 화면의 route 승인도 함께 정리한다. VPN을 내리면 WSL의 VPN 경로는 사용할 수 없으며 로컬 LAN/콘솔로 복구한다. Tailscale 문제를 이유로 K3s DB를 복원하거나 UFW를 임의로 활성화하지 않는다. 다른 LAN과 주소가 겹칠 수 있으므로 `/32`의 구체성만으로 모든 경로 충돌이 해결된다고 가정하지 않는다.

## 로컬 파일 준비

실행 위치: 관리 클라이언트의 `homelab-infra` 저장소 루트.

```bash
cp network/tailscale/policy.hujson.example network/tailscale/policy.local.hujson
```

로컬 파일에서 다음 값을 치환한다.

| Placeholder | 값 확인 위치 |
| --- | --- |
| `<ADMIN_LAPTOP_TAILSCALE_IPV4>` | Windows PowerShell의 `tailscale ip -4` |
| `<MINIPC_TAILSCALE_IPV4>` | minipc의 `tailscale ip -4` |
| `<MINIPC_LAN_IPV4>` | 기존 SSH/API가 사용하는 minipc LAN 주소 |
| `<PI_TAILSCALE_IPV4>` | Pi의 `tailscale ip -4` |
| `<PI_LAN_IPV4>` | Pi의 기존 LAN 주소 |
| `<IPHONE_TAILSCALE_IPV4>`, `<IPAD_TAILSCALE_IPV4>` | 각 기기의 Tailscale IPv4 |

`policy.local.hujson`은 Git에서 제외한다. 토큰·키·OAuth secret을 정책에 넣지 않는다. 기존 문서의 과거 조사에 있는 LAN 주소까지 소급 익명화한 것은 아니다.

## 적용 및 검증

1. 현재 관리 화면 정책을 별도 로컬 파일로 백업한다. 다른 정책이 추가되었다면 무조건 전체 교체하지 않는다.
2. 치환한 파일을 Tailscale Access controls에 입력한다. 기존 전체 허용 grant가 남아 있지 않은지 확인한다.
3. 관리 화면의 구문·정책 tests 검증을 통과한 뒤 저장한다. tests는 실제 패킷 전송 검증이 아니다.
4. 기존 LAN 세션을 유지하고 새 SSH 세션으로 VPN IP와 LAN IP 접근을 각각 확인한다.
5. 기존 kubeconfig/context로 API 접근 및 노드 상태를 확인한다. 다른 클러스터 context에 명령하지 않는다.
6. 외부 네트워크에서도 기존 LAN 주소 기반 SSH/API를 확인한다. 집 LAN에서의 성공만으로 subnet routing을 증명하지 않는다.
7. 필요하면 열려 있는 서비스의 비허용 포트도 연결 차단을 검증한다. 서비스가 꺼진 포트의 실패만으로 정책의 차단 효과를 판정하지 않는다.

일반 ICMP ping은 허용하지 않았으므로 실패할 수 있다. SSH와 API는 TCP로, VXLAN은 EC2와 각 온프레미스 노드 사이의 Pod IP 직접 HTTP 및 경로 확인으로 검증한다. 문제가 생기면 관리 화면에서 이전 정책으로 되돌릴 수 있지만, 전체 허용 정책으로 복구하는 경우 넓은 권한도 함께 복구됨을 유의한다.

공식 참고: https://tailscale.com/docs/reference/syntax/policy-file
