# K3s 단일 CPU 워커 설계·작업 계획

## 목표와 범위

Karpenter가 서울 EC2 워커 1대를 생성하고, Tailscale/K3s 가입 → 테스트 Pod 배치·통신 → EC2/EBS/Tailscale 회수까지 완료하는 생명주기를 검증한다. EKS 전환, GPU, 동시 증설, 새 NAT Gateway/VPC endpoint/EIP 생성은 제외한다.

[실환경 검증 기록](../validation/karpenter-cpu-worker.md)에 2026-12-31 단일 워커 시험 결과를 정리했다. 아래는 시험 전 계획과 재실행 조건이다. 임시 AMI와 권한은 회수했으며 재실행에는 별도 승인이 필요하다.

## 시험 전 상태

- 2026-12-31 homelab의 두 노드는 K3s v1.36.5+k3s1 Ready였다. karpenter 네임스페이스에 컨트롤러 한 개가 Ready였고 NodePool, EC2NodeClass, NodeClaim은 없었다. 테스트 네임스페이스 karpenter-poc은 미생성 상태였다.
- [기존 EC2 검증](../validation/worker-bootstrap-lifecycle.md)은 기존 worker profile로 두 AWSCURRENT 읽기와 EC2/EBS 정리까지다. Karpenter 등록·가입·회수의 증거는 아니다.
- [저장된 구성](../../kubernetes/karpenter/)의 NodePool은 cpu=0/memory=0Gi이고 자발적 회수 예산도 0이다. AMI·subnet·SG는 미확정이다. [이미지 준비](../../kubernetes/karpenter/image/README.md), [워커 가입 도구](../../kubernetes/karpenter/bootstrap/README.md)와 [회수 감시 도구](../../kubernetes/karpenter/guard/README.md)는 별도 설치가 필요하다.
- 기존 로컬 검사에서 Helm/Kustomize 렌더, CRD 구조 검사, 메타데이터 양성 1·음성 5, userData 셸 구문을 확인했다. CEL/admission·IAM·실제 bootstrap은 검증하지 않았다. 재현은 저장소 루트의 `bash kubernetes/karpenter/check-local.sh`이며 필요 시 `HELM_BIN`을 지정한다. 공개 upstream 다운로드만 수행하고 PASS를 기대한다.
- PR #16에서 제외한 별도 bootstrap/IAM 초안은 통합 기준이 아니다. 특히 시크릿 파일 저장 방식은 사용자 제약과 충돌하므로 그대로 채택하지 않는다.

## 설계 결정

- **버전 구분** — [고정 버전](../../kubernetes/karpenter/versions.json)의 차트·CRD 검사는 1.15.1 기준이고 실행 이미지는 1.15.5-ra1이다. 실제 IAM 요청과 부팅은 실행 버전을 기준으로 검토한다.
- **권한 분리:** controller provisioning 신원·권한은 워커와 분리한다. Custom EC2NodeClass는 기존 `homelab-k3s-worker-bootstrap` instanceProfile을 사용한다. controller가 worker OAuth/가입 토큰을 읽게 하지 않고, 온프레미스 인증에 IRSA/Pod Identity를 전제하지 않는다.
- **가입 계약:** EC2별 `reusable=false`, `ephemeral=true`, `tag:k3s-worker` 키와 워커 전용 K3s 토큰만 사용한다. providerID는 `aws:///<AZ>/<instance-id>`, 최초 등록 taint는 `karpenter.sh/unregistered:NoExecute`다. 기존 CCM은 전역 비활성화하지 않는다. NodeClass와 실제 kubelet의 maxPods 등 자원 설정을 일치시킨다.
- **비밀과 연결** — 원본 OAuth와 가입 토큰은 파일·인자·로그·userData에 남기지 않는다. 워커가 생성한 런타임 자격 파일만 swap 없는 tmpfs에 한정한다. Vault와 K3s의 TLS 검증을 유지한다. 노출 기록이 있는 OAuth의 폐기·교체를 권고한다. 이번 시험에서 운영자는 기존 값을 유지하기로 했다. 발급 범위와 태그를 확인하고 원본은 변경하지 않는다.
- **한 대부터 검증:** 후보는 GPU 없는 `t3.small`(2 vCPU/2GiB), on-demand, 암호화 gp3 8GiB/DeleteOnTermination이다. CPU 한도 2로 열어도 eventual consistency 때문에 엄격한 1대 상한은 아니다. 추가 생성 감시와 외부 중단 수단 없이는 열지 않는다.
- **회수 책임:** 첫 실험은 budget=0을 유지하고 명시적 NodeClaim 삭제로 Karpenter 종료 경로를 확인한다. Pod 제거만으로 자동 consolidation이 된다고 가정하지 않는다. 외부 종료 스크립트는 정상 회수의 대체 증거가 아니라 실패 대비 수단이다. Tailscale 삭제는 별도 책임이며 ephemeral 자동 만료만으로 완료 판정하지 않는다.

