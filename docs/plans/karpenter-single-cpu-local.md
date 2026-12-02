# K3s AWS Karpenter: 단일 CPU 워커 로컬 준비

## 범위와 현재 상태

`9ab18de`에서 분기한 `feat/karpenter-k3s-setup`의 로컬 구현이다. 대상은 EKS가 아닌 `homelab`, 사용자 보고 K3s `v1.36.5+k3s1`이다. 이번 작업에서 서버 버전을 재조회하지 않았다. 과거 세션 로그는 열람하지 않았다.

- 기존 EC2가 두 AWSCURRENT를 읽고 EC2/EBS를 정리한 결과는 [이전 검증](../validation/worker-bootstrap-lifecycle.md)의 범위다. Karpenter 가입/회수 성공으로 해석하지 않는다.
- notebook WSL의 `~/.kube/contexts/minipc-k3s.yaml`에서 `config get-contexts homelab`으로 context `homelab`, cluster `homelab-k3s`, namespace 미지정(기본 `default`)을 확인했다. kubeconfig 본문 출력/복사와 클러스터 API 호출은 하지 않았다.
- controller는 `karpenter`, 테스트 Pod는 `karpenter-poc` namespace를 명시한다. minipc 원격 접근이 필요하면 Paseo만 사용한다.
- 운영 IAM/클러스터 변경, 시크릿 조회/발행, EC2 생성은 하지 않았다. 과거 1대·60분·US$2 승인은 종료됐다.

## 구현한 파일

기준 위치: [`kubernetes/karpenter/`](../../kubernetes/karpenter/).

| 파일 | 내용과 한계 |
| --- | --- |
| `versions.json` | provider/core/chart/CRD 1.15.1, 소스 commit 및 관측한 OCI chart digest 고정. controller image digest, AMI, Tailscale 버전은 아직 미확정 |
| `controller-values.yaml` | non-EKS endpoint 명시 자리, 서울 리전, EKS/ARC 비활성, controller IMDS 비활성, replicas=0. 인증 정보 없음 |
| `workers/nodeclass.yaml` | Custom family, 기존 `homelab-k3s-worker-bootstrap` profile, IMDSv2 hop 1, 암호화 gp3 8GiB/DeleteOnTermination. AMI/subnet/SG는 의도적으로 미해결 ID |
| `workers/nodepool.yaml` | 전용 workload taint, amd64/Linux/서울/on-demand/t3.small만 허용. 기본 cpu=0/memory=0Gi, disruption budget=0으로 생성/자발적 교체 차단 |
| `tests/pod.yaml` | 기본 scheduler의 단일 pause Pod. 전용 pool selector/taint toleration만 사용, unregistered taint는 toleration하지 않음 |
| `render-agent-config.py` | 비밀이 아닌 메타데이터로 AWS providerID와 최초 등록 taint, tailscale0/node-ip, max-pods=110 렌더. 토큰 없는 부분 설정이며 가입 프로그램이 아님 |
| `check-local.sh`, `validate-local.py` | 공개 upstream 조회, Helm/Kustomize 렌더, CRD 구조 검사, 안전 기본값과 agent 메타데이터 양성/음성 테스트 |

“단일 CPU 워커”는 GPU 없는 워커 1대를 의미한다. 후보 `t3.small`은 2 vCPU/2GiB다. 실제 가격·가용성·DaemonSet 자원과 맞는지는 라이브 전 확인한다. NodePool cpu=2/memory=2Gi로 열어도 eventual consistency 때문에 엄격한 1대 한도가 되지는 않는다. Pod 하나, controller replica 하나와 별도 외부 감시/중단 수단이 함께 필요하다.

## 아직 구현하지 않은 가입/인증 gate

현재 userData의 `/usr/local/libexec/homelab-worker-bootstrap`은 **AMI에 구현해야 하는 계약일 뿐 실제 제공 파일이 아니다.** 존재하지 않으면 실패한다. 일반 AL2023 AMI를 지정하는 것만으로 작동하지 않는다. 렌더 성공은 실행 가능한 bootstrap 완성을 뜻하지 않는다.

라이브 전 별도 구현/리뷰 사항:

1. 승인된 immutable AMI, K3s `v1.36.5+k3s1` 바이너리와 checksum, Tailscale 고정 버전 및 의존성. IMDSv2에서 instance-id/AZ를 얻고 Tailscale 가입 후 IP를 얻는다. 비밀 없는 agent 설정을 실제 기동 경로에 연결한다.
2. 기존 profile로 서울의 두 Secrets Manager AWSCURRENT를 읽고, OAuth로 **해당 EC2만의** `reusable=false`, `ephemeral=true`, `tag:k3s-worker` 가입 키를 발급한다. 키를 미리 공유하거나 AWS에 발행하지 않는다.
3. 원문 시크릿을 로그/디스크/인자/userData에 싣지 않는 메모리 전달 경로를 구현·검증한다. 일반 `tailscale up --auth-key=<원문>`이나 `k3s --token <원문>`은 사용하지 않는다. 프로세스 실패/예외/직렬 콘솔에도 본문이 나오지 않아야 한다. 이를 충족하는 Tailscale LocalAPI 및 K3s 기동 연결 방식은 아직 미구현이다.
4. 워커 전용 토큰임을 발행 절차로 보장한다. 서버 토큰 대체 금지. K3s private endpoint의 CA/SAN 검증을 유지하고 Vault/K3s를 공개하지 않는다. TLS 우회 금지. 노출됐던 OAuth는 라이브 전 폐기·교체하고 승인된 별도 발행 절차로 AWSCURRENT를 갱신할 것을 권고한다.
5. controller는 워커 profile/OAuth/가입 토큰을 쓰지 않는다. 온프레미스 AWS SDK 인증의 최초 신원과 단기 credential 공급·갱신 수단, 별도 provisioning role을 결정해야 한다. IRSA/Pod Identity를 전제하지 않는다. `PassRole`은 기존 워커 role에 한정하고 새 profile 관리 권한이 정말 필요한지 upstream 정책과 대조한다. IAM 정책/인증 배포는 이번 범위에 없다.
6. Node Ready뿐 아니라 NodeClaim Registered/Initialized, providerID의 최초 값과 CCM reconciliation 이후 보존, unregistered taint 제거를 확인한다. 기존 노드 CCM을 전역 비활성화하지 않는다.
7. EC2/EBS 외에 Tailscale device ID 기록·삭제 주체가 필요하다. ephemeral 자동 만료나 정상 종료 시 logout만 믿지 않는다. 현재 read-only Tailscale 도구와 auth_keys 전용 OAuth는 강제 기기 삭제 수단이 아니다. 별도로 승인된 관리 경로를 준비한다.

