# Karpenter 상시 인증 — 1차 실험 보고서

2026-12-21 13:46–13:51 UTC, [실험 계획](../plans/karpenter-controller-roles-anywhere.md) PR #20 `ec1fd41`, rollout 후보 #19 `a5ae586`. **0·1 부분 성공, 2–7 선행 조건 미충족, 8 승인 대기**. 아래의 미실행 단계는 실패한 실험이나 완료된 조치가 아니다.

## Phase 0 — 기준선과 접근 제한

| 대상 | 관찰 | 이슈 및 재개 절차 |
| --- | --- | --- |
| 지정 notebook kubeconfig `homelab` | `argocd`에는 karpenter만 Synced/Healthy, chart 1.15.1, Git `ec1fd41` 확인. `karpenter` Deployment 0/0, Pod·NodePool·NodeClaim·EC2NodeClass 없음. K3s v1.36.5+k3s1, control-plane=true 노드는 minipc amd64, 별도 arm64 노드 존재 | 문서 머지와 controller 기동은 별개. amd64 runtime을 다른 아키텍처에서 사용하지 않도록 배치 제한 검증 필요 |
| Vault | 사설 TLS 검증 유지, `/v1/sys/health` HTTP 200. 현재 관리 인증 없이 `/v1/sys/mounts`, `/v1/sys/auth` 403 | PKI나 auth 부재 판정 불가. notebook에서 승인된 관리 로그인 후 엔진 종류·issuer·TTL·발급 정책·폐기 경로만 확인. Pod에서의 TLS 도달성은 별도 검증 |
| K3s | Paseo 등록 minipc online, 별도 CLI terminal 연결은 `AUTH_REQUIRED`로 거절. controller SA의 `get secrets`, `create pods`, `create deployments.apps` 권한 검사 각각 no | 등록 상태는 터미널 인증이 아니다. 인증된 Paseo에서 minipc의 `sudo k3s secrets-encrypt status`로 활성화·재암호화 상태만 확인하고 백업 보호와 타 주체의 발급·마운트 권한도 검토. SSH·토큰 복사로 우회하지 않음 |
| cert-manager | Certificate, Issuer, ClusterIssuer CRD 모두 NotFound. [지원표](https://cert-manager.io/docs/releases/)의 1.21·1.22는 Kubernetes 1.36 포함 | 설치·K3s 연동 증거 아님. 패치 버전과 배포 범위를 고정한 뒤 사설 Issuer 시험 |
| 서울 AWS | 기존 대상 계정 일치 확인 후 trust anchor 0, profile 0, 종료 완료 외 EC2 인스턴스 0 | 운영 신뢰 경로 미구성. 전용 CA와 주체 제한 확인 전 생성 보류 |

## Phase 1 — upstream 이미지에서 두 개의 독립된 실패 재현

- 체크섬을 대조한 Helm 3.19.0으로 OCI chart 1.15.1을 받아 `versions.json`의 digest `sha256:5cbfa7669966457b42de2d52f7c4b743324603275af0d9343369cfd7da7c769b`와 일치 확인. #19 values의 **로컬 복사본**에서 STS 참조를 빼고 `initContainers`, `extraVolumes`, `controller.extraVolumeMounts`, `podSecurityContext.fsGroup=65532`, `AWS_CONFIG_FILE`을 넣어 Kubernetes 1.36.5 대상으로 렌더했다. Secret·ConfigMap·공유 볼륨, 읽기 전용 mount, UID 65532 및 정적 Secret 참조 부재를 파싱해 확인했다. init 이미지는 형식 검증용이고 실행하지 않았다.
- #19의 `public.ecr.aws/karpenter/controller@sha256:8314ff9c6bca66372031e80532c18025bbe6d34eae2443849d9ff02796fb09c8`를 사용했다. `/ko-app/controller`의 Go 빌드 정보는 SDK v1.47.1, config v1.33.6, credentials v1.20.6. [upstream](https://github.com/aws/karpenter-provider-aws/blob/v1.15.1/pkg/operator/operator.go)에서 `LoadDefaultConfig` 확인. Docker는 네트워크 차단, UID:GID 65532:65532, read-only root, 모든 capability 제거 조건이다.
- **Helper 단독 복사 실패:** [공식 바이너리](https://docs.aws.amazon.com/rolesanywhere/latest/userguide/credential-helper.html) 1.8.7 Linux x86-64 SHA-256 `f11193c03ec71aec6f0f7523b734ba8d439f7c85dc09fa77011ea5e67ae33061` 대조. 호스트에서 `version`은 성공하나 원본 이미지에서는 파일을 마운트해도 `no such file or directory`. ELF가 요구하는 `/lib64/ld-linux-x86-64.so.2` 로더가 없다.
- **SDK도 별도로 실패:** Go 1.26.11로 위 SDK 버전의 정적 probe를 빌드했다. `[default]`의 `credential_process`가 probe의 fixture 모드를 호출하도록 설정했다. 매 호출마다 구별되는 합성 응답과 4초 후 만료 시각만 제공했다. `LoadDefaultConfig` 후 같은 캐시에서 즉시 두 번 Retrieve, 최초 만료 +1초 뒤 세 번째 Retrieve를 호출해 앞의 둘은 같고 세 번째는 다르며 만료가 연장되는지 검사했다. 원본 이미지에서는 첫 호출부터 `exec: "sh": executable file not found in $PATH`. [SDK process provider](https://github.com/aws/aws-sdk-go-v2/blob/credentials/v1.20.6/credentials/processcreds/provider.go)가 Linux에서 `sh -c`를 사용한다. 정적 helper만으로도 해결되지 않는다.
- **로컬 우회 성공:** Debian bookworm-slim `sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c`에서 helper 버전, 동일 probe 캐시·재호출 및 원래 controller 바이너리 `--help`가 동작했다. 이 베이스에는 기본 CA bundle이 없었다. 별도로 원본 controller 이미지에 Debian의 dash(`sh`), 동적 로더, libc, libresolv만 읽기 전용으로 추가하고 PATH·LD_LIBRARY_PATH를 맞추자 helper `version`과 동일 probe가 모두 통과했다. 로컬 Docker bind 실험이며 운영 hostPath 사용 제안이 아니다.
- **남은 조건:** 검증된 런타임과 CA bundle을 포함한 최소 파생 이미지 또는 동등한 공급 경로를 재현 가능하게 고정하고 취약점·권한·TLS를 점검한다. 셸에서 해석하는 AWS config와 helper의 쓰기 권한도 제한한다. 합성 SDK 시험은 실인증·실제 controller 갱신·인증서 파일 교체 증거가 아니다.

## 후속 단계별 상태 및 재개 순서

| Phase | 결과·이슈 | 재개·우회 절차 (미실행) |
| --- | --- | --- |
| 2 발급 | 보류: PKI·Secret 저장 보호 미확인 | Phase 0 복구 후 전용 Issuer·Certificate로 갱신 및 타 신원 거부 확인. 저장 보호 불충분 시 CSI 대안 재검토 |
| 3 Volume | 보류: 발급된 테스트 Secret 없음 | 제한된 Pod에 디렉터리 전체 마운트, serial·공개키 지문 변화와 UID·재시작 수 비교 |
| 4 AWS | 보류: 신뢰할 CA 미확정 | 전용 조회 role·anchor·profile로 정상/거부 확인. 관리자나 worker 자격으로 대체하지 않음 |
| 5 갱신 | 보류: 로컬 합성 공급자만 통과 | 실제 최초 세션 만료 이후 조회와 신규 leaf 기반 CreateSession 각각 확인 |
| 6 rollout | 보류: #19 정적 STS 환경변수와 이미지 제약 | 0–5 통과 후 static 참조 제거, runtime 고정, 자동 Sync·1/1 및 controller 자체 갱신 확인 |
| 7 장기 운영 | 보류: 실행 중인 controller 없음 | 24–48h 및 실제 교체 관찰 후 Pod 재생성·장애 복구 확인. 운영 장애 주입 금지 |
| 8 워커 | 실행 제외 | 별도 비용·시간·정리 승인 전 시작하지 않음 |

운영 K3s 리소스 적용·IAM/PKI 변경·인증서 발급·EC2 생성 없음. 배포 복구나 진단 Pod 정리가 필요한 변경은 없다. 다음 실행은 Vault 관리 인증과 Paseo 터미널 접근 확인부터 시작한다.
