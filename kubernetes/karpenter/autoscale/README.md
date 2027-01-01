# CPU 부하에 따른 임시 워커 증설과 회수

집에 있는 amd64 노드 한 대에서 시작한다. HPA가 CPU 요청량 대비 사용률을 보고 Deployment의 복제본 수를 조정한다. 두 번째 Pod가 기존 노드에 배치되지 않으면 Karpenter가 EC2를 요청한다. 별도 컨트롤러는 필요 없다.

```mermaid
flowchart LR
  K[k6] --> A[MiniPC의 Pod]
  A -->|CPU 지표| H[HPA]
  H -->|1 → 2| D[Deployment]
  D --> P[두 번째 Pod 배치 대기]
  P --> C[Karpenter]
  C --> E[EC2 가입]
  E --> B[두 번째 Pod Ready]
  H -->|2 → 1| R[추가 Pod 종료]
  R -->|빈 노드 60초| X[Karpenter 회수 대상]
```

- CPU 요청 100m, 제한 400m, HPA 목표 60%, 복제본 1~2개. 축소 안정화 창은 60초다.
- 필수 hostname anti-affinity로 같은 호스트에 두 Pod를 둘 수 없다. 이 조건은 작은 부하로도 배치 대기를 재현하기 위한 실험 조건이다. MiniPC 전체가 포화됐다는 의미는 없다.
- [서비스 풀](SERVING.md)은 별도 설계다. 실험용 CR과 애플리케이션은 Argo CD 자동 동기화 대상에서 제외한다.

## 실행 준비

1. [단일 워커 시험의 사전 점검](../../../docs/plans/karpenter-single-cpu-local.md)과 [임시 이미지 빌드](../image/BUILDER.md)를 따른다. 유료 실행마다 계정, 서울 리전, 단가와 예산, 종료 시각, IAM 변경과 삭제 범위를 확인한다. 이미지가 available이고 암호화 스냅샷이 completed이며 빌더가 종료되고 연결된 자원이 없을 때 진행한다. 이미 분리되어 deleting인 디스크는 별도로 추적하고 AWS에서 사라질 때까지 정리 완료를 보류한다.
2. homelab context의 karpenter 네임스페이스에서 컨트롤러 Ready, 기존 NodePool·EC2NodeClass·NodeClaim과 karpenter-poc 네임스페이스 부재, 두 홈 노드 Ready, Metrics API와 기기 삭제 경로를 확인한다. 기존 자원이 있으면 중단한다.
3. 아래 명령은 이 디렉터리에서 실행한다. RUN은 UTC 시작 시각을 담은 새 cpu-YYYYMMDDTHHMMSSZ-8자리소문자hex 값이다. AMI, SUBNET, SG는 검토한 AWS ID, OUT은 저장소 밖 보호 디렉터리 아래의 새 절대 경로다. 렌더링만 하면 한도가 0인 CR 두 개와 네임스페이스, Service, Deployment, HPA가 생성된다.

```bash
umask 077
python3 -B render.py --run "$RUN" --ami "$AMI" --subnet "$SUBNET" --sg "$SG" --out "$OUT"
```

4. 기존 로컬 Terraform state를 백업하고 [임시 정책](../../../terraform/aws/cpu_worker.tf)에 같은 실행 ID, AMI, 스냅샷, 서브넷, 보안 그룹을 지정한다. 변경이 컨트롤러 인라인 정책 한 건 추가뿐인지 확인하고 적용한다. 원복 계획도 한 건 삭제인지 확인한다. 시작부터 생성 10분, 정리 45분으로 제한한다.
5. 각 파일은 homelab context에서 `kubectl create --dry-run=server -f`로 확인한 뒤 생성한다. 네임스페이스 생성 후 karpenter-poc에서 Service와 Deployment를 먼저 생성한다. MiniPC에 Ready인 원본 Pod 이름을 HOME_POD에 저장하고 아래 삭제 비용을 지정한다. 이 값은 축소 때 원본 보존을 유도한다. HPA 생성 후 CPU 수집과 복제본 1개를 확인한다.

```bash
kubectl --context homelab -n karpenter-poc annotate pod "$HOME_POD" controller.kubernetes.io/pod-deletion-cost=10000
kubectl --context homelab -n karpenter-poc port-forward --address 127.0.0.1 "pod/$HOME_POD" 18080:8080
```

## 관측과 중단

