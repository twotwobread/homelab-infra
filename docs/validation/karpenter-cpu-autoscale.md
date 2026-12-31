# CPU 부하로 EC2를 증설한 실험

2026-12-31 ~ 2027-01-01 KST · K3s v1.36.5+k3s1 · 서울 온디맨드 · [실험 절차](../../kubernetes/karpenter/autoscale/README.md)

**증설과 가입은 성공했다. 클라우드 자동 축소와 빈 노드 자동 회수는 확인하지 못했다.** 부하가 끝난 뒤 워커 CPU 지표가 빠진 상태에서 관측 명령까지 시간 초과로 끝나 안전 정리 절차가 실행됐다. 서비스 풀은 닫아 둔다.

| 범위 | 확인 결과 |
| --- | --- |
| P0 단일 워커 | [이전 시험](karpenter-cpu-worker.md) 도구와 IAM 정책을 #29로 병합하고 컨트롤러 동기화 확인 |
| P1 임시 이미지 | 같은 빌더를 재기동해 검증 후 캡처. 워커 가입에 사용한 뒤 AMI와 스냅샷 삭제 |
| P2 HPA와 EC2 증설 | CPU 부하로 두 번째 Pod가 배치를 기다리자 NodeClaim 한 개 생성. EC2와 MiniPC 사이 HTTP 양방향 성공 |
| P3 축소와 회수 | 집에서만 2→1 확인. 혼합 환경은 중도 정리. WhenEmpty에 의한 삭제 여부 판정 보류 |
| P4 서비스 구성 | [별도 서비스 풀](../../kubernetes/karpenter/autoscale/SERVING.md)의 두 CR은 서버 dry-run 통과. 생성 한도 0, 실제 적용 생략 |
| P5 관측과 비용 | HPA·배치·Claim 시계열, 경고와 비용 추정 도구 검증. 부분 지표 누락 경고 추가 |

## 이미지 준비

- 빌더 한 대와 워커 한 대만 사용했다. 각각 t3.small, 암호화 gp3 8 GiB, 공인 IPv4다. 추가 워커, GPU, Chit 배포는 실행하지 않았다.
- 23:30:08 빌더 시작. 첫 부팅 후 종료가 빨라 정지 상태에서 EC2 콘솔의 성공 표식을 확보하지 못했다. 캡처를 중단하고 같은 인스턴스를 다시 기동했다.
- 최초 매니페스트의 실행 파일 4개와 저장소의 가입 도구·유닛 해시를 대조했다. 가입 흔적과 호스트 키, cloud-init 상태를 점검하고 정리한 뒤 성공 표식을 확보했다. 23:36경 이미지 생성을 요청하고 빌더를 종료했다.
- 실제 빌드는 #29 기반 도구와 일회성 복구 절차로 진행했다. [새 빌드 도구](../../kubernetes/karpenter/image/BUILDER.md)는 표식 출력 후 90초를 기다린다. 이 도구의 전체 실행은 모의 시험 범위다. 새 빌더로 다시 실행하지 않았다.

## 혼합 환경 실험

후보 bf46d85. MiniPC와 ARM 노드가 있는 클러스터에서 Linux amd64만 허용했다. 같은 호스트에 복제본 두 개를 둘 수 없도록 설정했다. MiniPC 자원이 실제로 소진되기 전에 배치 대기를 재현했다. HPA 목표는 요청량 100m의 60%, 상한은 두 Pod다.

| KST | 관측 |
| --- | --- |
| 23:47:15 | MiniPC 한 개 Ready, CPU 1%, Claim 0개 |
| 23:51:19 | k6 시작. 원본 Pod에 포트 포워딩, 4 VU로 5분간 요청 |
| 23:51:46 | HPA SuccessfulRescale 1→2. 두 번째 Pod 배치 실패. 직후 CPU 336% 표본 |
| 23:51:47 ~ 49 | Karpenter가 NodeClaim 생성 후 인스턴스 시작. 23:51:55 한도를 0으로 복원 |
| 23:53:28 ~ 29 | NodeClaim 등록·초기화. 노드와 Claim의 providerID 일치 |
| 23:53:49 | 두 번째 Pod Ready. HPA 이벤트부터 123초, 부하 시작부터 약 150초 |
| 23:54경 | 양방향 HTTP 응답 본문 일치. Service의 Ready 엔드포인트 2개 |
| 23:56:19경 | k6 요청 종료. 응답 검증 3,334/3,334, 실패 0, 평균 11.10 req/s, p95 629.6 ms |
| 23:57:25경 | 별도 실험 진행 스크립트의 HPA 조회가 24초 제한을 넘겨 안전 정리 진입 |
| 23:58:04 | 독립 관측에서 CPU 1%, 원하는 복제본 2개. 이후 HPA와 Deployment 삭제 |
| 23:59:05 ~ 39 | 안전 정리 코드가 Claim 삭제 요청. 컨트롤러가 노드와 Claim 삭제 |