## 작업 계획

현재 PR #16은 잠긴 구성과 로컬 검사를 제공한다. 아래 A/B는 독립적으로 리뷰할 수 있는 후속 구현 단위이며, C는 양쪽이 준비된 후의 단일 통합 실험이다. 각 단위의 계획 변경·구현·테스트는 같은 PR로 관리하고 작업별 하위 plan은 만들지 않는다.

| 순서·선행 작업 | 결과물·변경 대상 | 지켜야 할 결정 | 완료·검증 기준 |
| --- | --- | --- | --- |
| A1. 인증 설계 | controller 인증 공급·갱신 경로 및 IAM 초안, `controller-values.yaml` | 최초 신원·실험 중 credential 수명·회수 권한을 정함. worker role 재사용 금지, PassRole 범위는 기존 worker role로 제한하는 방향 검토 | upstream 요구 권한과 대조, 비밀 없는 렌더·정책 검토 통과. 미확정이면 replicas=0 유지 |
| A2. A1과 최초 배포 이후 | 승인된 IAM/auth 적용과 controller 기동 | endpoint/CA와 AWS 계정·서울 리전 확인, 노드 생성 한도 0 유지 | controller 정상 기동·인증 확인, NodeClaim 생성 없음. 실패 시 worker 단계로 진행하지 않음 |
| B1. 가입 경로 선행 실험 | 메모리 기반 시크릿 전달·Tailscale 가입·K3s 기동 설계와 로컬 mock | 실제 비밀 대신 합성 입력 사용. argv/userData/로그/파일로 원문이 새지 않음. 재시작·실패 처리 포함 | 버전별 API/기동 방식 확인, 성공·실패 경로 검증. 불가능하면 제약 변경을 임의 결정하지 않고 실험 중단·대안 논의 |
| B2. B1 이후 | bootstrap entrypoint와 AMI 입력, `workers/nodeclass.yaml`, agent 설정 | 버전/checksum, IMDSv2 hop 1, instance-id/AZ, tailscale0/IP, providerID·taint·kubelet 자원 일치 | 로컬 bootstrap 테스트·렌더 통과. AMI ID·root device·의존성과 기존 egress 확인. 유료 이미지 빌드가 필요하면 별도 승인 |
| B3. B2와 병행 가능한 회수 준비 | 실행 ID 기반 외부 감시·종료 스크립트 및 Tailscale 삭제 경로 | AWS 계정/리전/실행 태그와 EC2/EBS/device ID를 대조. 기존 읽기 테스트 전용 종료 스크립트는 그대로 재사용하지 않음 | mock에서 무관한 자원 제외, 타이머·관리 credential 수명 검토, Tailscale 삭제 권한/담당자 확정. 미준비면 launch 금지 |
| C1. A2/B2/B3 이후 | 단일 실험 입력과 NodeClass/NodePool 적용 | 실제 CNI·API SAN/CA·DNS/egress·minipc/pi 경로 확인. 비용/시간 승인 후에만 한도 변경과 테스트 Pod 적용 | profile/AMI/subnet/SG와 NodeClass Ready 확인. 생성 관찰·외부 타이머 준비 후 단일 NodeClaim만 추적 |
| C2. C1 이후 | `tests/pod.yaml`과 승인된 통신 진단, 검증 기록 | 기본 scheduler, 전용 selector/taint. 기존 노드 변경 없이 검증 | NodeClaim Launched/Registered/Initialized, Node Ready, providerID 일치·CCM 이후 보존, 등록 taint 제거, Pod Running 및 DNS/양방향 Pod 통신 |
| C3. 성공 또는 중단 조건 도달 | 수요 제거·한도 0·해당 NodeClaim 삭제 및 외부 잔존 정리 | 정상 회수까지 controller/IAM 유지. 지연 시 승인된 외부 종료 사용, finalizer 무조건 제거 금지 | Node/NodeClaim 삭제, EC2 terminated, 기록 EBS ID 삭제, Tailscale device 부재, node-password Secret/ENI/launch template 잔존과 타이머 확인 |

**전체 완료:** C2의 가입·통신과 C3의 회수 증거를 같은 실행 ID로 연결한다. pause Pod Running만으로 통신 성공을 보고하지 않는다. 외부 강제 종료로만 정리했다면 정상 Karpenter 회수 성공이 아니다. 단일 생명주기 통과 이후에만 동시 증설을 별도로 논의한다.

