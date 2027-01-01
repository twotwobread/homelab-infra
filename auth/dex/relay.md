# MiniPC Dex TCP relay

Grafana Pod의 hostAliases는 `nika.tail132c0e.ts.net`을 MiniPC cni0의 `10.42.0.1`로 해석한다. relay는 `10.42.0.1:8443`에만 바인딩하고 TCP peer 주소가 `10.42.0.0/24`에 속할 때만 업스트림을 연다. 이 범위의 다른 Pod도 연결할 수 있다. 사용자 승인 여부는 Grafana가 Dex subject로 판정한다.

relay는 시작할 때 MiniPC의 `tailscale ip -4`를 읽고 해당 IP의 8443 포트로만 양방향 바이트를 전달한다. TLS는 Tailscale Serve에서 종단되며 Grafana는 기존 호스트명의 인증서를 검증한다. 노트북 브라우저는 기존 Tailscale 경로를 사용한다.

## 설치와 확인

총괄 담당자는 MiniPC 배포 계정의 저장소 루트에서 실행한다. 먼저 `ip -4 addr show dev cni0`로 10.42.0.1/24, `tailscale ip -4`로 호스트 IP, `/usr/bin/python3 --version`으로 Python 3.11 이상, `loginctl show-user "$(id -un)" -p Linger`로 `Linger=yes`를 확인한다. linger가 꺼져 있으면 승인된 호스트 관리자가 해당 계정에 활성화한다. 다음 명령은 사용자 전용 경로에 프로그램과 unit을 설치하고 로그인 세션 종료 뒤에도 실행되도록 한다.

```bash
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
install -Dm644 auth/dex/relay.py "$HOME/.local/lib/homelab-dex/relay.py"
install -Dm644 auth/dex/dex-pod-relay.service "$HOME/.config/systemd/user/dex-pod-relay.service"
systemctl --user daemon-reload
systemctl --user enable dex-pod-relay.service
systemctl --user restart dex-pod-relay.service
systemctl --user is-active dex-pod-relay.service
ss -ltn 'sport = :8443'
```

기대 결과는 `active`와 `10.42.0.1:8443` 리스너다. 실패 시 `journalctl --user -u dex-pod-relay.service -n 30`으로 시작 오류를 확인한다. cni0 또는 Tailscale이 늦게 준비되면 unit이 10초 후 재시도한다. Tailscale IP 변경 시 unit을 재시작한다.

동기화 후 homelab context와 monitoring namespace를 확인한다. Grafana Pod 안에서 호스트명이 10.42.0.1로 해석되고, 시스템 CA 검증을 사용한 `https://nika.tail132c0e.ts.net:8443/.well-known/openid-configuration` 요청이 성공하며 issuer가 같은 HTTPS 주소인지 확인한다. [Grafana 로그인과 복구](../../kubernetes/observability/README.md#grafana-dex-로그인-활성화와-복구) 절차를 이어서 실행한다.

복구 시 Grafana를 기본 프로필로 되돌린 뒤 같은 MiniPC 사용자 환경에서 `systemctl --user disable --now dex-pod-relay.service`를 실행한다. cni0 리스너가 닫혔는지 확인한다.
