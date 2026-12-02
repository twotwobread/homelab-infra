# 중앙 Argo CD와 Karpenter 연결 준비

## 관리 경계

`homelab-infra`가 Argo CD 설치·복구와 Application/AppProject 선언을 관리한다. `ai-homelab`은 소개 인덱스로 유지한다. Helmfile은 도입하지 않는다. 공식 Karpenter Helm chart 하나가 CRD/controller/RBAC를 제공하고, Argo CD가 이를 렌더·동기화한다. 별도 karpenter-crd release로 같은 CRD를 중복 소유하지 않는다.

## 설치 전 읽기 전용 확인

후속 설치 승인을 받아 Argo CD 설치를 완료했다. 현재 결과와 남은 인증·연결 작업은 [설치 검증 기록](../validation/argocd-install.md)을 따른다. 아래는 설치 전 상태다.

notebook WSL에서 지정 kubeconfig의 `homelab` context를 확인한 뒤 모든 조회에 context와 `argocd` namespace를 명시했다. kubeconfig 원문이나 Secret은 출력하지 않았다.

- `argocd` namespace: NotFound.
- `applications.argoproj.io`: 리소스 타입 없음.
- 전체 namespace Deployment/StatefulSet 이름 조회: kube-system의 coredns, local-path-provisioner, metrics-server, traefik만 확인.

이 증거 범위에서는 기존 Argo CD 설치를 찾지 못했다. 따라서 기존 설치에 연결 완료한 상태가 아니다. minipc 호스트 접속은 하지 않았고, 설치·운영 변경도 하지 않았다.

## 로컬 선언

- `kubernetes/argocd/projects/homelab-infra.yaml`: 허용 소스를 실제 homelab-infra Git URL과 공식 OCI Helm 저장소로 제한. Karpenter chart에 필요한 종류만 허용. chart가 kube-system에 karpenter-dns Role/RoleBinding을 생성하므로 해당 namespace도 허용한다. AppProject는 이름별 RBAC 제한을 제공하지 않으며 cluster role/CRD 배포는 강한 권한이다. 이 프로젝트의 쓰기 권한은 인프라 운영자로 제한해야 한다.
- `kubernetes/argocd/applications/karpenter.yaml`: chart 1.15.1 + Git values multi-source. values 소스에는 path를 넣지 않아 추가 manifest가 생성되지 않게 한다. CRD 포함, ServerSideApply 사용.
- `kubernetes/argocd/applications/karpenter-workers.yaml`: workers Kustomize 경로만 연결.
- `kubernetes/karpenter/workers/`: 기존 정적 NodeClass/NodePool 이동. cpu=0 유지.
- `kubernetes/karpenter/tests/`: namespace와 테스트 Pod 이동. 어떤 Application도 이 경로를 참조하지 않는다.
- `kubernetes/karpenter/poc/kustomization.yaml`: 기존 로컬 검사 호환용 집합이며 Argo CD에 연결하지 않는다.

모든 Application은 수동 sync만 허용하는 설정이며 automated/prune/self-heal과 cascading deletion finalizer를 선언하지 않았다. 이는 수동 prune/delete까지 차단하는 보안 장치는 아니다. 운영 권한·삭제 승인 절차가 별도로 필요하다. controller는 replicas=0, Git revision은 `REPLACE_WITH_APPROVED_COMMIT_SHA`이므로 아직 배포 불가 초안이다.

같은 worktree에 별도 작성된 `poc/render.py`, `bootstrap.py` 등은 그대로 보존했다. GitOps에서는 해당 renderer 생성물을 사용하지 않는다. 특히 시크릿 파일 저장 방식과 현재 사용자 제약의 충돌은 별도 리뷰 대상이며, 이 작업에서 승인/검증하지 않았다. 두 구성을 동시에 배포하지 않는다.

## PR 머지 후 첫 설치 절차

이번 PR의 완료 범위는 설치 원본과 안전한 GitOps 선언을 Git에 기록하는 것이다. **머지 자체가 자동 배포를 실행하지 않는다.** 첫 설치는 `karpenter` controller Application만 대상으로 하며 workers Application과 테스트 Pod는 등록/적용하지 않는다.

1. `develop`에 머지된 전체 commit SHA와 해당 commit의 values 파일을 확인한다. 로컬 worktree 이름은 Git 저장소 이름이 아니며 실제 URL은 `https://github.com/twotwobread/homelab-infra.git`이다.
2. 공식 OCI Helm 저장소 및 Git 접근을 Argo CD에서 확인한다. Git이 private이면 승인된 읽기 전용 인증 공급이 선행되어야 한다. UI 로그인은 OIDC 준비 전까지 비활성 상태이며 이를 위해 임시로 admin/anonymous를 켜지 않는다.
3. 다음 로컬 명령으로 controller Application만 렌더한다. `MERGED_SHA`는 실제 승인된 40자리 소문자 SHA다. renderer는 형식만 검사하며 머지 여부/원격 파일 존재를 보장하지 않는다. 출력에는 비밀값이 없다.

   ```bash
   python3 kubernetes/argocd/render-karpenter-application.py --revision "$MERGED_SHA"
   ```

