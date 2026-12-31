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

## 2026-12-31 15시 55분 KST 재점검

운영 기준은 develop 58e5086이고 로컬 후보는 2c2bf83 기반이다. 운영 조회와 로컬 시험만 수행했다.

- homelab의 argocd에서 Application은 karpenter 하나이고 Synced/Healthy다. chart 1.15.1, karpenter Deployment 0/0, Pod·NodePool·NodeClaim·EC2NodeClass 모두 0이다. K3s 1.36.5 노드 두 대가 Ready이며 control-plane은 amd64다. controller SA는 해당 namespace의 Secret 조회와 Pod 및 Deployment 생성이 거부됐다. cert-manager CRD는 없다.
- 서울 리전에서 기존 homelab 계정과 일치하는 기본 세션으로 확인했다. Roles Anywhere anchor·profile 및 종료 완료 외 EC2 모두 0이다. 실제 세션 발급 시험은 아직 수행하지 않았다.
- Vault 2.2.1의 사설 TLS를 검증했다. 무인증 관리 조회는 403, 기존 로컬 관리자 인증 후 200이다. PKI·Kubernetes auth·감사 장치가 각각 0개이며 시험 마운트와 정책 이름 충돌이 없다. TLS 인증서에는 DNS SAN만 있으므로 IP 전용 로컬 렌더러 출력으로 배포할 수 없다. Pod에서 해당 DNS와 TLS 연결을 검증해야 한다.
- MiniPC의 Paseo 터미널은 AUTH_REQUIRED, 기존 SSH 경로는 공개키 인증 거부다. 호스트 인증 복구 후 저장 암호화 상태와 보호된 백업 복구를 확인한다. 실서비스 DB를 덮어쓰지 않는다.
- 로컬 1.15.5 minimal 빌드에서 공식 바이너리 일치, helper, 신뢰 저장소 및 합성 SDK 캐시·만료 후 갱신 검사를 통과했다. 운영 이미지 교체나 게시를 수행하지 않았다.
- terraform/vault/phase2.tf는 시험용 마운트, 서명 정책, 인증 역할만 정의한다. 테스트용 CA 발급과 Kubernetes TokenReview 인증 구성은 포함하지 않는다. 운영자가 local backend를 선택했다. 실환경 계획은 아래에 기록한다. 모의 계획은 실제 타 신원 거부나 CSR 검증을 입증하지 않는다.
- 최초 실패 시 신규 시험 발급을 멈추고 전용 역할의 접근을 차단한다. 공유 리소스와 CA를 삭제하지 않는다. 2–5단계 통과 전에는 replicas=0을 유지한다.

### 16시 KST 소유자 인증과 실환경 계획

- 기존 Vault OIDC 역할 homelab-owner의 고정 sub가 K3s 소유자 binding과 일치했다. 해당 OIDC alias 하나만 가진 활성 entity에 [homelab-owner-admin](../../auth/vault/policies/homelab-owner-admin.hcl)을 추가했다. 기존 entity 직접 정책은 비어 있었다. 공유 역할과 기존 정책은 변경하지 않았다. 초기 연결에만 기존 관리자 파일을 사용하고 이후 변경과 계획 조회는 소유자 OIDC 세션으로 수행했다.
- 로그인 직후 TTL은 약 15분이고 역할 최대 TTL은 1시간이다. 일반 관리에는 OIDC를 사용한다. wildcard와 sudo를 포함하므로 이 계정이 탈취되면 Vault 전체가 영향을 받는다. 계정 연결과 alias 변경을 제한한다. 이 정책을 워크로드에 부여하지 않는다. 철회 시 별도 복구 접근을 확인하고 해당 entity에서 이 정책만 제거한 후 유효 세션과 발급한 하위 자격을 검토한다.
- 실제 OIDC 세션에서 관리 경로와 기존 학습·워커 시크릿 5개 경로에 대한 capabilities를 조회했다. 구체적인 기존 ACL이 wildcard보다 우선하므로 소유자 전용 정책에도 해당 경로를 명시했다. 시크릿 값은 조회하지 않았다.
- 노트북의 전용 local backend에서 실제 plan은 5건 추가, 수정·삭제 0건이었다. 적용은 보류했다. 시험 PKI와 Kubernetes 인증 마운트, 각 역할, 서명 ACL이다. Terraform mock은 Vault 4건, AWS 2건 통과했다. 이 결과는 백업 복구와 발급·연속 인증 검증을 대신하지 않는다.

