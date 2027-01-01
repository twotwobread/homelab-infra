# 홈랩 관측 스택 운영

[설계와 계측 범위](../../docs/plans/observability.md)를 바탕으로 네 Application을 독립적으로 동기화한다. 모두 Git의 develop을 추적한다. 첫 배포는 수동이며 자동 삭제와 자동 복구를 사용하지 않는다. 배포 전후 실제 상태는 Argo CD와 Kubernetes에서 대조한다.

| Application | 입력 | 확인할 결과 |
|---|---|---|
| monitoring | [Helm values](monitoring/values.yaml) | Grafana, Prometheus, Alertmanager, Karpenter와 로컬 노드 지표 |
| tempo | [Kustomize](tempo/kustomization.yaml) | OTLP gRPC 수신, TraceQL 조회 |
| loki | [Kustomize](loki/kustomization.yaml) | OTLP 로그 수신과 trace_id 메타데이터 검색 |
| otel-collector | [Kustomize](otel-collector/kustomization.yaml) | 단일 Gateway와 로컬 두 노드의 Agent |

## 최초 적용

1. 저장소 루트에서 현재 context가 homelab인지, Argo CD가 argocd에 있는지 확인한다. 다른 프로젝트의 CRD, 동일 이름의 앱, 기존 PVC와의 충돌이 있으면 중단한다. CI는 체크섬을 확인한 차트와 세 Kustomize 디렉터리를 렌더링해 프로젝트 권한과 대조한다.
2. 승인된 병합 SHA에서 [네임스페이스](namespace.yaml)와 [프로젝트](../argocd/projects/observability.yaml)를 서버 dry-run 후 적용한다. monitoring에 obs-grafana Secret이 없을 때만 admin-user와 무작위 admin-password를 보호된 입력으로 생성한다. 인증값은 Git, 셸 인자, 로그에 남기지 않는다. 재배포 때 기존 값을 유지한다.
3. [Application 정의](../argocd/applications/) 중 위 네 개만 argocd에 적용한다. CRD를 먼저 확인하고 설치한 뒤 사용자 정의 리소스를 포함한 렌더 결과에 서버 dry-run을 실행한다. Argo CD에서 Git SHA와 차트 버전을 대조하고 삭제 없이 동기화한다. Loki와 Tempo 준비 후 Gateway 수집을 확인한다. Karpenter 앱이나 워커는 동기화 대상에서 제외한다.
4. 각 앱이 Synced와 Healthy인지, 실제 SHA가 일치하는지 확인한다. Pod 재시작, 이벤트, PVC 바인딩과 Prometheus의 up 지표를 함께 확인한다. local-path는 노드에 종속된다. Prometheus 12Gi, Tempo와 Loki 각 4Gi의 요청량은 디스크 사용 상한을 강제하지 않는다. 24시간 동안 공간·메모리·수집 누락을 관찰하고 파일시스템 여유가 20% 아래로 내려가면 입력을 중단한다.

## 조회와 경계

기본 프로필에서는 저장소 루트에서 아래 명령으로 홈랩의 monitoring 네임스페이스에 있는 Grafana 서비스를 로컬 루프백에만 연결한다. 실행 중 http://127.0.0.1:3000 에서 관리자로 로그인하고 Homelab autoscaling 대시보드와 Explore의 세 데이터 소스를 확인한다. 종료하려면 Ctrl+C를 누른다.

```sh
kubectl --context homelab -n monitoring port-forward --address 127.0.0.1 svc/obs-monitor-grafana 3000:80
```

OTLP 수신 주소는 monitoring 내부의 otel-collector 서비스다. gRPC 4317과 HTTP 4318을 지원한다. [로그 허용 형식](otel-collector/README.md)은 노드 파일 수집에만 적용된다. 직접 OTLP를 쓰는 송신자는 민감 필드를 제거해야 한다. monitoring에 신뢰하지 않는 워크로드를 배치하지 않는다. 다른 네임스페이스의 Chit을 연결하려면 송신 주체와 전송 보호를 검토하고 별도 정책을 적용한다. Grafana 대시보드는 Git에서 관리하며 UI의 임시 변경은 재시작 후 사라질 수 있다. 기본 monitoring 구성은 외부 경보를 보내지 않는다.