## 로컬 검증 재현

저장소 루트에서 실행한다. 사전 도구는 `kubectl`, Helm 3, Python 3 + PyYAML/jsonschema다. 공개 upstream만 다운로드하며 kubeconfig/API/AWS 자격 증명을 사용하지 않는다. 다운로드와 렌더 결과는 임시 디렉터리에만 두고 삭제한다.

```bash
bash kubernetes/karpenter/check-local.sh
# Helm 경로가 다르면 HELM_BIN=/absolute/path/to/helm 지정
```

옵션 `--version 1.15.1`로 OCI chart를 고정하고 `--kube-version 1.36.5`로 로컬 Helm capabilities를 지정한다. 후자는 실제 서버 버전 조회가 아니다. CRD는 고정 provider commit에서 읽는다. OCI chart digest는 `versions.json`과 대조한다.

실행 결과:

- Helm 3.17.3으로 controller 렌더 성공, 이미지 `public.ecr.aws/karpenter/controller:1.15.1`, replicas=0 확인.
- Kustomize로 Namespace 2개, EC2NodeClass, NodePool, Pod 렌더 성공.
- upstream v1 CRD의 JSON Schema 구조 검사 성공. CEL/admission/Kubernetes API 유효성 전체 검증은 **아님**.
- providerID/taint 렌더 양성 1개, instance-id/AZ/IP/HTTP/credential 포함 URL 거부 음성 5개 성공.
- userData `bash -n` 통과. 실제 entrypoint/시크릿 소비/가입을 실행하지 않음.
- 첫 검사에서 Helm이 false 설정을 환경변수로 생략함을 발견해 `EKS_CONTROL_PLANE=false`, `ENABLE_ZONAL_SHIFT=false`를 env에도 명시한 뒤 재검증했다.

## 다음 라이브 승인 제안 — 아직 승인/실행 아님

모든 미구현 gate가 해결된 뒤 실제 서울 가격과 기존 네트워크 과금 경로를 확인하고 다음 조건으로 **새 승인**을 요청한다.

- 범위: 기존 서울 VPC/subnet/SG/profile 사용, on-demand `t3.small` 최대 동시 1대, gp3 8GiB 1개. 신규 NAT Gateway/VPC endpoint/EIP 등 생성 금지. T3 credit mode와 추가 과금 위험도 확인한다.
- 제안 상한: 최대 45분, 총 US$2. 실제 단가 검토 전 실행 승인 요청으로 확정하지 않는다. AWS 청구 지연 때문에 US$2를 실시간 기술적 hard cap으로 보장하지 않는다.
- 중단: 최초 생성 후 10분 안에 Registered/Initialized/Ready/Pod Running 미달, 2번째 생성 시도, 반복 교체, 인증/TLS 실패 또는 시크릿 로그 노출이면 즉시 실험 중단. 35분부터 회수, 45분 전에 외부 독립 타이머로 남은 실행 EC2 종료.
- 중단 순서: 테스트 Pod 제거 → NodePool 한도를 0으로 차단 → 재시도/추가 NodeClaim 감시 → 해당 NodeClaim의 정상 삭제. controller/IAM은 종료 완료까지 유지한다. `disruption.budgets=0` 때문에 수요 제거만으로 자동 회수되지 않으며 최초 PoC는 명시적 NodeClaim 삭제를 사용한다.
- fallback: 정상 삭제가 지연되면 승인된 실행 태그·instance ID를 대조한 외부 종료 절차를 사용한다. finalizer를 무조건 제거하지 않는다. 이전 읽기 테스트 전용 종료 스크립트는 태그가 다르므로 재사용하지 않는다.
- 정리 완료: EC2 `terminated`, 사전 기록 EBS ID 삭제, NodeClaim/Node 삭제, Tailscale device ID 삭제/부재, K3s node-password Secret·ENI·launch template 등 잔존 자원 및 외부 타이머 확인. Tailscale 잔존은 완료가 아니다.
- 성공: 단일 NodeClaim Registered/Initialized, Node Ready와 providerID, 테스트 Pod 배치, 기존 노드와 DNS/Pod 양방향 통신, EC2/EBS/Tailscale 회수 증거까지 확보. **이후에만** 동시 증설을 별도 승인한다.