원본 Pod에만 부하를 보냈다. 처리량 향상, Service 트래픽 분산, 실제 서비스의 지연 분포를 측정한 실험은 아니다. 초기 Flannel subnet.env 준비 전 네트워크 생성 실패와 readiness 연결 거부는 재시도 후 해소됐다.

## CPU가 1%인데 복제본이 두 개였던 이유

- Metrics Server가 워커 InternalIP의 TCP 10250에서 10초 시간 초과를 반복했다. 노드 사용량은 unknown, Pod 지표는 MiniPC 쪽만 보였다. K3s API 프록시로 워커의 metrics/resource를 조회하면 실험 컨테이너 CPU 시계열이 있었다.
- [Kubernetes v1.36.5 복제본 계산 코드](https://github.com/kubernetes/kubernetes/blob/v1.36.5/pkg/controller/podautoscaler/replica_calculator.go#L106-L150)는 CPU 사용률 기반 축소 시 누락된 Pod의 사용량을 요청량의 최소 100%로 가정한다. 같은 요청량에서 1%와 100%를 합산하면 평균 약 50%다. 두 복제본에 50/60을 곱하고 올림하면 2개다.
- 이 계산은 관측과 일치한다. 조회 중단과 축소 안정화 창도 겹쳐 지표 누락만이 유일한 원인이었다고 단정할 수 없다. 네트워크 경로 중 어디서 차단됐는지도 미확정이다.

### MiniPC 대조 시험

AWS 정책 원복 뒤 필수 anti-affinity를 제거하고 두 복제본을 MiniPC로 제한했다. CPU 요청량, HPA 목표와 안정화 창은 동일하게 뒀다. k6는 4 VU, 100초로 단축했다. 702건 모두 성공했다.

- 00:09:25 HPA가 1→2로 조절했다. 두 Pod 모두 Ready이며 CPU 누락은 0개였다.
- 00:11:55 HPA가 2→1로 조절했다. 00:12:37 Ready 1개와 Claim 0개를 확인했다.
- 관측기 1220c36은 Ready Pod별 CPU 지표 누락과 API 조회 실패를 구분한다. 대조 시험 종료 후 HPA를 먼저 삭제하자 이후 관측은 필수 입력 부재로 종료됐다. 실험 종료 시 관측기를 먼저 멈춘다.

## 회수와 비용

- 임시 IAM 정책 한 건을 삭제하고 기존 로컬 state 기준 Terraform 변경 0건을 확인했다. 워커 종료와 EBS, ENI, 시작 템플릿, Tailscale 기기, 노드 암호 Secret 부재를 확인했다. 두 시험의 전용 네임스페이스와 시험 CR도 제거했다.
- [서울 EC2 가격표](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/ap-northeast-2/index.csv)와 [VPC 가격표](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonVPC/current/ap-northeast-2/index.csv)의 시험 당시 단가를 사용했다. t3.small 시간당 USD 0.026, IPv4 0.005, gp3 GB당 월 0.0912, 스냅샷 GB당 월 0.05다.
- 빌더 7분과 워커 9분으로 올림한 합산 960초, 디스크 합산 2시간과 스냅샷 1시간을 가정하면 약 USD 0.011이다. 730시간 기준 8 GiB 전체를 적용한 시나리오 추정이다. 세금, 데이터 전송, CPU 크레딧 등은 제외했다. 목표 USD 5는 강제 상한이 아니며 실제 청구액은 미확인이다.

## 재시험 조건

1. Metrics Server에서 워커 kubelet까지의 사설 경로, 송신 주소, ACL과 방화벽을 대조한다. 인터넷 공개는 허용하지 않는다.
2. 워커의 PodMetrics가 연속 수집되는지 확인하고, 단일 읽기 지연과 독립 감시기 실패를 구분한다. 가입 10분과 비용 회수 기한을 유지한다.
3. 새 비용 승인과 이미지 준비 후 HPA 2→1, 빈 노드 60초 이후 Karpenter의 자발적 회수 이벤트, AWS 잔여 0건을 순서대로 확인한다. 명시적 삭제가 끼면 자동 회수 통과로 처리하지 않는다.