## 재실행 조건

- **A1** — [컨트롤러 인증 검증](../validation/karpenter-controller-roles-anywhere.md)은 조회 범위다. [시험용 정책](../../terraform/aws/cpu_worker.tf)은 기본 비활성이다. 실행 태그를 강제하며 RunInstances에는 인스턴스 유형과 프로필을 필수로 요구한다. CreateFleet과 TerminateInstances에서는 두 조건 키가 있는 경우에 값을 대조한다.
- **B1** — 로컬 합성 입력 검사와 실제 AMI에서의 계정·인증·파일 쓰기 검사를 구분한다. 단일 실행에서 가입과 회수까지 연결하기 전에는 자동 확장 완료로 판정하지 않는다.
- **B2/B3:** immutable AMI·Tailscale 버전·네트워크 ID·image digest, 강제 Tailscale 삭제 경로를 확정해야 한다. 현재 read-only 도구와 auth_keys 전용 OAuth만으로 강제 기기 삭제가 가능하다고 가정하지 않는다.
- **C1** — 단일 워커 시험은 서울 t3.small 한 대 목표, gp3 8GiB, 45분 이내, 총 US$2 기준이다. 운영 시점마다 적용 가능한 승인을 확인한다. 별도 AMI 빌더와 스냅샷은 이 범위에 포함되지 않는다. 수량과 청구액의 하드캡은 보장되지 않는다.
- **C2/C3 중단 초안:** 10분 내 초기화/Ready/Pod Running 미달, 두 번째 생성 시도, 반복 교체, 인증/TLS 실패, 비밀 노출이면 수요 제거·한도 0·회수를 시작한다. 35분부터 정리하고 45분 전에 외부 타이머로 잔존 EC2를 종료하는 기준을 새 승인에 포함한다. 엄격한 1대 상한이 필수인데 강제 수단이 없다면 실행하지 않는다.

이 문서 정리는 위 미결정 사항의 해결이나 운영 변경 승인이 아니다. notebook WSL의 지정 kubeconfig/context를 사용하고, minipc 호스트 접근이 필요하면 Paseo만 사용한다.

## 단일 실행 전 대조할 항목

1. 2026-12-31 서울 계정의 자체 AMI는 0개였다. 신뢰할 이미지에 가입 도구, 휘발성 마운트와 바이너리를 준비하고 스냅샷 ID와 루트 장치, 암호화, 서브넷, 보안 그룹, 공인 IPv4와 egress를 대조한다. 기존 워커 가입용 OAuth와 독립된 기기 관리 권한을 사용한다. 워커 태그와 장치 이름, ID를 함께 대조한다.
2. 컨트롤러의 [NodeClass 검사](https://github.com/aws/karpenter-provider-aws/blob/v1.15.5/pkg/controllers/nodeclass/validation.go#L285-L292)는 라벨이 없는 가상 NodeClaim을 만든다. [태그 생성](https://github.com/aws/karpenter-provider-aws/blob/v1.15.5/pkg/utils/utils.go#L115-L121)에서 풀 값이 비므로, 정확한 풀 태그를 요구하는 시험용 정책과 충돌할 수 있다. 시험 정책은 HomelabPool=homelab-cpu-poc를 별도로 강제하고 공급자 풀 태그에만 같은 이름 또는 명시적 빈 값을 허용한다. 누락과 타 풀은 거부한다. IAM은 빈 값의 실제 요청도 허용하므로 [닫힌 렌더](../../kubernetes/karpenter/trial/README.md)에서 시작하고 다른 풀과 수요가 있는 동안 실행하지 않는다. 컨트롤러 전체 검사 설정은 유지한다. Kubernetes 서버 dry-run만으로 EC2 권한이 검증되지 않는다.
3. 승인된 한 실행에서만 IAM 입력 run과 EC2NodeClass의 HomelabRun 태그, 감시 도구의 RUN을 일치시킨다. IAM 생성 권한은 시작 후 10분, 회수 권한은 45분까지다. 독립 타이머와 관리 자격의 잔여 시간을 먼저 확인한다. 외부 회수 도구는 단발 실행이므로 초과 시간에 자동으로 실행된다고 가정하지 않는다.
4. NodeClass Ready, 권한과 태그 대조 전에는 풀을 열지 않는다. 실패 시 수요 제거와 한도 0 복구를 먼저 한다. C3 잔여 검사를 마친 뒤 cpu_worker를 null로 돌리고 기존 컨트롤러 CA와 로컬 state를 유지한 계획에서 시험용 인라인 정책 하나만 삭제되는지 확인한다.
