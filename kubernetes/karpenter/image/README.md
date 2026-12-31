# 단일 워커용 오프라인 이미지 구성

[워커 가입 후보](../bootstrap/README.md)에 필요한 파일을 Ubuntu 24.04 amd64의 새 루트 파일시스템에 설치한다. 이 단계에서는 이미지 생성, 패키지 다운로드, chroot, 데몬 실행, 외부 API 호출을 하지 않는다.

## 준비

- 빌더는 Python 3.11 이상을 갖춘 Linux다. 빌더가 단독 소유하고 다른 프로세스가 변경하지 않는 별도의 신뢰할 수 있는 오프라인 이미지 경로를 준비한다. 실제 이미지의 파일 소유자는 root여야 한다. 기존 노드의 디스크를 재활용하지 않는다. 루트 아래에 /proc, /dev 등 다른 마운트를 연결하지 않는다. fstab에는 루트와 부트 파티션만 허용한다. swap과 코어 덤프는 별도로 끈다.
- 이미지에 Python 3.12, systemd, findmnt, iproute2, CA 인증서와 [가입 도구의 고정 버전](../bootstrap/README.md)을 미리 준비한다. /usr/bin/python3은 python3.12 상대 링크여야 한다. 검증 대상 4개 경로에는 소유자 실행 권한이 있는 실제 ELF 파일을 둔다. AWS CLI v2는 예외로 공식 배포본의 서명을 검증한 후 dist 전체를 /opt/homelab/aws/dist에 보존하여 배치하고 /usr/local/bin/aws에서 정확히 ../../../opt/homelab/aws/dist/aws를 가리키는 상대 링크를 사용할 수 있다. 절대 링크, 다른 상대 경로, 대상 경로 중간의 링크는 거부한다. sha256의 키는 계속 /usr/local/bin/aws이며 실제 dist/aws 파일의 해시를 검증한다. 번들 전체 검증은 이미지 준비 단계에서 수행한다. Tailscale 패키지는 /usr/lib/systemd/system/tailscaled.service를 제공해야 한다. 이미지 제작 중에는 서비스를 기동하지 않는다.
- 별도 신뢰 경로에서 확인한 공개 JSON 입력만 사용한다. account는 대상 계정의 12자리 문자열, serverIPv4는 172.30.1.70, caSHA256은 K3s CA의 소문자 SHA-256이다. 승인된 단일 워커 RAM 운영에 한해 runtimeKubeconfigApproved에 JSON true를 넣는다. sha256 객체에는 /usr/local/bin/k3s, /usr/bin/tailscale, /usr/sbin/tailscaled, /usr/local/bin/aws 네 경로와 검증된 각 실행 파일의 소문자 SHA-256을 지정한다. 비밀 값과 추가 키는 허용하지 않는다.

## 설치와 점검

이 디렉터리에서 `python3 -B install.py "$IMAGE_ROOT" "$PUBLIC_CONFIG"`를 실행한다. 첫 인자는 이미지의 정규화된 절대 경로, 두 번째 인자는 검토된 JSON 파일 경로다. -B는 바이트코드 저장을 생략한다. 성공하면 오프라인 파일 구성 완료 메시지가 나타난다. 설치 중 오류가 나면 일부 파일이 남을 수 있으므로 해당 빌드의 스테이징 이미지를 폐기한다.

local-fs.target이 /etc/rancher/node, /var/lib/kubelet, /var/lib/tailscale, /run/homelab-agent의 tmpfs 네 개와 마지막 마운트 하위 agent/containerd의 bind를 요구한다. 중첩 마운트의 순서는 systemd의 상위 마운트 의존성으로 정해진다. containerd 디렉터리는 암호화된 루트 볼륨의 /var/lib/homelab-containerd를 사용한다. tmpfs 최대 크기는 초기 시험값이다. worker 서비스는 자동 활성화하지 않고 NodeClass의 userData가 호출한다.

같은 위치에서 `python3 -B -m unittest -v`를 실행하면 합성 루트에 대한 12개 검사가 통과해야 한다. 실제 Ubuntu 부팅과 systemd 마운트 순서, 데몬의 버전 및 기동, 메모리·디스크 사용량, secret 전달과 노드 등록은 별도 검증 범위다. 운영 AMI 사용 전에는 실파일 소유권과 해시, 기존 상태 부재, 이미지 서명과 실행 의존성을 독립 검토한다.

## 검토한 amd64 배포본

아래 SHA-256은 다운로드 파일 기준이다. 압축 파일은 검증 후에만 풀고, 설정에 넣는 실행 파일의 해시는 검증한 배포본에서 따로 계산한다. 이미지 안의 실행 파일과 설치 경로에 그룹·기타 사용자 쓰기 권한을 허용하지 않는다.

| 배포본 | SHA-256 | 검증 출처 |
| --- | --- | --- |
| [K3s v1.36.5+k3s1](https://github.com/k3s-io/k3s/releases/download/v1.36.5%2Bk3s1/k3s) | `d73847bcd3c5fccef0115b372e2f9a91f3032dc84bbf71518a4617565294d313` | [배포 체크섬](https://github.com/k3s-io/k3s/releases/download/v1.36.5%2Bk3s1/sha256sum-amd64.txt) |
| [Tailscale 1.96.4](https://pkgs.tailscale.com/stable/tailscale_1.96.4_amd64.tgz) | `a1cba18826b1f91cb25ef7f5b8259b5258339b42db7867af9269e21829ea78cc` | [배포 체크섬](https://pkgs.tailscale.com/stable/tailscale_1.96.4_amd64.tgz.sha256) |
| [AWS CLI 2.41.2](https://awscli.amazonaws.com/awscli-exe-linux-x86_64-2.41.2.zip) | `2db6f80635cf554a506f3b3c1d070937b87526193fb37e0ac80c8705398219da` | [공식 공개키](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html)와 [분리 서명](https://awscli.amazonaws.com/awscli-exe-linux-x86_64-2.41.2.zip.sig) |

Tailscale 압축 파일의 systemd/tailscaled.defaults는 /etc/default/tailscaled에 배치한다. 배포본 서비스가 이 환경 파일을 요구한다. Ubuntu의 AWS 루트 장치 이름이 /dev/sda1이면 [기본 템플릿](../workers/nodeclass.yaml)의 /dev/xvda를 그대로 사용하지 않는다. 실제 AMI의 RootDeviceName과 동일한 장치에 암호화된 8GiB gp3 한 개만 연결되는지 확인한다.

[임시 EC2 빌더](BUILDER.md)에서 같은 구성 파일로 전용 AMI를 준비할 수 있다.
