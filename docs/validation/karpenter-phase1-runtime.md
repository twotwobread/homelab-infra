# Karpenter 후속 실험: Vault 현황과 실제 파생 이미지

2026-12-24 11:22–11:26 UTC · 기준 `develop` 55ac48c · [계획](../plans/karpenter-controller-roles-anywhere.md) · [1차 결과](karpenter-controller-roles-anywhere.md)

**결론: 실험 이미지의 controller는 1.15.5로 고정했다. helper 실행 문제는 해결했지만 운영 배포는 하지 않는다.** 12월 24일의 1.15.1 측정과 27일의 후속 비교를 구분한다. 인증서를 발급할 Vault 기능이 없고, 이미지 보안 검토와 실제 AWS 인증 시험이 남아 있다. 두 실험은 notebook의 별도 Paseo CLI 터미널에서 병렬로 시작했다. 이미지 빌드에 관리자 인증 파일이나 저장소 전체를 전달하지 않았다.

## A. 지난번 Vault 403은 왜 발생했나?

이전에는 인증 없이 관리 정보를 읽을 수 없었다. 이번에는 사용자가 지정한 로컬 JSON에서 토큰만 프로세스 메모리로 읽어 사설 Vault에 직접 HTTPS 요청했다. 서버 인증서를 검증했고, CLI 로그인 캐시를 만들지 않았다. `lookup-self` 200 및 root 정책 확인 후 관리 정보만 조회했다.

| 조회 | 결과 | 의미 |
| --- | --- | --- |
| `sys/mounts` | HTTP 200, `type=pki` 0개 | 조회한 Vault 범위에서 인증서 서명 엔진을 새로 준비해야 한다. 외부 CA의 부재를 뜻하지 않는다. |
| `sys/auth` | HTTP 200, `type=kubernetes` 0개 | 제안한 Vault Issuer의 Kubernetes 인증 경로도 미구성이다. |

기존 CA나 발급 역할을 조회할 PKI 마운트가 없었다. 엔진 활성화, 인증서 발급, 정책 변경은 하지 않았다. 관리용 root 토큰을 cert-manager에 넣어 우회하지 않는다. **관리자 보관 파일의 접근 모드가 0777**이었다. 상위 홈 경로는 0750으로 제한되나 파일 자체의 권한은 과도하다. 이후 [소유자 전용으로 제한](k3s-secret-encryption.md)했다. 과거 접근 이력은 별도 확인이 필요하다. 노출 가능성이 있다면 복구 경로를 먼저 확인한 후 관리자 자격 폐기·교체를 검토한다.

## B. helper를 포함해 이미지를 만들면 동작하는가? (최초 slim 실험)

최초 실험에서는 controller 1.15.1을 다시 컴파일하지 않고 복사했다. 현재 [Dockerfile](../../kubernetes/karpenter/runtime/Dockerfile)도 같은 방식으로 1.15.5를 사용한다. 고정 digest의 Debian bookworm-slim으로 `sh`와 동적 로더를 공급하고, upstream에서 controller와 공개 HTTPS CA bundle을 복사한다. AWS 공식 helper 1.8.7은 SHA-256을 고정한다. `linux/amd64` 실험 전용이며 arm64 배포용이 아니다.

| 시험 | 결과 | 해석 |
| --- | --- | --- |
| Docker 빌드 및 재빌드 | 성공, 로컬 `ka-runtime:phase1` | 원본과 파생 이미지의 controller SHA-256 일치. manifest `79b901ac…`, 구성 `30aa4f94…` 동일. 빌드 증명 포함 최상위 digest는 달라졌다. |
| 제한된 컨테이너 | UID:GID 65532:65532, read-only root, 모든 capability 제거, 권한 상승 및 네트워크 차단 | controller `--help` 성공. Kubernetes 연결이나 Ready 검증은 아님. |
| 실행 의존성 | helper `version` → 1.8.7, Go 시스템 신뢰 저장소 로드 성공 | 기존 로더 및 `sh` 부재 해결. AWS TLS 연결 시험은 별도다. |
| SDK 갱신 | 즉시 두 번 조회 시 동일, 4초짜리 합성 자격 만료 1초 뒤 다른 값과 연장된 만료 시각 확인 | 원본의 SDK v1.47.1, config v1.33.6, credentials v1.20.6 기반 별도 프로세스. `credential_process`가 매 실행 시 실제 helper 버전을 확인한 뒤 **테스트 코드가** 합성 값을 반환한다. 실제 `CreateSession` 성공을 의미하지 않는다. |

