# Chit 부하 시험 전 관측 기반 설계

설계 기준 · 2027-01-01 KST · 기준 커밋 `a46c4b8` · 설계 제안. 배포와 유료 시험은 별도 승인 대상이다.

첫 목표는 **Pod가 늘지 않거나 줄지 않을 때 CPU 표본 누락, 배치 용량 부족, 워커 준비 지연을 구분하는 것**이다. Chit을 올리기 전에 로컬에서 수집·조회·경보·복구를 검증한다.

## 현재 확인한 범위

22시 21~22분경 homelab 컨텍스트에서 노드 상태, 요청량, Metrics API, kubelet 통계와 스토리지 구성을 읽었다. 두 노드 모두 K3s v1.36.5+k3s1, Ready, DiskPressure 없음이다. 사용량은 순간 표본이며 예약량과 더하지 않는다.

| 노드 | 할당 가능 CPU / 메모리 | Pod 요청 합계 | 관측 사용량 | 노드 파일시스템 가용 |
|---|---|---|---|---|
| minipc · amd64 | 4 / 15.33 GiB | 1055m / 1748 MiB | 197m / 3667 MiB | 51.6 GiB |
| homelab-pi · arm64 | 4 / 3.71 GiB | 5m / 8 MiB | 68m / 572 MiB | 53.1 GiB |

- 기본 StorageClass는 local-path 한 개다. 첫 소비자 배치 시 바인딩하며 회수 정책은 Delete, 확장 비활성, PVC는 0개였다. 설정 경로는 `/var/lib/rancher/k3s/storage`다. SSH 공개키 인증이 거부되어 해당 경로의 실제 마운트, 별도 할당량, I/O 여유는 미확인이다. 노드 통계만으로 PVC 용량을 확정할 수 없다.
- kube-system의 Metrics Server가 MiniPC에서 실행 중이고 두 노드 표본이 있었다. 전체 네임스페이스에서 이름으로 조회한 주요 모니터링 Pod와 관련 CRD는 발견하지 못했다. 외부 수집기 유무는 미확인이다.
- karpenter 네임스페이스의 karpenter Service에서 http-metrics 포트 8080을 확인했다. API 서버 프록시로 /metrics의 karpenter_nodeclaims_created_total, karpenter_nodeclaims_terminated_total 정의를 확인했다. 수집 Pod에서 직접 접근하거나 실제 카운터 증가를 확인한 단계는 아니다.
- 현재 EC2 노드는 없다. [이전 CPU 시험](../validation/karpenter-cpu-autoscale.md)에서는 워커의 첫 CPU 표본이 약 16초 늦었다. [Mesh 결정](../decisions/mesh-worker-metrics.md)은 MiniPC에서 워커 kubelet TCP 10250으로 가는 경로에 한정된다. 임의의 Pod 송신 주소나 별도 exporter 포트까지 허용된다고 가정하지 않는다.

## 관측 시스템이 멈추면 HPA도 멈추는가?

실선은 기존 CPU 시험의 데이터 흐름, 점선은 추가할 관측 데이터 흐름이다. 화살표는 데이터 전달 방향이다.

```mermaid
flowchart TB
  K[kubelet] --> M[Metrics Server]
  M --> R[metrics.k8s.io]
  R --> H[CPU 기반 HPA]
  K -.-> P[Prometheus]
  S[kube-state-metrics] -.-> P
  N[Node Exporter] -.-> P
  C[Karpenter] -.-> P
  P -.-> G[Grafana]
  P -.-> A[Alertmanager]
```

