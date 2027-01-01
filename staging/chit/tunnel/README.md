# Chit 수동 터널 후보

## route

이 디렉터리에서 `python3 render.py "$CHIT_HOST" "$TUNNEL_UUID"`를 실행하면 운영자가 지정한 소문자 DNS 호스트 하나와 터널 UUID로 chit-prod의 ConfigMap과 Deployment를 표준 출력에 렌더링한다. kubectl kustomize는 로컬 파일을 처리하며 설정이 바뀌면 ConfigMap 이름과 Pod 참조가 함께 바뀐다. 첫 ingress 규칙은 진단 경로와 하위 경로를 404로 처리한다. 경로 정규화 차이를 줄이기 위해 중복 슬래시, 점 세그먼트, 역슬래시, 퍼센트나 세미콜론이 있는 매칭 경로도 거부한다. 다음 규칙만 내부 API로 전달하며 마지막 규칙은 404다. [Cloudflare 설정과 규칙 검사](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/local-management/configuration-file/)

## isolation

외부 공급자가 chit-prod의 chit-tunnel-credentials Secret에 해당 터널 전용 credentials.json 키를 제공한다. 터널 관리용 계정 인증서와 DNS 편집 권한은 Pod에 필요하지 않다. 자격 원문·생성 YAML·실제 입력은 Git, 셸 인수와 로그에 저장하지 않는다. 진단 포트 2000은 kubelet readiness용이다. 이 후보는 Service나 공개 진단 경로를 만들지 않는다.

로컬 Docker에 deployment.yaml의 고정 이미지를 준비한 뒤 이 디렉터리에서 Python 3, PyYAML, kubectl로 `python3 verify.py`를 실행한다. 호스트를 위치 인수로 주면 해당 이름을 사용한다. 합성 UUID로 렌더하고 네트워크를 차단한 컨테이너에서 실제 ingress validate와 rule을 실행한다. 기대 결과는 OK, 지정 호스트의 일반 요청만 내부 API, 나머지 시험 요청은 404다.

## release

1. 별도 승인 환경에서 독립 검증 후 실제 API 릴리스 digest, chit-prod API Ready, 내부 Service의 엔드포인트와 합성 조회 성공을 확인한다. 내부 검증 전에는 DNS 변경과 터널 배포를 보류한다.
2. 승인된 context·namespace·터널 UUID·단독 호스트 소유권, 외부 Secret 공급, 접근 제어와 egress를 확인한다. 수동 배포 승인 후 렌더 결과에 서버 dry-run과 diff를 수행하고 후보 두 객체만 반영한다. 커넥터 Ready를 확인한 다음 DNS 변경 승인 범위 안에서 해당 호스트만 연결하고 정상 요청 및 진단 404를 확인한다.
3. 회수 시 해당 DNS 레코드를 철회하고 전용 Deployment를 중지해 캐시된 접근도 끊는다. 연결 종료, 외부 접근 중단과 내부 API 정상 응답을 확인한다. 전용 Deployment와 생성한 ConfigMap을 제거하고 공급자 재생성을 중지한 뒤 전용 Secret을 제거한다. 터널 소유자는 다른 소비자가 없는지 확인하고 전용 터널 및 자격을 폐기한다.
