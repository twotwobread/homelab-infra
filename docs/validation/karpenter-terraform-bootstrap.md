# Karpenter 인증 IaC: Terraform 초기 검증

2026-12-30 UTC · `develop` 58e5086 기준 · Linux amd64 · 로컬 검증만 수행

## 재현 및 결과

저장소 루트에서 Terraform 1.14.x로 `./terraform/check-local.sh`를 실행한다. 최초 실행에는 Provider 다운로드를 위한 네트워크가 필요하다. `fmt -check` 후 각 루트에서 backend 초기화와 대화형 입력을 끄고 기존 잠금 파일을 읽기 전용으로 사용한다. `validate`와 지정한 mock provider 테스트만 실행하며 하나라도 실패하면 중단한다. 실제 인증 정보는 필요 없다.

- Terraform 1.14.3 공식 배포본의 SHA-256을 배포처 목록과 대조했다. 초기 설치 시 HashiCorp 서명을 확인한 Provider 버전을 각 루트의 `.terraform.lock.hcl`에 기록했다.
- [Vault](../../terraform/vault/versions.tf) 5.14.0: HTTPS 예시 허용, HTTP 및 사용자 정보 포함 주소 거부, 3/3 통과. 주소 형식 검사이며 실제 사설망 여부·TLS 연결은 미검증이다.
- [AWS](../../terraform/aws/versions.tf) 6.75.0: 12자리 계정 ID 허용, 별칭 거부, 2/2 통과. 서울 리전과 허용 계정을 선언했지만 실제 계정 일치 여부는 미검증이다.
- 두 루트 모두 포맷·구성 검증 통과. `git check-ignore`로 `.tfvars`, `.tfvars.json`, `.tfplan`, `.tfstate` 예시 경로 제외 확인. 임의 파일명은 보호되지 않으므로 로컬 산출물은 저장소 밖에 보관한다.

## 초기 제안과 후속 결정

초기 검증 당시 관리 리소스와 원격 backend는 없었다. 2026-12-31 운영자 결정에 따라 단일 관리 노트북에서 local backend로 시작한다. S3를 생성하지 않는다. Vault와 AWS는 저장소 밖의 별도 디렉터리를 사용한다. 기존 PKI·CA·Kubernetes Auth는 읽기 전용으로 확인하고 재사용 여부를 결정한다. 조회 불가를 미구성으로 판단하지 않는다.

[인증 실험 계획](../plans/karpenter-controller-roles-anywhere.md)에 따라 Vault 설정과 AWS 신뢰 관계는 Terraform, Issuer·Certificate는 Argo CD, 개인키와 인증서 갱신은 cert-manager가 관리하도록 단계별로 추가한다. CA 개인키, 워크로드 키, 임시 세션은 Terraform에 입력하지 않는다. EC2 생성·회수 실험은 자동 동기화 대상에서 제외하고 비용·시간·회수 조건을 별도 승인받는다.

후속 검증은 변경 커밋과 함께 대상·시각·버전, 실행 방법, 기대 결과와 관찰값, 실패 시 대응과 재검증 조건을 기록한다. 원본 로그·state·plan·인증 자료는 커밋하지 않는다. 이번 변경은 로컬 코드만 추가했으므로 운영 롤백은 필요 없다.

### 로컬 상태 운영

관리 노트북의 저장소 루트에서 Vault CLI로 소유자 OIDC 로그인한 뒤 아래 설정으로 계획을 확인한다. 로그인 시 로컬 브라우저 콜백을 사용하고 토큰 출력은 생략한다. Vault 주소는 검증한 사설 HTTPS 주소로 설정한다. 별도의 토큰 환경변수를 사용하지 않는다.

```bash
set -eu
umask 077
unset VAULT_TOKEN
export TF_VAR_vault_address="${VAULT_ADDR:?}"
vault login -no-print -method=oidc role=homelab-owner
state="$HOME/.local/state/homelab-infra/terraform/vault"
mkdir -p "$state"
export TF_DATA_DIR="$state/data"
terraform -chdir=terraform/vault init -input=false -lockfile=readonly -backend-config="path=$state/terraform.tfstate"
terraform -chdir=terraform/vault plan -input=false
```

초기화는 고정된 Provider와 외부 경로를 사용하며 계획은 변경을 적용하지 않는다. AWS는 별도 aws 하위 디렉터리를 사용한다. 로컬 상태에는 자체 암호화가 없다. 노트북에서 단일 작성자와 기본 잠금을 유지하고 디렉터리 0700, 파일 0600으로 제한한다. 상태가 생성되면 변경 전후 보호된 사본을 별도로 보존한다. 분실·불일치 시 적용을 멈추고 마지막 사본의 lineage와 serial 및 실제 리소스를 대조한다. 다른 worktree에서 빈 상태로 재생성하지 않는다.

실제 구성에서는 Vault 계획에 TF_VAR_reviewer_ca로 검증한 kube-root-ca.crt의 공개 PEM을 제공한다. AWS에는 사전에 확인한 TF_VAR_account_id와 Vault의 karpenter-controller-pki/cert/ca 공개 인증서를 TF_VAR_controller_ca_pem으로 제공한다. 시험용 TF_VAR_test_ca_pem을 생략하면 시험 AWS 리소스가 제거 대상이 된다. 변경 계획에서 운영 anchor, profile, role과 ACL 변경 유무를 확인한다. 공개 CA 교체도 기존 신뢰 관계를 변경하므로 임의로 교체하지 않는다.