기존 [리소스 메트릭 경로](https://kubernetes.io/docs/tasks/debug/debug-cluster/resource-metrics-pipeline/)를 유지한다. Prometheus가 대상에 직접 요청하고 Grafana가 Prometheus를 조회한다. Prometheus 장애 시 이력과 경보에 공백이 생긴다. MiniPC 자체 장애는 제어면과 관측 양쪽에 영향을 줄 수 있어 독립된 외부 점검이 필요하다.

특히 Prometheus의 kubelet 수집 성공만으로 HPA의 CPU 표본을 보증할 수 없다. [기존 관측기](../../kubernetes/karpenter/autoscale/monitor.py)는 시험 중 계속 병행한다. Ready Pod별 누락, 45초 초과 표본, API 조회 실패를 분리한다. 상시 경보가 필요하면 이 비교 결과를 네임스페이스와 워크로드별 개수로 노출하는 방식을 별도 검토한다.

## 분산 추적 결정 · Grafana Tempo

TraceQL로 요청과 하위 작업의 관계를 검색하기 위해 Tempo를 선택했다. AI로 질의를 작성하고 설명을 받을 수 있어 문법 학습 부담보다 관계 검색의 가치가 크다고 판단했다. Jaeger 비교 시험은 생략한다. 첫 분석 대상은 Chit에서 관찰한 Neon DB 호출 지연이다. 원인은 아직 확인되지 않았다.

**수집 흐름** — Chit OTel 계측 → OTLP → OTel Collector Gateway → Tempo. 운영자는 Grafana에서 Tempo를 조회한다. 서비스 간에는 W3C traceparent를 전파한다. MiniPC 단일 프로세스와 별도 local-path PVC를 첫 후보로 두고, 아래 메트릭 예산과 별도로 일일 수집량과 보존 기간을 산정한다.

예를 들어 1초를 넘긴 Chit 서버 요청 아래에서 500ms를 넘긴 PostgreSQL 호출을 찾는다. 시간 기준은 시험 예시다.

```traceql
{ resource.service.name = "chit-api" && kind = server && duration > 1s }
  >> { span.db.system.name = "postgresql" && duration > 500ms }
```

[TraceQL의 하위 관계 연산자](https://grafana.com/docs/tempo/latest/traceql/construct-traceql-queries/)는 중간에 다른 작업이 있어도 왼쪽 조건을 만족한 span 아래에서 오른쪽 조건에 맞는 span을 찾는다. AI가 제안한 쿼리는 실제 서비스명·속성명과 대조한다. 같은 trace의 다른 분기에만 느린 DB 호출이 있으면 제외되는지 확인한다.

커넥션 풀 획득, 신규 연결, SQL 호출을 드라이버가 지원하는 범위에서 분리한다. 획득 시간에 포함된 연결 시간을 중복 합산하지 않는다. SQL 원문·파라미터·접속 문자열은 수집하지 않는다. 유휴 후 첫 요청과 반복 요청을 비교하고 Neon의 실제 활성 상태와 대조한다. 클라이언트 span만으로 네트워크와 DB 내부 실행 시간을 분리하거나 콜드 스타트로 단정하지 않는다.

## 메트릭 첫 배포 후보

| 기준 | kube-prometheus-stack 최소 구성 | VictoriaMetrics 단일 서버 구성 |
|---|---|---|
| 대상 발견과 규칙 | Prometheus Operator와 ServiceMonitor, PrometheusRule 사용 | 직접 수집 설정과 vmalert 또는 VM Operator 조합 검토 |
| 운영 부담 | CRD 수명주기와 K3s에 불필요한 기본 규칙 관리 | 규칙 평가기와 대시보드 쿼리 호환성 검증 |
| 용량 판단 | 로컬 TSDB의 WAL, 압축 중 최대 사용량 포함 | 같은 대상·주기·조회 부하에서 저장량과 메모리 비교 |
| 전환 비용 | Grafana 대시보드와 경보 규칙을 Git에 보관 | 같은 대시보드와 경보 결과를 재검증하고 이력 이관은 별도 결정 |

[기본 차트](https://github.com/prometheus-community/helm-charts/tree/main/charts/kube-prometheus-stack)의 대상 발견과 규칙을 재사용하는 첫 안을 추천한다. [VictoriaMetrics](https://docs.victoriametrics.com/victoriametrics/single-server-victoriametrics/)의 자원 절감 폭은 미측정이다. 수집 항목을 줄여도 아래 예산을 초과하면 동일 조건에서 순차 비교한다.

- **배치** — monitoring 네임스페이스를 제안한다. 저장소와 중앙 구성 요소는 MiniPC에 단일 복제본으로 배치한다. Node Exporter는 로컬 두 노드만 허용하고 양쪽 아키텍처의 이미지를 확인한다. EC2에 자동 배치되는 DaemonSet이 생기지 않도록 렌더링 결과를 검사한다.
- **수집** — 노드 CPU·메모리·디스크, Pod Pending/Unschedulable·재시작, HPA 목표·현재·최대, Karpenter 생성·종료를 한 시간축에 놓는다. kube-state-metrics는 객체 상태를 제공한다. 개별 워커 준비 시간은 시험 기록의 생성·Ready 시각과 대조한다. K3s에서 노출되지 않는 제어면 대상은 확인 후 제외한다.
- **시험 예산** — 중앙 구성 요소의 합산 requests를 우선 1 CPU, 2 GiB 이내로 설계한다. 60초 주기, 보존 7일 또는 8 GiB 중 먼저 도달하는 조건을 적용하고 12 GiB PVC를 후보로 둔다. [Prometheus 저장 지침](https://prometheus.io/docs/prometheus/latest/storage/)에 따라 WAL과 압축 여유를 남긴다. PVC 요청량이 쓰기 상한을 보장한다고 가정하지 않는다. 실제 파일시스템 여유 20% 미만이면 시험을 중단한다.
- **조정** — 24시간 동안 수집 실패율, 활성 시계열, 초당 표본, 메모리 최대치, 디스크 증가량과 I/O 지연을 측정한다. 일일 블록 증가량 × 7이 8 GiB를 넘으면 불필요한 라벨과 대상을 먼저 줄인다. 7일 보존 성공은 실제 7일 경과 후 판단한다.
- **접근** — 초기에는 ClusterIP와 권한 있는 운영자의 로컬 포트 포워딩만 사용한다. 공개 Ingress와 익명 접근은 끈다. [Dex 설정](../../auth/dex/config.yaml.example)에 Grafana 전용 클라이언트와 정확한 콜백을 추가하는 방안은 후속 검토한다. Vault 자격 증명 전달·회전과 로그아웃, 접근 거부 시험 전 공유 접속을 열지 않는다.
- **네트워크** — 수집 계정에는 필요한 대상 조회 권한만 부여한다. 인증서 검증을 유지하고 실제 수집 위치에서 TLS, 인가, 송신 주소를 검증한다. 워커 직접 수집이 실패하면 대상별 실패를 표시하고 권한 확대를 보류한다. 원격 전송량은 응답 바이트와 빈도로 추산한다.
- **알림** — 수집 대상 장애 2분, 배치 불가 5분, 파일시스템 여유 25% 미만을 초기 경보 후보로 둔다. 예상 노드 목록과 실제 수집 대상을 대조해 발견 자체가 사라진 경우도 확인한다. 정상 워커 회수는 제외한다. 첫 시험은 Alertmanager 내부에서 발생·해소를 확인한다. 외부 발송과 홈랩 외부 가용성 점검은 수신처와 실행 위치 결정 후 연결한다.

## 구현 순서와 통과 조건

| ID | 단계 | 통과 기준 |
|---|---|---|
| OBS-01 | 저장·배치 사전 점검 | 실제 저장 경로의 마운트·가용량·쓰기 지연 확인. 고정한 차트와 CRD를 렌더링하고 서버 dry-run으로 검증. 신규 CRD가 필요한 리소스는 CRD 준비 후 별도 검사 |
| OBS-02 | 로컬 관측 | 두 노드와 Karpenter에서 3회 연속 새 표본 확인. 대시보드와 원본 값 대조. 재시작 후 이전 표본 조회 및 24시간 예산 평가 |
| OBS-03 | 장애와 회복 | 격리한 시험 대상 중단·복원 시 경보 발생·해소 확인. 관측 중단 중에도 Metrics API 표본 갱신과 시험 HPA 동작 확인 |
| OBS-T1 | Tempo 수집·검색 | 두 시험 서비스에서 같은 Trace ID와 부모 관계 확인. 지연을 주입한 하위 호출은 검색되고 다른 분기의 호출은 제외되는지 확인 |
| OBS-T2 | Chit과 Neon | 유휴·반복 요청의 연결 및 쿼리 구간 대조. 준비 상태 검사가 유휴 전환에 미치는 영향과 계측 공백 기록 |
| OBS-04 | Chit 로컬 시험 | EC2 생성을 닫고 요청량·p95 지연·오류율·DB 풀 대기와 복제본 변화를 비교. 계측 누락 시 성능 판단 보류 |
| OBS-05 | 별도 승인된 EC2 시험 | 비용·기한·회수 조건을 정한 뒤 워커 발견, 양쪽 CPU 표본 갱신, 회수 후 이력 조회와 AWS 자원 정리를 각각 검증 |

[Argo CD 구성](../../kubernetes/argocd/applications/karpenter.yaml)과 분리된 Application으로 시작하고 첫 동기화는 수동으로 제한한다. 실패 시 동기화를 멈추고 이전 설정으로 복귀한다. 최초 설치라면 신규 수집과 규칙부터 중지하고 PVC·CRD·네임스페이스는 보존한다. 기존 Metrics Server와 독립 비용 감시기는 유지한다.

통제된 추적 시험에서는 시험 요청을 전부 수집하고 운영 샘플링은 비용과 누락률을 확인한 뒤 결정한다. 로그 중앙화는 저장 예산과 민감 필드 제거 시험 후 추가한다. GPU·Volcano·장기 원격 저장은 첫 배포에서 제외한다.
