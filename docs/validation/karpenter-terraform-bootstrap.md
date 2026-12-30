# Karpenter 인증 IaC: Terraform 초기 검증

2026-12-30 UTC · `develop` 58e5086 기준 · Linux amd64 · 로컬 검증만 수행

## 재현 및 결과

저장소 루트에서 Terraform 1.14.x로 `./terraform/check-local.sh`를 실행한다. 최초 실행에는 Provider 다운로드를 위한 네트워크가 필요하다. `fmt -check` 후 각 루트에서 backend 초기화와 대화형 입력을 끄고 기존 잠금 파일을 읽기 전용으로 사용한다. `validate`와 지정한 mock provider 테스트만 실행하며 하나라도 실패하면 중단한다. 실제 인증 정보는 필요 없다.

- Terraform 1.14.3 공식 배포본의 SHA-256을 배포처 목록과 대조했다. 초기 설치 시 HashiCorp 서명을 확인한 Provider 버전을 각 루트의 `.terraform.lock.hcl`에 기록했다.
- [Vault](../../terraform/vault/versions.tf) 5.14.0: HTTPS 예시 허용, HTTP 및 사용자 정보 포함 주소 거부, 3/3 통과. 주소 형식 검사이며 실제 사설망 여부·TLS 연결은 미검증이다.
- [AWS](../../terraform/aws/versions.tf) 6.75.0: 12자리 계정 ID 허용, 별칭 거부, 2/2 통과. 서울 리전과 허용 계정을 선언했지만 실제 계정 일치 여부는 미검증이다.
- 두 루트 모두 포맷·구성 검증 통과. `git check-ignore`로 `.tfvars`, `.tfvars.json`, `.tfplan`, `.tfstate` 예시 경로 제외 확인. 임의 파일명은 보호되지 않으므로 로컬 산출물은 저장소 밖에 보관한다.

## 다음 변경의 조건

아직 관리 리소스와 원격 backend가 없다. 기본 로컬 state로 운영하지 않는다. 실제 import·plan·apply 전에 Vault와 AWS 각각의 state 저장 위치, 암호화·잠금·접근 권한·복구 절차와 별도 관리자 인증 경로를 확정한다. 기존 PKI·CA·Kubernetes Auth는 읽기 전용으로 확인하고 재사용 여부를 결정한다. 조회 불가를 미구성으로 판단하지 않는다.

[인증 실험 계획](../plans/karpenter-controller-roles-anywhere.md)에 따라 Vault 설정과 AWS 신뢰 관계는 Terraform, Issuer·Certificate는 Argo CD, 개인키와 인증서 갱신은 cert-manager가 관리하도록 단계별로 추가한다. CA 개인키, 워크로드 키, 임시 세션은 Terraform에 입력하지 않는다. EC2 생성·회수 실험은 자동 동기화 대상에서 제외하고 비용·시간·회수 조건을 별도 승인받는다.

후속 검증은 변경 커밋과 함께 대상·시각·버전, 실행 방법, 기대 결과와 관찰값, 실패 시 대응과 재검증 조건을 기록한다. 원본 로그·state·plan·인증 자료는 커밋하지 않는다. 이번 변경은 로컬 코드만 추가했으므로 운영 롤백은 필요 없다.