## Slack 장애 알림 활성화와 복구

1. 수신처는 nika 워크스페이스의 `#homelab-infra`다. 이 채널 전용 incoming webhook이 준비될 때까지 기본 구성을 유지한다. 승인된 `homelab` context의 `monitoring` 네임스페이스에 Opaque Secret `obs-alertmanager-slack`을 먼저 준비한다. 단일 키 `webhook`에 해당 URL을 넣는다. warning과 critical 모두 이 키를 읽는다. 보호된 파일에서 키를 가져오고 URL을 Git, 명령 인자, 로그에 남기지 않는다. 값을 출력하지 않고 URL 형식과 채널 전용 Webhook의 수신을 확인한다.
2. [monitoring Application](../argocd/applications/monitoring.yaml)의 Helm `valueFiles`에서 기본 values 파일 뒤에 `$values/kubernetes/observability/monitoring/slack-values.yaml` 항목을 적용한다. `grafana-dex.yaml`을 사용 중이면 그 항목도 유지한다. [선택 구성](monitoring/slack-values.yaml)은 Secret 파일을 마운트한다. Watchdog와 InfoInhibitor를 먼저 제외하고 warning·critical을 해당 수신처로 보낸다. 기존 억제·그룹 대기 규칙이 적용된다. firing·resolved 메시지에는 심각도, 그룹 상태, 경보 이름과 건수를 표시한다. 이름은 ASCII 영문자로 시작하는 1~64자의 영문·숫자·밑줄만 허용하며, 범위 밖이거나 누락되면 `UnknownAlert`로 표시한다.
3. 저장소 루트에서 `bash .github/check.sh manifests`로 기본·활성 구성과 경로 검사를 실행한다. 통과 후 승인된 SHA와 서버 dry-run, Argo diff를 확인하고 변경된 Application을 반영한 뒤 monitoring만 수동 동기화한다. Alertmanager Pod Ready와 설정 reload 성공을 확인한다. 수신 시험은 실제 발송 승인 후 `#homelab-infra`에서 두 심각도의 발생·해소를 확인한다.
4. 복구할 때는 추가한 valueFiles 한 줄을 Git에서 되돌린 뒤 같은 순서로 Application을 반영하고 monitoring을 수동 동기화한다. Alertmanager가 Ready이고 설정이 다시 로드됐으며 기본 수신처만 남고 webhook Secret 마운트가 사라졌는지 확인한 후 Secret을 회수한다. 수신처 오류나 URL 유출로 즉시 차단해야 하면 해당 Slack webhook을 먼저 폐기한다.

## Grafana 대시보드

승인된 `otel-collector`와 `monitoring` 동기화 후 Grafana의 Dashboards에서 `homelab` 태그로 검색한다. Sidecar가 monitoring의 ConfigMap을 읽어 자동 등록한다. 기본 조회 범위는 6시간, 갱신 주기는 1분이다.

| 대시보드 | 읽는 방법 |
|---|---|
| Homelab Overview | 두 로컬 노드의 CPU·메모리·루트 파일시스템 사용률, 전체 노드 Ready(1/0), 심각도별 발화 중 경보를 확인한다. |
| Hybrid Infrastructure | 노드 provider ID의 `k3s://`와 `aws://`로 등록·Ready 수, 할당 가능한 CPU와 메모리를 구분한다. AWS 워커가 회수되면 AWS 선이 끊긴다. |
| Karpenter Autoscaling | Ready 조건이 True로 전환되기 전 상태에 머문 시간과 NodeClaim 종료 시간의 1시간 p95를 본다. 생성·회수 건수, Pending·스케줄 불가 Pod, HPA 현재·목표 복제본과 함께 읽는다. |
| Observability Health | 수집 실패 대상, 초당 샘플, TSDB 블록 크기와 PVC 사용률, Gateway span·Loki 로그 유입과 오류, Tempo 블록 저장 성공·실패를 확인한다. PVC 사용률은 kubelet이 보고하는 파일시스템 기준이다. |

