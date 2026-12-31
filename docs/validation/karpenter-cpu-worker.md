# Karpenter 단일 CPU 워커 실환경 검증

2026-12-31 서울 리전과 homelab K3s에서 [단일 워커 계획](../plans/karpenter-single-cpu-local.md)을 시험했다. 기존 컨트롤러의 차트는 1.15.1, 이미지는 1.15.5-ra1이었다. 후보 커밋은 `6cb06c7`이다.

## 실행 조건

- 별도 빌더에서 비공개 Ubuntu 워커 AMI를 만들었다. 각 시험은 온디맨드 t3.small 한 대와 암호화된 gp3 8 GiB를 대상으로 순차 진행했다.
- [시험용 IAM](../../terraform/aws/cpu_worker.tf)의 실행별 생성 권한은 10분, 회수 권한은 45분으로 설정했다. NodePool 한도를 0에서 시작하고 NodeClass 검증 후 시험 Pod를 제출해 CPU 2개와 메모리 2 GiB까지 열었다. 외부 감시는 로컬 타이머에서 SDK 어댑터로 실행했다.
- 첫 워커는 Ready였지만 UID 65534인 Pod가 StartError로 실패했다. Pod 삭제 시 시험 스크립트가 회수를 시작했다. 재시험에서는 자격 경로의 0700을 검사하고 K3s 실행 직전에 umask를 0022로 바꿨다. 기존 AMI의 가입 코드와 교체할 코드를 모두 SHA-256으로 확인한 뒤 부팅 중 교체했다.

## 재시험 결과

| 한국 시각 | 관찰 |
| --- | --- |
| 20:17:08 | 시험 Pod 제출 후 기존 노드에 배치할 수 없어 Pending |
| 20:17:26 | 서울에서 EC2 한 대 running, NodeClaim Launched 및 providerID 일치 |
| 20:19:01 | NodeClaim Registered·Initialized, Node Ready, 같은 노드의 Pod Running·Ready. 제출에서 관찰까지 약 113초 |
| 20:19:09~11 | 클러스터 DNS로 Kubernetes 서비스 주소를 조회하고 EC2와 MiniPC의 각 Pod에서 상대 Pod의 8080 포트로 요청해 예상 본문 확인 |
| 20:19:15 이후 | 수요 제거와 명시적 NodeClaim 삭제 후 Karpenter가 EC2 종료. 외부 감시기의 강제 종료 요청은 없었음 |

초기 Flannel 설정 파일이 준비되기 전에 Pod 네트워크 생성이 실패했다. kubelet 재시도 후 별도 개입 없이 실행됐다. 단일 측정값으로 가입 지연의 상한을 추정할 수 없다.

## 정리와 적용 범위

시험 워커 두 대와 빌더의 종료, 볼륨·ENI·시작 템플릿·임시 AMI·스냅샷 부재를 확인했다. 워커의 Tailscale 기기와 K3s 노드 암호 Secret도 남지 않았다. 시험용 Kubernetes 리소스와 IAM 정책을 제거하고 기존 컨트롤러는 유지했다.

기존 워커 가입용 OAuth는 교체하지 않았다. 과거 노출 위험은 남아 있다. 운영 전 별도 검토가 필요하다. 영구 워커 이미지, Chit 배포, HPA 부하 연동, 다중 워커, 유휴 노드 자동 회수, GPU는 검증 범위 밖이다.
