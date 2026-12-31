# Ubuntu 24.04 amd64 일회용 빌더

[오프라인 설치](README.md)와 같은 가입 도구 및 마운트 유닛을 별도 일회용 EC2 이미지에 넣는 경로다. 렌더러는 외부 통신 없이 raw user-data만 출력한다. builder.sh.in은 템플릿이므로 직접 실행하지 않는다. 렌더 결과도 빌더 외부에서 실행하지 않는다.

## 입력과 범위

승인된 Canonical Ubuntu 24.04 amd64 새 EC2와 /dev/sda1 암호화 8 GiB gp3 루트 한 개만 대상으로 한다. 시작 담당자가 IMDSv2 필수, hop limit 1, 인스턴스 프로파일·SSH 키 없음, 진입 트래픽 차단, 종료 시 stop, 실행 ID와 독립 회수 기한을 확인한다. 워커용 AMI의 실제 RootDeviceName도 /dev/sda1인지 확인한다. EC2 시작·AMI 생성·회수 권한을 빌더에 넣지 않는다.

이 디렉터리에서 아래 명령을 사용한다. ACCOUNT는 12자리 대상 계정, CA는 독립 검증된 공개 K3s CA의 소문자 64자리 SHA-256이다. RUN은 이번 실행에만 사용하는 1~64자의 영숫자·밑줄·하이픈 조합이다. OUT은 저장소 밖의 새 파일 경로다. -B는 바이트코드 파일 저장을 생략한다. 렌더 성공 시 최대 16,384바이트의 셸 파일이 생성된다. 명령 종료 코드와 파일 크기를 확인하고 실패한 출력은 사용하지 않는다.

```sh
python3 -B render_builder.py --account "$ACCOUNT" --ca-sha256 "$CA" --run "$RUN" > "$OUT"
```

[고정 배포본](README.md) 3개의 SHA-256을 각각 검증한 뒤에만 실행 파일을 설치한다. AWS CLI의 공식 서명 검토는 고정값을 채택한 시점의 사전 검증이다. 빌더는 배포본 해시를 대조한다. K3s, Tailscale, AWS CLI의 버전과 설치된 실행 파일 해시를 확인하고 Tailscale 기본 환경 파일 및 메모리 전용 설정을 배치한다. swap과 코어 덤프를 제한하며 빌더에서는 워커와 Tailscale 서비스를 시작하지 않는다.

## 종료 판정

cloud-final.service가 종료된 후 별도 일회용 systemd 작업이 cloud-init 실행 기록, 기존 machine-id, SSH 호스트 키와 인스턴스별 스크립트를 정리한다. 디스크 동기화 후 콘솔에 정확한 한 줄 `HOMELAB_BUILD_OK RUN`을 출력하고 전원을 끈다. 이 문자열은 실행 구분용이며 암호학적 서명을 제공하지 않는다. 해당 실행 ID의 콘솔 성공 기록과 실제 stopped 상태를 모두 확인한 후에만 AMI 생성 후보로 사용할 수 있다.

`HOMELAB_BUILD_FAILED RUN stage`, 표식 누락, 기한 초과, 예상과 다른 인스턴스 상태에서는 AMI 생성을 중단하고 승인된 외부 회수 절차를 따른다. OS의 poweroff만으로 EC2·EBS 회수 완료를 판단하지 않는다.

이 디렉터리에서 `python3 -B -m unittest -v test_builder`를 실행하면 렌더링, 셸 구문, 고정값, 입력 거부, 유닛과 합성 ZIP 전달 검사가 수행된다. 실제 Ubuntu 부팅 및 cloud-init 재실행 검증은 별개다. 첫 워커에서 이전 빌더 스크립트 재실행이 없고 새 userData만 소비됐는지 확인한다.