빈 패널이면 Explore에서 `up{job=~"otel-gateway|loki|tempo"}`를 먼저 확인한다. 1은 수집 성공, 0은 수집 실패, 대상 자체가 없으면 수집 구성의 동기화 상태를 확인한다. 정상 대상에서도 첫 이벤트 전에는 카운터가 없을 수 있고, 비율에는 두 샘플 이상이 필요하다. HPA가 없거나 지연 관측이 없는 구간도 빈 값이 정상이다.

## 복구

동기화를 멈추고 실패한 앱의 상태와 이벤트를 보존한다. 이전 정상 Git 설정을 복원한 뒤 해당 앱만 수동 동기화한다. 최초 설치에서 입력 중단이 필요하면 Gateway와 Agent부터 중지한다. Prometheus Operator가 관리하는 복제본은 상위 리소스에서 조정한다. PVC, CRD, 네임스페이스와 관리자 Secret은 보존한다. local-path의 Delete 정책 때문에 PVC 삭제 시 데이터도 사라질 수 있다.

대시보드 변경을 되돌릴 때는 monitoring과 otel-collector 설정을 같은 정상 리비전으로 복원한다. 자동 삭제가 꺼져 있으므로 신규 대시보드를 제거해야 하면 삭제 후보가 해당 대시보드 ConfigMap 4개인지 확인하고 승인된 범위만 정리한다.

## Grafana Dex 로그인 활성화와 복구

[monitoring Application](../argocd/applications/monitoring.yaml)은 기본 values 뒤에 [Dex 값 파일](monitoring/grafana-dex.yaml)을 읽는다. 기존 관리자 Secret `obs-grafana`도 계속 사용한다. 총괄 담당자는 수동 동기화 전에 다음 준비를 마친다.

1. 기존 관리자 로그인을 확인한다. Dex 호스트의 로컬 설정과 env를 보호된 위치에 백업한다. [Grafana 클라이언트 항목](../../auth/dex/grafana-client.yaml.example)을 기존 `staticClients` 목록에 반영한다. 이미 같은 ID가 있으면 기존 redirectURIs를 예제의 단일 HTTPS 콜백으로 교체한다. 신규 설치에서는 전용 무작위 값을 mode 600인 `dex.env.local`의 `GRAFANA_OIDC_CLIENT_SECRET`에 넣는다. 승인된 재생성 후 kubectl과 Vault 로그인을 확인한다.
2. 대상 context와 `monitoring` namespace를 확인한다. 보호된 비밀 관리 경로로 `obs-grafana-dex` Secret을 준비한다. `dex-dns-name`은 Pod의 hostAliases와 같은 `nika.tail132c0e.ts.net`을 담는다(스킴·포트·경로 제외). `client-secret`은 Dex와 같은 값, `approved-sub`는 기존 HTTPS issuer에서 인증된 승인 GitHub 계정의 정확한 Dex subject다. Dex가 인코딩한 단일 값만 사용하고 공백·인용부호·줄바꿈·Kubernetes의 `oidc:` 접두사를 배제한다. 원문과 토큰은 Git·로그·셸 인자에 넣지 않는다.
3. MiniPC에 [Dex TCP relay](../../auth/dex/relay.md)를 준비한다. 브라우저와 Grafana Pod 양쪽에서 해당 호스트의 8443 포트로 Dex discovery에 접근할 수 있는지, TLS 인증서와 issuer가 일치하는지 확인한다.
4. 저장소 루트에서 Helm, PyYAML, jmespath 환경으로 `python3 -B kubernetes/observability/check-grafana-dex.py /tmp/obs-chart.tgz`를 실행한다. 인자는 CI 체크섬과 일치하는 69.8.2 차트다. 기본·활성 프로필이 로컬에서 렌더되고 승인·타인·누락 subject 조건이 통과하면 PASS가 출력된다.