- 포워딩을 유지한 채 별도 터미널에서 GET / 응답이 RUN과 같은지 확인한다. 아래 첫 명령은 별도 터미널에서 실행해 로컬 JSON Lines로 관측한다. CPU 누락, HPA 비활성 경고를 확인한다. 추가 Claim이나 복제본 초과 시 관측기가 종료 코드 2로 끝난다. 관측기는 자원을 변경하지 않는다.
- 시작 시각에 [독립 회수 감시기](../guard/README.md)의 첫 조회와 반복 실행을 확인한다. NodePool을 0 한도로 먼저 생성하고 컨트롤러가 인식한 뒤 EC2NodeClass를 생성한다. 둘 다 Ready이고 기존 수요와 Claim이 없는 경우에만 소유 라벨과 UID를 대조하고 한도를 CPU 2, 메모리 2Gi로 연다. 아래 두 번째 명령으로 4 VU가 원본 Pod에 5분간 요청한다. 요청마다 프로세스 CPU 약 30ms를 소비한다.

```bash
python3 -B monitor.py "$RUN" --samples 180 --interval 6
RUN_ID="$RUN" k6 run --no-usage-report --quiet k6.js
```

- 첫 Claim이 Launched가 되면 한도를 즉시 0으로 되돌린다. 한도는 동시 생성의 절대 상한이 아니다. Claim과 노드의 providerID, 두 Pod의 배치와 Ready, 양방향 HTTP 응답을 확인한다. 부하 종료 후 복제본과 Claim이 각각 1, 0으로 돌아올 때까지 수동 삭제를 피한다. k6 통과 조건은 응답 검증 성공률 99% 초과, HTTP 실패율 1% 미만이다.
- 추가 생성, 감시 중단, 10분 이내 가입·Pod 준비 실패 시 즉시 부하 중지, 한도 0, HPA와 Deployment 삭제, 해당 Claim 회수 순으로 처리한다. 35분부터 정리한다. 감시기의 10분 단계는 점검 신호이므로 직접 중단해야 한다. 감시기는 확인 옵션을 지정한 경우 추가 생성 또는 40분 경과 시 종료 요청을 보낸다. 45분 전에 AWS에서 종료를 확인한다.
- 소유권을 재확인하고 실험용 CR, 워크로드, Service와 전용 네임스페이스를 정리한다. 노드 암호 Secret과 Tailscale 기기, EBS·ENI·시작 템플릿 잔여 여부를 확인한다. 임시 정책을 원복하고 기본 계획 변경 0건을 확인한다. AMI 등록과 스냅샷도 해제·삭제한다. 감시기는 잔여 확인 후 중지한다.
- HPA가 남아 있을 때 관측 명령에 `--seconds VM VOLUME SNAPSHOT`으로 각 합산 초를 주면 부분 비용을 USD로 출력한다. 종료 후에는 [관측 모듈](monitor.py)의 estimate 함수를 오프라인으로 호출할 수 있다. [실험 기록](../../../docs/validation/karpenter-cpu-autoscale.md)에 단가, 제외 항목과 관측 한계를 남긴다.

## 일부 Pod의 지표만 들어올 때

HPA의 CPU 비율이 숫자로 표시돼도 모든 Pod가 측정됐다고 볼 수 없다. 관측기는 Ready Pod 이름을 같은 네임스페이스의 PodMetrics와 대조한다. `ready_missing_cpu`가 양수면 `MISSING_POD_CPU`, 지표 조회 자체가 실패하면 null과 `POD_METRICS_UNAVAILABLE`을 기록한다. 생성 직후 표본 지연과 계속되는 누락을 구분한다. 관측기는 HPA와 Deployment가 모두 있어야 하므로 정리 전에 종료한다.

워커 지표가 누락되면 Metrics Server에서 해당 노드 InternalIP의 kubelet에 도달하는지 먼저 점검한다. API 프록시를 통한 조회와 직접 수집은 경로가 다르다. 양쪽 표본이 확인될 때까지 운영 자동 축소를 전제하지 않는다.

[Mesh 유지 결정과 전환 기준](../../../docs/decisions/mesh-worker-metrics.md)에 따라 워커와 MiniPC가 각 한 개씩 Ready인 구간에서 `cpu_rounds`가 3 이상인지 확인한다. 같은 Ready Pod의 CPU 표본 시각이 모두 진행돼야 횟수가 증가한다. 같은 표본을 반복 조회해도 증가하지 않는다. HPA 생성 직후에는 첫 CPU 표본과 원하는 복제본 1개를 확인한 뒤 관측기를 시작한다. 시각이 없거나 45초를 넘긴 표본, 현재보다 5초를 초과해 앞선 표본은 `ready_stale_cpu`와 `STALE_POD_CPU`로 구별한다.

관측기는 조회 오류가 나면 기본 한 번만 재시도한다. `--retries 0`으로 재시도를 끌 수 있다. 연속 조회 실패 시 종료 코드 1, 추가 생성 경보는 즉시 2다. 별도 진행 스크립트와 독립 감시기의 기한은 그대로 유지한다.