4. 승인된 관리 세션에서 대상 context/namespace를 재확인한 뒤 AppProject와 위 Application을 등록한다. worker 선언을 포함하는 디렉터리 전체 apply는 하지 않는다.
5. 비교 결과가 기대한 CRD/controller/RBAC만 포함하는지 확인하고 첫 수동 Sync를 수행한다. prune은 사용하지 않는다. OCI chart 버전은 1.15.1이고 Git values는 승인 commit에 고정된다.
6. CRD Established와 Deployment replicas=0, Karpenter Pod/NodeClaim 부재를 확인한다. 이는 **설치 리소스 확인**이며 controller 정상 기동 완료가 아니다. AWS 인증/실제 endpoint와 별도 승인 없이 replica를 올리지 않는다.

후속 Application revision 변경도 관리 선언에 기록한다. 첫 PR이 자기 자신의 머지 SHA를 미리 포함할 수 없으므로 placeholder는 의도적이며, 머지 후 실제 고정 SHA 반영은 후속 변경으로 관리한다. 자동 sync·브랜치 추적은 이번 범위가 아니다.

## 다음 승인 지점

1. Argo CD의 지원되는 고정 버전/chart/digest, 사설 UI 접근, 인증/RBAC, credential 공급, 복구 방식을 먼저 선정하고 로컬 렌더한다. 아직 Argo CD 자체 설치 manifest는 작성하지 않았다. multi-source 외부 Git values를 지원하는 버전이 필요하다.
2. 클러스터 변경 승인을 받은 뒤 Argo CD를 설치한다. 공개 ingress·TLS 우회·기본 관리자 자격 증명 출력은 하지 않는다. 초기 bootstrap 이후 같은 리소스를 Helm CLI와 Argo CD가 중복 관리하지 않도록 소유권을 결정한다.
3. 공식 `public.ecr.aws/karpenter`를 `type=helm`, `enableOCI=true`로 Argo CD에 등록한다. Git이 private이면 기존 승인된 방식으로 읽기 전용 인증을 연결한다. credential 원문을 Git/인자/로그에 넣지 않는다. 이번 작업에서는 저장소 등록을 하지 않았다.
4. 코드 리뷰·commit·push 후 두 Application의 Git revision을 실제 승인 commit으로 바꾼다. chart의 AppProject 허용 종류와 실제 렌더를 대조한다.
5. AppProject와 Application을 승인 후 등록하고 diff 확인. Karpenter를 먼저 수동 sync한다. controller 인증이 준비될 때까지 replicas=0이며, 이 상태는 controller 정상 기동 검증이 아니다.
6. CRD Established와 controller 정상 기동 확인 후 workers를 별도 sync한다. 두 Application 사이의 순서는 자동 보장되지 않는다. 현재 AMI/네트워크 placeholder와 bootstrap gate가 해소되기 전 workers를 sync하지 않는다.
7. EC2 생성은 별도 비용·시간·정리 승인 후 한도 개방 및 테스트 Pod로 수행한다. 중단 때 먼저 수요 제거/한도 0, 정상 회수까지 controller와 IAM 유지. 수동 sync도 한도를 되돌릴 수 있으므로 중단 기간 sync를 금지한다.

CRD 삭제는 관련 CR 전체에 영향을 주므로 정상 정리 수단으로 쓰지 않는다. Application 삭제는 non-cascade만 허용하는 운영 절차를 두고, 수동 prune/CRD 삭제는 별도 영향 검토를 거친다.

## 로컬 검증

저장소 루트에서 실행한다. 첫 명령은 네트워크/API 호출 없이 YAML 계약과 Kustomize 결과를 확인한다. 두 번째는 공개 upstream chart/CRD만 다운로드한다.

```bash
python3 kubernetes/argocd/validate-local.py
bash kubernetes/karpenter/check-local.sh
```

Helm이 PATH에 없으면 `HELM_BIN=/absolute/path/to/helm`을 지정한다. 기대 결과는 PASS이며, Argo CD reconciliation·repository 인증·admission·운영 설치 성공을 의미하지 않는다.

근거: [Argo CD multi-source와 외부 values](https://argo-cd.readthedocs.io/en/stable/user-guide/multiple_sources/). 후속 설치에서 Argo CD v3.6.4 CRD를 대상으로 AppProject/Application의 server dry-run까지 통과했다. 실제 Application 등록·reconciliation은 미실행이다.
