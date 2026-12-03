# Karpenter controller 상시 인증: IAM Roles Anywhere

## 목표와 범위

홈랩에 inbound를 추가하지 않고 minipc의 controller가 만료되는 AWS 자격을 자동으로 다시 받는다. K3s API·Vault는 사설로 유지하고 K3s issuer, 워커 profile, Tailscale 가입 경로는 바꾸지 않는다. 이 문서는 설계 제안이다. #19의 고정 STS 환경변수는 대체 대상으로, 현재 상태로 머지하지 않는다.

## 조사 결과

- 지정 `homelab` context, `karpenter` namespace에서 Deployment의 desired replicas는 0이었다. cert-manager의 Certificate/ClusterIssuer CRD는 발견되지 않았다. 저장소의 `auth/vault/`에는 Vault 배포 예시와 정책·시크릿 발행 도구는 있으나 PKI 발급·교체 선언은 확인되지 않았다.
- TLS 검증을 유지해 Vault 엔진·인증 마운트 메타데이터 조회를 시도했으나 확인하지 못했다. **기존 사설 CA가 없다는 뜻이 아니다.** 시크릿·키·인증서·토큰 발급이나 본문 조회는 하지 않았다.
- 기존 워커 검증과 같은 AWS 계정의 서울 리전에서 Roles Anywhere trust anchor와 profile 목록은 각각 0개였다. 이는 기존 IAM role이나 다른 리전의 자원에 대한 판정이 아니다.
- [AWS 리전 표](https://docs.aws.amazon.com/general/latest/gr/rolesanywhere.html)에 서울 HTTPS endpoint가 있다. [AWS credential helper](https://docs.aws.amazon.com/rolesanywhere/latest/userguide/credential-helper.html)는 `credential_process`와 함께 쓰면 SDK가 필요할 때 helper를 호출해 임시 자격을 갱신한다. helper는 **인증서 자체를 갱신하지 않는다**. 고정된 Karpenter 이미지/SDK에서의 실제 동작은 미검증이다.

## 설계 결정

**경로:** controller의 AWS SDK → 로컬 `aws_signing_helper credential-process` → X.509로 요청 서명 → 서울 Roles Anywhere `CreateSession`(outbound TLS) → controller role 임시 자격 → AWS API. AWS는 등록된 trust anchor로 서명을 확인한다. 홈랩 CA에 접속할 필요가 없고 공개 OIDC/JWKS나 공개 CRL URL도 운영하지 않는다.

1. **인증서의 주인을 제한한다.** 기존 사설 CA의 전용 발급 경로를 우선 검토한다. K3s 서버·Vault TLS 인증서나 워커 키는 재사용하지 않는다. 가능하면 controller 전용 intermediate CA를 anchor로 등록하고 전용 profile에는 controller role 하나만 연결한다. role은 `rolesanywhere.amazonaws.com`을 신뢰하되 `aws:SourceAccount`, 정확한 trust anchor `aws:SourceArn`, 발급 정책으로 고정한 인증서 subject/issuer 속성을 함께 제한한다. 동일 CN을 다른 주체가 신청할 수 없어야 한다. AWS의 role 신뢰와 EC2 작업 허용 정책은 별개다. 첫 인증 검증은 조회 권한만으로 시작하며 워커 생성·회수 권한은 별도 승인한다. [AWS trust model 및 인증서 요구사항](https://docs.aws.amazon.com/rolesanywhere/latest/userguide/trust-model.html)
2. **두 가지 갱신을 분리한다.** Pod의 AWS 세션은 SDK가 갱신한다. 별도 사설 발급 경로가 leaf 인증서를 만료 전에 재발급한다. Vault PKI를 쓴다면 controller 전용 발급 주체를 제한된 Kubernetes 신원에 매핑하고, Pod 쪽에서 키와 CSR을 생성하여 CA에는 CSR만 전달하는 방안을 우선 검증한다. 키·인증서 전달은 메모리 볼륨 또는 비추출형 키를 후보로 두고 소유권·읽기 권한과 키/인증서 쌍의 원자적 교체를 확인한다. Pod 재생성 시 재발급할 수 있어야 한다. CA 개인키, 운영자 Vault 토큰, 장기 AWS 키는 Pod에 주지 않는다.
3. **chart에 연결한다.** 고정 버전·검증된 digest/checksum의 helper를 읽기 전용 실행 경로에 제공한다(검증된 init 이미지에서 공유 볼륨으로 복사하는 방안). 비밀 없는 AWS config를 mount하고 `AWS_CONFIG_FILE`과 profile을 지정한다. `credential_process`에는 인증서·키 참조 경로 및 anchor/profile/role ARN만 넣는다. #19의 세 AWS credential 환경변수를 제거해 SDK가 static credentials를 먼저 선택하지 않도록 한다. IMDS fallback은 계속 끈다. helper stdout은 SDK 입력이지 사람용 로그가 아니다. `update`의 디스크 credential 파일, `serve`의 credential HTTP 서버는 도입하지 않는다.
4. **폐기에도 공개 URL을 쓰지 않는다.** CA 폐기 목록(CRL)은 승인된 관리자가 AWS로 import/update하는 경로를 설계한다. AWS가 홈랩의 CRL 배포 URL을 조회하는 방식은 선택하지 않는다. CRL 반영·만료 경보, 긴급 profile/anchor 비활성화 담당자를 정한다. 폐기·비활성화는 이미 발급된 AWS 세션의 즉시 소멸을 뜻하지 않으므로 세션 TTL과 필요 시 role 세션 차단 절차도 정한다.

## 작업 순서와 완료 기준

| 순서 | 결과물·검증 | 실패 시 |
| --- | --- | --- |
| 1. 사설 CA 재사용성 확인 | 승인된 관리 세션으로 issuer 존재·leaf 발급 제한·TTL·CSR 서명·CRL·담당자를 메타데이터로 확인. Vault Kubernetes auth 사용 시 reviewer의 사설 API 도달성과 전용 신원 바인딩 확인 | 기존 경로가 없으면 dedicated intermediate/발급 자동화 구축 여부부터 결정. AWS Private CA 등 유료 대안은 자동 선택하지 않음 |
| 2. 로컬 패키징 검증 | 정확한 controller 이미지의 OS/arch·UID에 맞는 helper 실행 확인, 합성 자격 provider로 SDK 재호출 확인. Helm 렌더에서 static Secret 참조 제거, 호스트 키·AWS credential 파일·공개 서비스 없음 확인 | 실행/권한/키 보호 방식이 입증될 때까지 #19 Draft 유지 |
| 3. 승인된 신뢰 경로 시험 | 별도 승인 후에만 IAM/anchor/profile 및 PKI 설정. 제한된 진단 신원으로 올바른 subject만 조회 성공, 다른 주체 거부. 비밀 출력 없이 감사 이벤트와 성공 시각 확인 | 발급 정책/신뢰 조건을 넓혀 우회하지 않고 원인 수정 |
| 4. controller-only rollout | worker Application 미등록 및 NodePool/NodeClaim 0 확인 후 승인된 Git 변경을 자동 Sync. 동일 Pod UID·재시작 수 유지 상태에서 **첫 AWS 세션 만료 이후에도** 새 CreateSession과 controller의 AWS 조회 성공 확인. 별도로 leaf 교체 후 재발급·조회 및 Pod 재생성 후 재인증 확인 | 갱신 실패·예상 외 자원 생성 시 중단. 워커가 없는 상태에서 Git replicas=0 복원, 전용 profile/발급 경로만 차단. 공유 CA·CRD 삭제 금지 |

**현재 진행 조건:** 1단계에서 사용 가능한 CA와 자동 재발급 책임자가 확인되어야 구현 방식을 확정한다. 연구와 로컬 검증은 AWS 생성 자원 0개를 전제로 한다. 운영 PKI/IAM/K3s 변경, 진단 Pod·인증서 발급, 유료 자원은 범위·비용·중단·정리 기준을 제시해 별도로 승인받는다. 세션 만료 후 반복 조회와 leaf 교체까지 통과하기 전에는 상시 인증 성공으로 판정하지 않는다.