### MiniPC 전환

클러스터 외부에서는 tailnet 정책이 MiniPC의 TCP 8443 접근을 허용한 기기에서 `https://nika.tail132c0e.ts.net:8443/grafana/`를 열 수 있다. 클러스터 내부에서는 기존 Grafana ClusterIP로 직접 접근할 수 있다. 또한 `10.42.0.0/24`의 Pod는 같은 호스트명을 `10.42.0.1`로 해석하면 Dex TCP relay를 거쳐 같은 HTTPS 경로에 도달할 수 있다. 모든 경로에서 대시보드 접근에는 Grafana 인증이 필요하며 Dex 로그인에는 기존 승인 subject 검사가 적용된다.

승인된 전환 시 MiniPC의 저장소 루트에서 실행한다. 먼저 아래 조회로 서비스 IP와 포트가 `10.43.1.124:80`인지, Serve의 HTTPS 8443 루트가 기존 Dex를 가리키고 `/grafana/`가 비어 있는지 확인한다. 현재 Serve 상태를 보호된 위치에 기록한다. 로그인 전에도 socket이 필요하면 사용자 lingering 설정을 확인한다.

```bash
kubectl --context homelab -n monitoring get svc obs-monitor-grafana
tailscale serve status
loginctl show-user "$USER" -p Linger
```

서비스 재생성으로 ClusterIP가 바뀌면 [프록시 서비스 unit](monitoring/grafana-proxy.service)의 `ExecStart` 대상 주소를 새 IP로 갱신한다. 이미 설치한 경우에도 아래 설치와 daemon-reload를 다시 수행하고, 실행 중인 `grafana-proxy.service`를 재시작한 뒤 루프백 상태를 확인한다.

같은 사용자로 unit을 설치하고 socket만 활성화한다. 첫 연결에서 서비스가 시작된다. 루프백 상태 확인이 성공하면 Serve에 경로를 추가한다. Serve가 접두사를 제거하므로 Grafana는 루트 경로로 요청을 받는다.

```bash
install -Dm644 -t ~/.config/systemd/user kubernetes/observability/monitoring/grafana-proxy.{socket,service}
systemctl --user daemon-reload
systemctl --user enable --now grafana-proxy.socket
curl -fsS http://127.0.0.1:13000/api/health
tailscale serve --bg --https=8443 --set-path=/grafana/ http://127.0.0.1:13000
tailscale serve status
```

승인된 서버 dry-run과 수동 동기화 후 Dex discovery와 기존 kubectl·Vault 로그인을 재확인한다. tailnet 브라우저에서 `https://nika.tail132c0e.ts.net:8443/grafana/`를 열고 자산 로딩, 관리자 로그인, 승인 계정의 Viewer 로그인과 다른 계정 거부를 각각 새 세션에서 확인한다.

### 이전 Dex 로그인 구성으로 복구

MiniPC에서 아래 명령으로 Grafana 경로와 전용 프록시를 해제하고 기존 Dex 루트를 확인한다.

```bash
tailscale serve --https=8443 --set-path=/grafana/ off
tailscale serve status
systemctl --user disable --now grafana-proxy.socket
systemctl --user stop grafana-proxy.service
```

이전 Grafana values와 Dex의 기존 localhost 콜백을 함께 복원하고 승인된 수동 동기화와 Dex 재생성 후 위 포트 포워딩으로 `http://localhost:3000`에서 관리자·Viewer 로그인을 확인한다. Dex 연동 자체를 철회하면 Application과 validate-local.py에서 Dex 값 파일만 제외하고 동기화한다. 기본 관리자 로그인을 확인한 후 Grafana 전용 Dex 클라이언트와 전용 Secret을 회수한다. 즉시 회수가 필요한 기존 Grafana 세션도 종료한다.
