# Chit 수동 릴리스와 선택적 HTTP·DB 추적

이 디렉터리는 운영 Argo CD 소스 경로 밖에 있다. [Argo 후보](argocd/)와 [OBI 후보](obi/)는 독립적으로 렌더링한다. 첫 릴리스는 API 단독으로 진행할 수 있다. 아래 현장 점검과 회수는 각각 대상과 시간을 승인받은 운영자 절차다.

## 로컬 검사

이 저장소 루트에서 `CHIT_APPS`를 읽기 전용 homelab-apps 체크아웃 경로로 지정한다. Python 3, PyYAML, kubectl을 사용한다.

```sh
python3 staging/chit/test_stage.py "$CHIT_APPS"
kubectl kustomize staging/chit/argocd
kubectl kustomize staging/chit/obi
```

테스트는 apps/chit/base를 임시 복사해 패치 전후 API와 Service를 비교하고, 실제 collector 렌더와 OTLP 경로를 대조한다. 두 렌더의 기대 결과는 각각 AppProject와 Application, ConfigMap과 NetworkPolicy다. Deployment 패치는 apps의 production overlay에서 별도 채택해야 한다. base의 배포 불가 이미지나 가상 digest를 운영에 사용하지 않는다.

동일 루트에서 공식 v1.0.1 linux/amd64 배포물의 체크섬을 릴리스 SHA256SUMS와 대조하고 그 바이너리 경로를 `OBI_BIN`에 지정한다. 다음 하위 명령은 파일을 standalone 런타임 설정으로 변환하고 유효성을 검사한다. 성공 시 `configuration is valid`가 출력된다. [OBI 릴리스](https://github.com/open-telemetry/opentelemetry-ebpf-instrumentation/releases/tag/v1.0.1)

```sh
"$OBI_BIN" config validate --mode=standalone staging/chit/obi/obi.yaml
```

## Argo CD 연결과 이미지 pull 권한

1. 운영자가 승인한 context와 argocd·chit-prod namespace, 보호된 homelab-apps main, 읽기 전용 저장소 자격과 앱의 sync 담당자를 확인한다. Application 생성·수정 및 임의 revision sync 권한은 릴리스 담당자에게 제한한다. AppProject는 저장소·대상·kind를 제한하며 브랜치와 경로는 Application에서 고정한다. [Argo CD Projects](https://argo-cd.readthedocs.io/en/stable/user-guide/projects/)
2. 앱 담당자가 production에 검증한 amd64 API digest, 내부 ClusterIP, Pod의 `imagePullSecrets` 이름 `chit-ghcr-pull`을 반영한 승인 커밋을 제공한다. DB·TLS·복원·마이그레이션 검증과 외부 공급 `chit-api-runtime`도 선행 조건이다.
3. 패키지 관리자는 비공개 `ghcr.io/twotwobread/chit-api` 하나에만 읽기 권한이 있는 전용 신원에 만료일을 둔 classic PAT의 `read:packages`를 발급한다. 신원의 다른 비공개 패키지 접근, 상속 권한 및 조직 SSO 적용 여부도 점검한다. 발급자는 보안 저장소로 직접 전달한다. [GHCR 권한](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)
4. 승인된 외부 공급자가 보호된 입력에서 ghcr.io 인증 항목만 받아 `chit-prod/chit-ghcr-pull`을 `kubernetes.io/dockerconfigjson` 타입, `.dockerconfigjson` 키로 사전공급한다. 원문을 터미널 인수·로그·Git·Argo diff에 기록하지 않는다. 최초 생성은 지정된 운영자로 제한하고 이후 갱신 권한은 해당 객체명으로 한정한다. Pod에는 kubelet pull 참조만 둔다. 운영자는 이름과 타입, 승인 digest의 실제 registry pull 성공을 확인한다. 캐시된 이미지로 이미 실행 중인 Pod는 자격 확인 증거에서 제외한다. [Kubernetes private registry](https://kubernetes.io/docs/tasks/configure-pod-container/pull-image-private-registry/)
5. 최초 연결 승인 시 렌더와 서버 dry-run, diff로 리소스 범위를 확인하고 Project, Application 순서로 등록한다. 수동 sync 직전 main SHA와 검토한 SHA를 다시 대조한다. API Ready와 내부 합성 조회가 합격 조건이다. 앱 롤백은 이전 호환 digest로 복원한 승인 PR과 수동 sync를 사용한다. 연결 해제는 비연쇄 Application 제거 후 Project 제거 순서로 진행하며 워크로드 폐기는 별도 승인한다.
6. 교체 시 같은 이름의 Secret을 새 자격으로 갱신하고 새 pull 성공 후 이전 PAT를 폐기한다. 완전 회수 시 앱 담당자가 재시작·재스케줄에 미칠 영향을 확인하고 이미지 소비를 종료하거나 대체 자격으로 전환한다. 패키지 관리자는 PAT와 패키지 읽기 권한을 철회하고 공급자는 재생성을 중단한 뒤 대상 Secret과 보안 저장소의 폐기본을 정리한다. 기존 자격으로 새 pull이 거부되는지 비캐시 경로에서 확인한다. Argo의 허용 목록에는 Secret, Namespace, RBAC가 없다.

## OBI 별도 승인과 네트워크 경계

[패치](obi/sidecar.patch.yaml)는 chit-api Deployment의 Pod PID namespace를 공유한다. 선택기는 해당 Pod에서 8080을 여는 Go 프로세스로 한정한다. OBI는 Kubernetes API 토큰과 호스트 PID·네트워크·볼륨을 요구하지 않는다. root 사이드카의 BPF·PERFMON·NET_RAW는 커널 관측, SYS_PTRACE·DAC_READ_SEARCH·CHECKPOINT_RESTORE는 대상 프로세스와 매핑 접근에 사용한다. 공유 PID와 이 권한은 앱 프로세스의 민감 데이터 접근 가능성을 만든다. 별도 신뢰 경계와 예외 승인, 이미지 출처 및 amd64 digest 확인이 필요하다. Linux 5.11 이상·BTF, 런타임 기본 seccomp의 bpf/perf 허용, 노드 메모리·CPU 여유를 승인된 격리 환경에서 먼저 확인한다. attach 실패나 Pod Security 거부 시 도입을 보류한다. [v1.0.1 권한 검사](https://github.com/open-telemetry/opentelemetry-ebpf-instrumentation/blob/v1.0.1/pkg/obi/os.go)

[기존 collector](../../kubernetes/observability/otel-collector/)의 Service와 gRPC receiver는 4317을 사용하고 traces pipeline은 monitoring의 tempo:4317로 전달한다. 기존 ingress의 podSelector 단독 peer는 같은 namespace에만 적용된다. [추가 ingress](obi/gateway-ingress.yaml)는 namespace와 opt-in API Pod 라벨을 **같은 peer**에 묶고 collector Pod의 TCP 4317 하나만 연다. 정책은 합산되며 Pod 안의 컨테이너들은 네트워크 신원을 공유한다. 라벨을 붙일 수 있는 주체를 제한한다. collector에는 metrics ingest pipeline이 없다. [NetworkPolicy 동작](https://kubernetes.io/docs/concepts/services-networking/network-policies/)

운영자는 기존 정책과 CNI enforcement, gateway Service endpoints, DNS, 송신측 egress 제한을 확인한다. egress 기본 거부가 있으면 기존 앱의 DNS·DB 흐름을 보존하면서 gateway:4317만 추가 승인한다. 단일 Pod를 새로 egress 격리하면 API 통신도 끊길 수 있다. 기존 OTLP 구간은 클러스터 내부 평문이다. 송신 인증·암호화가 필요하면 별도 설계 후 진행한다. 양성 대조는 opt-in Pod의 4317, 음성 대조는 chit-prod 일반 Pod·타 namespace Pod의 4317 및 opt-in Pod의 4318이다.

운영자가 ConfigMap과 추가 ingress를 먼저 준비한 뒤 apps 담당자가 검토한 production overlay에 패치를 채택하고 수동 sync한다. ConfigMap 이름은 고정되어 있으므로 설정 변경마다 후보를 다시 검증하고 계획된 Pod 교체로 재로드한다. OBI 장애로 API Pod Ready가 떨어지거나 증설 중 자원 부족, 유실·재시작·응답 지연이 발생하면 회수한다.

## pgx와 합성 trace 인수

pgx v5.6.0은 공식 문서의 v5.0.0 이상 지원 범위에 든다. 고정 버전의 Go tracer에는 pgx Conn.Query와 Exec probe가 있으며 Conn.config와 pgconn.Config.Host 오프셋 범위는 5.0.0–5.11.0이다. pgxpool을 통한 DB 호출도 실제 배포 바이너리·커널에서 연결해 확인해야 한다. [공식 pgx 지원](https://opentelemetry.io/docs/zero-code/obi/configure/export-data/#postgresql-pgx-driver-instrumentation) · [고정 버전 probe](https://github.com/open-telemetry/opentelemetry-ebpf-instrumentation/blob/v1.0.1/pkg/internal/ebpf/gotracer/gotracer.go) · [오프셋 표](https://github.com/open-telemetry/opentelemetry-ebpf-instrumentation/blob/v1.0.1/pkg/internal/goexec/offsets.json)

1. 실제 digest의 Go 빌드 정보에서 pgx 버전을 대조한다. 합성 데이터만 있는 승인 환경에서 API 단독 기준선과 OBI 도입 후의 Ready·재시작·CPU·메모리·요청 지연을 비교한다. /health와 /ready는 추적에서 제외한다.
2. 승인된 내부 클라이언트에서 pgx SELECT를 수행하는 합성 조회를 제한된 횟수·시간 동안 반복한다. 기본 trace-ID 샘플링은 5%라 단일 요청의 누락은 실패 증거가 아니다. 재현성이 필요하면 격리 시험에서만 일시적으로 100%로 검증하고 종료 시 5% 설정으로 복귀한다.
3. gateway의 accepted/refused spans, Tempo exporter의 sent/send_failed 변화와 같은 시간대 Tempo TraceQL `{ resource.service.name = "chit-api" && resource.service.namespace = "chit-prod" }`를 확인한다. 같은 trace ID에서 HTTP SERVER span과 PostgreSQL CLIENT SELECT span의 부모 관계·소요시간·결과를 대조한다. 별개 trace, 다른 서비스의 DB 호출, HTTP span만 있는 경우는 미통과다. service 이름만 바꾼 다른 Pod가 유입되지 않는지도 확인한다.
4. 원본 SQL·URL query·헤더·본문 수집을 켜지 않는다. v1.0.1에서 서버의 url.path와 클라이언트의 url.full은 기본 속성으로 나갈 수 있다. 합성 경로와 필드명으로 검토하고 URL 경로, span 이름 또는 상태에 민감값이 실릴 수 있으면 실트래픽 연결 전 차단·삭제 방안을 검증한다. 증거에는 버전·시간대·성공 여부·집계만 남긴다. 기존 gateway에는 Chit 전용 정제 처리가 없다. [고정 버전 span 생성](https://github.com/open-telemetry/opentelemetry-ebpf-instrumentation/blob/v1.0.1/pkg/export/otel/tracesgen/tracesgen.go)

회수 시 apps PR에서 패치와 opt-in 라벨을 제거하고 수동 sync해 API 단독 Pod Ready, 내부 합성 조회, 공유 PID와 추가 capability 제거를 확인한다. 그 후 추가 ingress와 chit-obi-config만 제거한다. Chit의 신규 span 유입 중단과 기존 monitoring 송신자의 정상 수집을 확인한다. 민감 데이터 전송 의심 시 승인된 긴급 절차로 추가 ingress를 먼저 철회하고 저장된 trace 접근·보존을 별도 처리한다.
