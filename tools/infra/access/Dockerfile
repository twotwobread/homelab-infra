FROM ubuntu:24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends openssh-server sudo python3-paramiko postgresql-16 && rm -rf /var/lib/apt/lists/* /etc/ssh/ssh_host_* /var/lib/postgresql/16/main /etc/postgresql/16/main
WORKDIR /fixture
