# Karpenter 컨트롤러 인증 운영

이 디렉터리를 통째로 적용하지 않는다. 시험용 발급과 운영 발급은 서로 다른 CA, 서비스 계정, Vault 경로, AWS 역할을 사용한다. Helm은 컨트롤러를 배포하고 인증 구성은 별도 선행 작업으로 관리한다. 워커는 배포하지 않는다.

## 새 호스트 준비 순서

1. 관리 노트북에서 homelab context와 karpenter, cert-manager, kube-system, argocd 대상 및 기존 RBAC를 확인한다. K3s 저장 암호화, 백업 보호와 복구 검사 후 진행한다. Vault 소유자는 GitHub OIDC로 로그인한다. 로컬 Terraform 상태와 보호된 백업을 확보한다.
2. render-manager.py가 출력하는 고정 release 목록을 검토한다. 새 설치라면 cert-manager namespace를 먼저 생성하고 server-side dry-run 이후 적용한다. CRD, 리더 선출 권한, 웹훅은 클러스터 범위에 영향을 준다. cert-manager는 karpenter만 감시하며 해당 노드에서 Vault TLS 이름을 확인한다.
3. Vault Terraform 루트에 클러스터 공개 CA를 전달하고 별도 마운트와 역할을 적용한다. CA가 없다면 운영 전용 karpenter-controller-pki/root/generate/internal에 한해 CN karpenter-controller-ca, RSA 3072, TTL 8760h로 한 번 생성한다. 기존 CA를 재생성하지 않는다.
4. controller-reviewer.yaml을 적용한다. 외부 Vault에 최초 reviewer를 설정할 때 cert-manager의 karpenter-controller-reviewer TokenRequest 72h 결과를 저장 없이 Vault CLI의 token_reviewer_jwt=- 표준입력으로 연결한다. 대상은 auth/karpenter-controller-kubernetes/config이며 refresh-reviewer.py와 같은 API 주소, 검증한 공개 CA와 disable_local_ca_jwt=true를 쓴다. refresh-reviewer.py를 같은 이름의 키로 갖는 karpenter-reviewer-script ConfigMap과 refresh.yaml을 cert-manager에 적용한다. 12시간마다 갱신하며 72시간 이상 중단되면 소유자가 최초 설정을 복구한다.
5. controller-issuer.yaml과 controller-certificate.yaml을 순서대로 적용해 각각 Ready를 확인한다. 다른 계정으로 서명이 가능하면 중단한다. AWS 루트에는 운영 CA 공개 인증서만 전달한다. 역할과 profile을 검토한 뒤 AWS 루트의 terraform show -json을 직접 render-config.py 표준입력에 연결하고 출력한 ConfigMap만 karpenter에 적용한다. 상태 원문을 기록하지 않는다.
6. MiniPC에서 상위 runtime/Dockerfile의 linux/amd64 minimal 빌드를 검증한다. Docker save 아카이브를 K3s ctr images import --digests로 가져오고 태그와 같은 대상에 저장소@digest 참조를 등록한다. imagePullPolicy는 Never다. 노드 재설치나 캐시 정리 후에는 이미지 복구가 필요하다. 재빌드 시 digest가 다르면 재검증 후 versions.json과 values를 함께 변경한다.
7. 시험 경로에서 파일 교체와 만료 후 AWS 조회를 확인한 뒤 컨트롤러 values를 develop에 병합한다. check-rollout.py의 첫 인수는 병합 SHA다. --uid로 기존 Pod를 고정하고 --after로 검증 시작 UTC를 지정한다. --rotated는 인증서 재발급과 리뷰어 정기 실행을 추가 검사한다. CloudTrail 수집 지연은 재조회한다.

## 실패와 회수

컨트롤러 실패 시 Git에서 replicas를 0으로 되돌리고 실제 Deployment를 확인한다. 인증 사고 시 전용 profile을 비활성화하고 이미 발급한 세션의 만료를 추적한다. 시험 리소스 정리는 시험 Pod, Certificate, 시험 Secret, Issuer와 시험용 계정에 한정한다. AWS에서 시험 역할과 신뢰 경로만 제거한다. 공유 CRD, 운영 인증서, CA 키와 K3s 암호화 설정은 보존한다.