### 16시 28분 KST 배포 전 점검

MiniPC의 인증된 Paseo 터미널에서 K3s 내부 default context, karpenter와 두 노드를 대조했다. 암호화 Enabled, reencrypt_finished, 해시 일치였다. 서버 토큰과 암호화 설정 파일은 root 0600이고 DB의 상위 경로는 root 0700이다. /run의 임시 전용 경로에 SQLite 온라인 사본을 만들고 별도 복원 사본에서 무결성 ok, 최신과 이력 포함 모두 12/12 암호화된 값을 확인했다. 임시 사본을 정리했다. 서버 전체 재구축과 과거 사전 백업의 소급 암호화는 수행하지 않았다.

- Vault와 AWS는 노트북의 분리된 local backend를 쓴다. 최초 관리자 정책 연결 후 OIDC로 전환했다. Vault는 시험과 운영의 PKI, 인증 마운트, 역할, 서명 경로를 분리한다. 운영 PKI의 최대 TTL 입력 오류를 31536000초로 수정했다. 발급된 내부 CA는 최초부터 365일이고 키를 내보내지 않았다. 두 루트 모두 실환경 계획 차이가 없으며 모의 시험은 각각 5건 통과했다.
- cert-manager v1.22.0 설치 전 공식 매니페스트 SHA-256과 서버 dry-run 47개를 확인했다. 기본 admin/edit/view에 권한을 합산하지 않고 컨트롤러 감시 범위를 karpenter로 제한했다. CRD, 웹훅과 서비스 계정 RBAC는 클러스터에 적용된다. 세 Deployment 모두 Ready다. Vault는 사설 DNS의 TLS 이름을 유지한다.
- 시험 Issuer와 Certificate Ready, 다른 SA는 Vault 403이다. 시험 인증서는 07:13:25 UTC에 두 번째 발급으로 전환됐다. 일련번호와 공개키 지문이 모두 달라졌다. 07:14:20 UTC에 같은 진단 Pod에서 새 키 쌍 일치를 확인했다. 전파 약 56초, 재시작 0회다.
- 시험 profile은 서울 가용 영역만 조회한다. 실제 session-probe가 07:15:04 UTC에 최초 세션으로 4개 영역을 조회했다. CloudTrail CreateSession의 공개 인증서 일련번호가 두 번째 발급과 일치했다. 별도 자체 서명 인증서는 AWS 403 Untrusted였다. 시험과 운영 역할 모두 IAM 시뮬레이션에서 RunInstances, CreateFleet, TerminateInstances, PassRole이 거부됐다.
- 운영 인증서 수명은 24시간, 만료 8시간 전 재발급이다. 전용 TokenReview SA의 72시간 JWT는 12시간마다 갱신하도록 구성했다. 수동 Job 실행과 갱신 이후 Issuer 로그인에 성공했다. 실제 정기 실행은 추후 확인한다. 리뷰어는 자기 SA 토큰만 발급하며 Vault는 단일 요청으로 지정 API와 CA를 유지하는 설정 갱신만 허용한다.
- MiniPC에서 고정 Dockerfile의 minimal 이미지를 빌드했다. controller --help와 helper 1.8.7 통과. OCI 가져오기 직후 태그만으로 digest를 찾지 못했다. 컨테이너 런타임에 정확한 저장소와 digest 참조를 추가한 뒤 동일한 이미지로 검사 Pod 실행에 성공했다. 외부 Registry에 게시하지 않았다.