### 보안 검사: 기능은 통과했지만 보안 검토는 남았다

Trivy 0.77.0, 동일 DB, `--scanners vuln --severity HIGH,CRITICAL`. 패키지별 탐지 행이며 실제 악용 가능성이나 고유 취약점 개수와는 다르다.

| 이미지 | OS | controller | helper | 합계 |
| --- | --- | --- | --- | --- |
| 원본 | High 1 | High 6 | 없음 | 7 |
| 파생 이미지(첫 빌드 `d2ff8480…`) | High 11, Critical 1 | High 6 | High 1 | 19행, 고유 ID 13개 |

두 이미지의 controller 탐지 목록은 동일했다. Critical 1건은 `zlib1g` 관련 [Debian 추적 기록](https://security-tracker.debian.org/tracker/CVE-2023-45853)과 대조했다. Bookworm의 해당 소스는 문제의 contrib/minizip을 빌드하지 않으며 실험 이미지에서도 minizip 패키지가 발견되지 않았다. 적용 대상이 아닐 가능성이 있으나 자동 예외 처리하지 않았다. 나머지 결과는 공급자 패치 버전과 실제 포함 범위를 재검토한다. 파생 이미지에 셸이 들어가므로 `credential_process` 명령이 든 ConfigMap 쓰기 권한 역시 제한해야 한다.

### 현재 고정 버전(1.15.5)으로 재현하는 방법

Linux amd64, Docker BuildKit, Go(시험 1.26.11), Trivy가 있는 환경에서 저장소 루트 기준으로 실행한다. 최초 빌드와 모듈·DB 다운로드에는 네트워크가 필요하다. 실행 시험은 격리되고 실제 자격이 필요 없다.

```bash
bash kubernetes/karpenter/runtime/test.sh slim
trivy image --scanners vuln --severity HIGH,CRITICAL ka-runtime:phase1
```

첫 명령은 [테스트 스크립트](../../kubernetes/karpenter/runtime/test.sh)로 Dockerfile만 빌드 입력에 전달하고 [합성 probe](../../kubernetes/karpenter/runtime/probe.go)를 별도 마운트한다. 성공 시 `PASS unchanged controller`와 `PASS ... post-expiry refresh (synthetic)`를 출력한다. 두 번째는 실행 시점의 DB에 따라 결과가 변한다. 임시 모듈은 정리되며 로컬 이미지와 도구 캐시는 남는다.

## C. 최소 런타임으로 교체해도 갱신 경로가 동작하는가?

2026-12-24 12:07 UTC, 같은 호스트에서 `slim`과 `minimal`을 다시 빌드하고 동일한 오프라인 시험을 실행했다. 기본 타깃은 이제 `minimal`이다. 빈 파일시스템(`scratch`)에 원본 controller, helper, 공개 HTTPS CA bundle, `dash`(`/bin/sh`), 동적 로더, libc 및 libresolv를 복사한다. `sh`는 SDK에 필요해 유지하고 apt·dpkg 실행 파일과 일반 유틸리티는 제외했다. 파일만 복사하면 스캐너가 어떤 배포판의 어느 패키지인지 놓칠 수 있어 OS 정보와 `libc6`, `dash`의 실제 패키지 메타데이터·저작권 정보를 남겼다.

| 같은 조건의 비교 | slim | minimal |
| --- | ---: | ---: |
| Docker inspect Size (십진 MB, 전송량 아님) | 240.9 | 130.9 |
| Trivy 인식 OS 패키지 | 88 | 2 |
| OS High / Critical | 11 / 1 | 1 / 0 |
| controller 및 helper High | 6 + 1 | 6 + 1 |
| High·Critical 탐지 행 / 고유 ID | 19 / 13 | 8 / 6 |
| 원본 controller 일치, `--help`, UID/GID, helper 실행, CA 로딩, 합성 SDK 캐시·갱신 | 통과 | 통과 |

최소 이미지 manifest `sha256:a532f5d6d69b90904e12a242b0e10f6f5ab9d2b04065abf7658999ae7b99c41a`. `id`와 `sha256sum`이 없는 이미지에서도 동일한 조건을 확인하려고 UID/GID 검사를 probe로, controller 바이트 비교를 호스트 `cmp`로 옮겼다. 이미지에 도구를 다시 넣지 않았다.

Trivy 0.77.0의 동일 DB(07:22 UTC)를 사용했다. Debian 12.15와 두 Go 바이너리까지 양쪽 모두 탐지했다. 최소 이미지의 OS High 1건은 libc6이고 DB에 수정 버전이 표시되지 않았다. Go 의존성 7행은 수정 버전이 표시되지만 상위 제품 릴리스 반영 여부는 별도 확인해야 한다. **기능 시험은 통과했지만 운영 배포 승인이 아니다.** 실제 사설 인증서·DNS·HTTPS·CreateSession·controller 운전은 이 격리 시험에 포함되지 않는다.

재현: 위 저장소 루트에서 `bash kubernetes/karpenter/runtime/test.sh minimal`로 추가 빌드한다. DB를 한 번 준비한 후 두 로컬 태그 `ka-runtime:phase1`, `ka-runtime:phase1-minimal`에 각각 `trivy image --skip-db-update --scanners vuln --severity HIGH,CRITICAL --list-all-pkgs --format json <태그>`를 실행해 동일 DB에서 비교한다. 원본 스캔 결과는 커밋하지 않는다.

## D. 공식 버전 비교와 채택 (2026-12-27 UTC)

공식 바이너리만 교체하고 helper 1.8.7 및 Debian 런타임을 유지했다. Trivy 0.77.0, 12월 27일 07:16 UTC DB 기준으로 1.15.5와 1.16.0 최소 이미지 모두 controller High/Critical 0건, libc6와 helper에서 High 각 1건, Critical 0건이다. 공식 1.16.0 이미지 단독 검사는 두 추가 구성요소를 포함하지 않으므로 파생 이미지와 구분한다. 두 버전 모두 오프라인 갱신 시험을 통과했다.

**1.15.5 유지:** Minor 변경으로 제거되는 추가 탐지가 없다. `CVE-2026-146838`(libc6), `CVE-2026-97044`(helper의 x/net)는 자체 패치하거나 숨기지 않고 공식 릴리스를 추적한다. PR 준비 시 1.15.5 slim·minimal을 다시 빌드해 두 테스트 통과와 minimal의 동일한 탐지 2건을 확인했다. 운영 chart와 values의 1.15.1 고정은 변경하지 않았다.

## 다음 순서와 중단 조건

1. [저장 암호화 적용 결과](k3s-secret-encryption.md)와 별개로 백업 복구 및 다른 주체의 발급·마운트 권한을 확인한다.
2. 최소 런타임을 후속 후보로 삼고 libc6 및 helper 패치를 추적한다. 승인 전 Registry 게시·Helm 이미지 교체는 하지 않는다.
3. Phase 2에서 전용 Vault PKI와 Kubernetes Auth, 제한된 Issuer를 준비한다. 타 주체 발급 거부 및 자동 재발급을 검증한 뒤 Phase 3에서 Secret Volume 교체를 확인한다.
4. Phase 4–7 실인증·갱신·배포·장기 관찰은 미실행이다. Phase 8 워커 실험은 별도 승인 대상이다. 이미지 실험을 통한 운영 배포는 없다. K3s 저장 암호화는 별도 수행한 운영 변경이다.
