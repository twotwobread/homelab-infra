# Homelab Infra

AI Homelab의 온프레미스 K3s 클러스터와 AWS 연동을 관리하는 저장소입니다. 인프라 설정과 배포·점검·복구 절차를 다룹니다. 스케줄링 연구와 Operator 구현은 각각 별도 저장소에서 관리합니다.

[관측 기반 설계](docs/plans/observability.md)는 Chit 부하 시험 전에 확인할 메트릭·경보 검증 기준과 Neon 지연 분석을 위해 Tempo를 선택한 근거를 설명합니다.
[관측 스택 운영](kubernetes/observability/README.md)에서 Argo CD 최초 동기화와 Grafana 접근, 복구 절차를 확인할 수 있습니다.

## 컨트롤러가 AWS에 접근하는 방식

1. [Argo CD Application](kubernetes/argocd/applications/karpenter.yaml)이 `develop`의 [Helm 설정](kubernetes/karpenter/controller-values.yaml)을 추적합니다. 컨트롤러 한 개를 MiniPC에 배치하며 고정된 이미지를 노드에 미리 적재해야 합니다.
2. cert-manager가 [Vault PKI](terraform/vault/controller.tf)를 통해 컨트롤러 인증서를 발급·갱신합니다. 컨트롤러는 인증서와 개인키를 읽기 전용 볼륨에서 읽습니다.
3. AWS 서명 도구가 IAM Roles Anywhere에서 15분짜리 세션을 발급받습니다. [컨트롤러 IAM 정책](terraform/aws/controller.tf)은 서울 리전의 EC2 조회만 허용합니다.

2026년 12월 31일 [실환경 검증](docs/validation/karpenter-controller-roles-anywhere.md)에서 동일 Pod가 첫 세션 만료 후 새 세션으로 EC2를 조회했습니다. 이 검증은 워커 자동 증설을 포함하지 않습니다. 워커 배포는 별도 절차이며 비용과 회수 조건을 먼저 확인해야 합니다.

## 운영 변경 전 점검

- [컨트롤러 인증 운영 절차](kubernetes/karpenter/identity/README.md)에서 이미지 준비, 인증서 발급, 갱신 실패 시 복구 순서를 확인하세요. `develop`의 컨트롤러 설정 변경은 자동 배포로 이어집니다.
- [Terraform](terraform/)은 Vault와 AWS 상태를 분리합니다. 실제 적용 전 기존 상태 파일의 위치와 관리 대상을 확인하세요. 상태 파일과 인증 정보는 저장소 밖에 보관합니다.
- Terraform 1.14.x가 있다면 새 작업 공간의 저장소 루트에서 `bash terraform/check-local.sh`로 포맷, 구성, 모의 시험을 확인할 수 있습니다. 첫 실행에는 Provider 다운로드가 필요합니다. 운영 backend를 초기화하지 않으며 두 구성의 검사를 모두 통과하면 종료 코드 0을 반환합니다.

기여할 때는 [작업 흐름](.harness/workflow.md)과 [문서 관리 규칙](.harness/documentation.md)을 참고하세요.

[단일 CPU 워커 시험](docs/plans/karpenter-single-cpu-local.md)은 가입·회수 도구와 제한된 시험용 IAM 정책을 포함합니다. 기본 구성은 EC2 생성을 차단합니다. [실환경 검증 기록](docs/validation/karpenter-cpu-worker.md)에서 Pod 수요에 따른 생성과 가입, 양방향 통신 및 회수 결과를 확인할 수 있습니다.

[CPU 자동 증설 실험 절차](kubernetes/karpenter/autoscale/README.md)와 [실험 결과](docs/validation/karpenter-cpu-autoscale.md)에서 부하에 따른 HPA 1→2→1 조절과 EC2 가입·자발적 회수 결과를 확인할 수 있습니다. [Mesh 네트워크 결정](docs/decisions/mesh-worker-metrics.md)에 따라 MiniPC에서 워커의 kubelet 지표를 수집합니다. 서비스 풀은 비활성 설계로 유지합니다.

## Chit 운영 DB 준비

[MiniPC 호스트 PostgreSQL 16](hosts/minipc/chit-postgres/HOST.md)과 [R2 백업 및 복원](hosts/minipc/chit-postgres/R2.md)은 첫 배포 전 준비 절차다. 실서버 적용과 복원 검증은 별도로 기록한다.