### 16시 30분 KST 연속 인증

첫 세션의 07:30:04 UTC 만료 뒤 07:30:08에 동일한 SDK 캐시와 프로세스로 다른 일련번호의 인증서를 읽어 새로운 세션을 발급받았다. 새 만료 시각은 07:45:07이고 서울 가용 영역 4개 재조회에 성공했다. 진단 Pod UID 불변, 재시작 0회다. 컨트롤러 자체의 동작과 장기 관찰은 병합 후 별도로 판정한다.

### 최초 배포와 조회 범위 수정

#23 병합 SHA 380ecd7로 Argo CD Synced/Healthy, 컨트롤러 1/1과 워커 리소스 0개를 확인했다. 시험 AWS 리소스 4개와 시험 Pod, 인증서, Secret, Issuer, 시험 계정 및 관련 Kubernetes RBAC를 회수했다. 시험 leaf 4개를 Vault에서 폐기했다. 시험 CA와 마운트는 보존했다.

최초 Pod에서 IAM ListInstanceProfiles 권한 부족과 조직 정책의 Pricing GetProducts 거부가 반복됐다. 1.15.5 소스에서 isolatedVPC 설정이 [프로필 정리 컨트롤러 등록](https://github.com/aws/karpenter-provider-aws/blob/v1.15.5/pkg/controllers/controllers.go)과 [온디맨드 가격 갱신](https://github.com/aws/karpenter-provider-aws/blob/v1.15.5/pkg/providers/pricing/pricing.go)을 건너뛰는 것을 확인했다. 이 설정을 활성화하고 Pricing 허용도 제거한다. 따라서 기본 제공 온디맨드 가격이 오래될 수 있다. 추후 워커 실험 전 가격과 인스턴스 프로필 관리 방식을 별도로 검토한다.

### 2026-12-31 최종 컨트롤러 검증

#24 병합 ae7e075를 Argo CD가 동기화했다. 07:34:05 UTC에 시작된 MiniPC의 컨트롤러가 Ready 1/1이다. 새 Pod에서 IAM과 Pricing 접근 오류가 사라졌다. IAM 목록 권한은 추가하지 않았다. 운영 역할의 Pricing 허용 제거 후 AWS Terraform 계획 차이는 없었다. NodePool, NodeClaim, EC2NodeClass, 종료 완료 외 서울 EC2 인스턴스는 모두 0개였다.

CloudTrail의 07:34:06 UTC CreateSession 공개 인증서와 운영 CertificateRequest 발급 인증서가 일치했다. 최초 세션 만료는 07:49:06이다. 07:34:25에 DescribeInstanceTypes 조회가 성공했다. [컨트롤러의 시작 시 연결 검사](https://github.com/aws/karpenter-provider-aws/blob/v1.15.5/pkg/operator/operator.go)는 같은 API를 DryRun으로 호출해 Client.DryRunOperation을 기대한다. 검사기는 이 조합만 제외하고 별도 조회 성공을 요구한다. 실제 첫 호출 중 일반 조회는 HTTP 200 18건이고 DryRun은 1건이다.

배포 약 25시간 후 노트북의 사용자 타이머가 최초 Pod UID와 인증서 리비전 증가, 리뷰어 정기 실행, 최초 인증서 만료 이후의 AWS 세션과 EC2 조회를 검사하도록 설정했다. 노트북 세션과 VPN, AWS 조회 자격이 필요하다. 예약 자체는 통과 증거가 아니다. MiniPC에는 컨트롤러 이미지 사본과 체크섬을 별도로 보존했다.

첫 세션 만료 후 같은 Pod에서 07:49:25 UTC에 새 900초 세션이 발급됐다. 07:50:27 DescribeInstances 성공을 CloudTrail에서 확인했다. 동일 인증서와 역할을 대조했고 Pod UID는 최초와 같으며 재시작은 0회였다. 이는 컨트롤러의 세션 갱신 증거다. 실제 운영 leaf 교체는 25시간 후 검증 대상이다.
