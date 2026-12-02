# Argo CD 기반 Karpenter 최초 배포 계획

## 목표와 범위

`homelab-infra`의 검토된 설정을 중앙 Argo CD가 가져와 Karpenter CRD·RBAC·Deployment를 **첫 수동 Sync**로 설치한다. PR 머지와 배포는 별개이며, 이번 설치 완료 기준은 controller `replicas=0` 상태의 리소스 확인까지다.

controller AWS 인증·정상 기동, workers Application 등록, 테스트 Pod, 유료 EC2 생성은 [단일 워커 후속 계획](karpenter-single-cpu-local.md)의 범위다. Argo CD UI/OIDC 연결은 별도 변경으로 다루며, 첫 Sync를 위해 admin·anonymous 로그인을 임시 활성화하지 않는다.

## 현재 상태

- 2026-12-02 [설치 검증 기록](../validation/argocd-install.md): Argo CD `v3.6.4` / chart `10.20.4` 설치와 주요 구성요소 Ready를 확인했다. Application 등록·Git/OCI 접근·실제 Sync는 미검증이다. 이번 문서 정리에서 라이브 상태를 재조회하지 않았다.
- [Application](../../kubernetes/argocd/applications/karpenter.yaml)은 공식 chart `1.15.1` + Git values를 참조하며 Git revision은 placeholder다. [controller values](../../kubernetes/karpenter/controller-values.yaml)는 replicas=0, endpoint placeholder, AWS 인증 미설정 상태다.
- [로컬 검사](../../kubernetes/argocd/validate-local.py) 및 설치된 Argo CD CRD 대상 server dry-run을 통과했다. 이는 저장소 인증·reconciliation 성공을 의미하지 않는다.

## 설계 결정

- **소유권:** `ai-homelab`은 소개 인덱스, `homelab-infra`는 배포 선언의 원본이다. Argo CD 자체는 기존 Helm release가 소유하고 Karpenter는 Argo CD가 소유한다. Helmfile이나 동일 리소스의 중복 관리자는 추가하지 않는다.
- **chart 하나 사용:** 공식 Karpenter chart의 CRD/controller/RBAC를 함께 관리한다. 별도 CRD release는 만들지 않는다. multi-source의 Git 소스는 values 전용으로 사용하고 `path`를 넣지 않는다. 근거: [Argo CD 외부 Git values](https://argo-cd.readthedocs.io/en/stable/user-guide/multiple_sources/).
- **배포 경계:** 첫 등록은 controller Application만 한다. workers는 별도 Application이며 `tests/`와 로컬 검사 집합 `poc/`는 상시 동기화하지 않는다. Application 간 설치 순서가 자동 보장된다고 가정하지 않는다.
- **재현성과 중단:** chart 버전과 승인된 전체 Git commit SHA를 고정한다. 자동 Sync/prune/self-heal 및 cascading deletion finalizer는 선언하지 않는다. 이는 수동 삭제까지 막는 권한 통제가 아니므로 CRD 삭제·수동 prune을 정상 정리 수단으로 사용하지 않는다.
- **사설 관리:** K3s·Argo CD·Vault를 공개하지 않는다. repository는 outbound HTTPS로 접근한다. 초기 등록·Sync는 지정 kubeconfig/context의 승인된 Kubernetes 관리 경로로 수행할 수 있으므로 UI 인증을 우회하지 않는다. 사용하는 Sync 요청 방식과 예상 diff는 적용 직전에 확인한다.
- **권한:** [AppProject](../../kubernetes/argocd/projects/homelab-infra.yaml)는 두 저장소와 필요한 리소스 종류만 허용한다. chart의 DNS Role/RoleBinding 때문에 `kube-system`도 허용한다. CRD/ClusterRole 배포는 강한 권한이므로 프로젝트 쓰기는 인프라 운영자로 제한한다.

## 작업 계획

| 순서·선행 작업 | 결과물·변경 대상 | 지켜야 할 결정 | 완료·검증 기준 |
| --- | --- | --- | --- |
| 1. PR #16 리뷰·머지 | `kubernetes/argocd/`, controller values 및 설치 기록 | 스킬 PR #17과 분리된 배포 준비 변경. 이번 PR의 머지만으로 Sync하지 않음 | 로컬 검사 통과, 머지 commit과 해당 commit의 values 존재 확인 |
| 2. 1 이후, 저장소 접근 확인 | Argo CD의 Git/OCI repository 등록 설정 | OCI는 `public.ecr.aws/karpenter`, Helm/OCI 활성화. Git은 실제 homelab-infra URL. private이면 승인된 읽기 전용 인증 공급, 원문 출력·Git 저장 금지 | Argo CD에서 chart 1.15.1과 승인 commit의 values를 조회·렌더할 수 있음. 실패하면 Application Sync 중단 |
| 3. 1 이후, revision 고정 | `applications/karpenter.yaml`, `render-karpenter-application.py` | 전체 SHA 사용, worker 선언은 출력·등록하지 않음. 승인 SHA 반영은 후속 Git 변경으로 기록 | placeholder 없는 controller Application 생성, 원격 commit과 참조 파일 확인. renderer의 형식 검사만으로 머지를 판정하지 않음 |
| 4. 2·3 이후, 등록과 diff | AppProject와 controller Application | `homelab` context / `argocd` namespace 확인, 선언 디렉터리 전체 apply 금지 | repository 오류 없음, diff가 기대한 CRD/RBAC/서비스/replicas=0 Deployment만 포함. NodePool·테스트 Pod 없음 |
| 5. 4 이후, 최초 수동 Sync | `karpenter` Application과 생성 리소스 | prune 없이 동기화, 실패 시 재시도 전 원인·부분 적용 확인. CRD 일괄 삭제 금지 | Application이 승인 revision에 Synced, CRD Established, Deployment replicas=0, Karpenter Pod/NodeClaim 부재 |

**전체 완료:** Git/chart 출처와 실제 설치 리소스의 대응을 확인하고 결과를 검증 기록에 남긴다. 이 단계로 controller 정상 기동이나 EC2 가입 성공을 보고하지 않는다. 후속 구현은 위 작업별로 계획을 새로 만들지 않고 같은 계획을 갱신한다.

로컬 재검증은 저장소 루트에서 `python3 kubernetes/argocd/validate-local.py`와 `bash kubernetes/karpenter/check-local.sh`를 실행한다. 전자는 로컬 검사, 후자는 공개 chart/CRD 다운로드를 포함하며 운영 변경은 없다. Helm이 PATH에 없으면 `HELM_BIN`으로 절대 경로를 지정한다. 기대 결과는 PASS다.

## 미결정 사항과 진행 조건

- **저장소 인증:** 공개/비공개 여부와 Argo CD에서의 실제 접근을 작업 2에서 확인한다. 인증이 필요하면 승인된 공급 방식을 먼저 확정하며 관리자 토큰 공유로 우회하지 않는다.
- **첫 Sync 실행 경로:** UI 인증과 독립적인 Kubernetes 관리 경로의 권한·Sync 요청 형식을 확인한 뒤 실행한다. 지원·권한이 확인되지 않으면 설치를 멈추고 해당 접근 문제만 해결한다.
- **머지 SHA:** 아직 머지되지 않은 PR #16의 SHA를 추측하지 않는다. renderer는 실제 승인 SHA를 받은 후에만 사용한다. 스킬 PR #17의 SHA로 대신하지 않는다.
