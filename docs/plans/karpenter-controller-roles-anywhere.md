# Karpenter controller 상시 인증 실험 계획

목표는 사설 K3s에서 controller 1개가 워커 없이도 AWS를 조회하고, 최초 세션과 인증서가 모두 만료된 뒤에도 같은 Pod에서 계속 동작하는 것이다. Phase 0–7은 controller 전용, **Phase 8은 별도 승인 전 실행 금지**. 유료 자원·공개 endpoint·worker Application·NodePool·NodeClaim 생성, 기존 공유 CA 교체나 파괴적 장애 주입은 범위 밖이다. 계획 머지 단계에서는 replicas=0을 유지한다.

## 신뢰 및 배포 경로

- MiniPC에는 EC2 Instance Profile/IMDS가 없다. ARN만으로 STS AssumeRole을 호출할 수 없고 현재 K3s issuer는 사설이다. K3s issuer 변경 대신 전용 사설 CA 공개 인증서를 서울 Roles Anywhere trust anchor에 등록한다. CA 개인키는 Vault에서 내보내지 않는다. AWS에는 공개 URL이 필요 없다.
- 기존 Vault PKI 우선. [Vault Issuer](https://cert-manager.io/docs/configuration/vault/)가 전용 Kubernetes 신원으로 제한된 CSR 서명 경로에만 접근한다. Vault에서 발급 가능한 이름을 제한하고, Kubernetes에서도 타 주체의 Certificate/CertificateRequest·Issuer 생성 및 승인, Secret 읽기·Pod 마운트를 통제한다. Issuer 신원만으로 요청 Pod의 소유권이 증명되지는 않는다.
- [Certificate](https://cert-manager.io/docs/usage/certificate/) → `karpenter/karpenter-controller-identity` Secret (`tls.crt`, `tls.key`). 유효기간 24h, 만료 8h 전 재발급, `rotationPolicy: Always`는 후보값. 실제 TTL·체인·서명 용도를 확인한다. Secret 원본·백업 보호가 입증돼야 한다. 불충분하면 중단 후 CSI 방식 재검토. [Secret Volume](https://kubernetes.io/docs/concepts/configuration/secret/#using-secrets-as-files-from-a-pod)은 디렉터리 전체를 읽기 전용으로 연결한다. `subPath`와 키 환경변수는 금지한다.
- controller chart `1.15.1`에서 고정·검증된 helper와 비밀 없는 AWS config를 제공한다. `AWS_CONFIG_FILE` → `credential_process` → [AWS helper](https://docs.aws.amazon.com/rolesanywhere/latest/userguide/credential-helper.html)가 파일을 다시 읽어 CreateSession 요청에 서명한다. SDK가 임시 자격을 캐시·갱신한다. 정적 STS 환경변수는 제거하고 IMDS는 끈다. Git·로그·명령 인자에 키나 토큰 원문을 넣지 않는다. helper 출력은 SDK 전용이다.
- [신뢰 정책](https://docs.aws.amazon.com/rolesanywhere/latest/userguide/trust-model.html)은 Roles Anywhere 서비스 주체, 계정·anchor ARN 및 발급자·subject 속성을 제한한다. 전용 profile에는 조회 전용 controller role만 연결한다. Worker role·관리자 자격을 재사용하지 않는다. 세션 1h는 후보값이며 시험은 서비스 허용 범위에서 단축한다.

## 단계별 통과 조건과 실패 시 조치

대상은 notebook의 지정 kubeconfig, `homelab` context, `argocd` 및 `karpenter` namespace다. 단계마다 시각·대상 버전·관찰값·문제·실제 우회와 제안·재검증 조건을 기록한다. 선행 조건 실패 시 독립된 로컬 검증 외 후속 변경을 보류한다.

| Phase | 검증 방법 및 합격 증거 | 실패 시 대응 |
| --- | --- | --- |
| 0. 사전 조사 | Vault PKI·auth·issuer·TTL·CRL 메타데이터와 사설 TLS, K3s Secret 암호화·백업·RBAC, cert-manager 호환성, Argo/worker 및 서울 AWS 기준선 확인 | 접근 실패를 리소스 부재로 해석하지 않는다. 관리 경로 복구 후 재조회 |
| 1. 로컬 | chart digest 확인 후 helper·config·Secret mount를 렌더한다. 실제 이미지 UID/arch로 helper 실행, 동일 SDK에서 합성 provider 캐시·만료 후 재호출 검증 | chart 미지원 시 고정 파생 이미지나 선언적 패치 비교. CLI 성공만으로 SDK 통과 판정 금지 |
| 2. 발급 | 사설 Vault Issuer와 테스트 Certificate Ready, 자동 재발급 후 serial·공개키 지문 변화 및 타 신원 발급 거부 | 발급 정책을 넓히지 않고 issuer 인증·TTL·승인 경로 점검 |
| 3. 파일 교체 | 제한된 진단 Pod에서 Secret 갱신 후 파일 반영 지연 측정, 키 쌍 일치, UID·restart 불변 | subPath·권한·kubelet 전파와 파일 교체 경합 확인 |
| 4. AWS 인증 | 전용 anchor/profile/role로 CreateSession 및 허용된 EC2 조회 성공, 오인증서 거부. 생성 권한 없음은 정책으로 검증 | 체인·시간·속성 매핑·신뢰 조건 확인. 권한 확장 우회 금지 |
| 5. 연속 갱신 | 동일 프로세스에서 최초 세션 만료 후 조회와 새 세션 확인. leaf 교체 후 새 serial로 세션 발급도 별도 확인 | 기존 캐시 성공과 구분, 실패하면 rollout 금지 |
| 6. 배포 | 0–5 통과 후에만 #19 고정 STS 제거·리뷰·머지. develop SHA 자동 Sync, 1/1 Ready, 동일 Pod에서 만료 후 controller 자체 조회, 워커·NodeClaim 0 | Git replicas=0 복원 후 실제 반영 확인. 공유 CRD 삭제 금지 |
| 7. 운영 | 24–48h 관찰과 실제 교체 이벤트 기록. 이후 별도 Pod 재생성 복구, 갱신 실패 경보·제한된 시험 신원 폐기 확인 | CRL 갱신·전용 profile 차단 및 기존 세션 잔여 수명 관리. 진단 리소스 정리 확인 |
| 8. 별도 승인 | 비용·시간·회수 조건 재승인 후에만 단일 서울 CPU 워커 생성·가입·통신·회수 | 이번 실행에서는 시작하지 않음 |
