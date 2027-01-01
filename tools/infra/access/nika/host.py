"""Install and operate the nika status-only listener as root."""
import base64
from contextlib import suppress
import fcntl
import glob
import grp
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shlex
import socket
import stat
import subprocess
import sys
import tempfile
import time

SRC = Path(__file__).resolve().parents[1]
IP = "100.64.29.60"
VAULT = "https://nika.tail132c0e.ts.net:8200"
CFG = Path("/etc/homelab-access")
HOME = Path("/var/empty/homelab-access")
STATE = Path("/var/lib/homelab-access")
SERVER = Path("/usr/local/libexec/homelab-access")
SUDO = Path("/etc/sudoers.d/homelab-access")
UNIT = Path("/etc/systemd/system/homelab-status.service")
USER = "homelab-ops"


def need(condition, message):
    if not condition:
        raise ValueError(message)


def call(*args):
    result = subprocess.run(args, text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if (args[:4] == ("systemctl", "show", "-p", "LoadState") and result.returncode == 4
            and result.stdout.strip() == "not-found"):
        return "not-found"
    result.check_returncode()
    return result.stdout.strip()


def file(path, content, mode=0o644):
    with path.open("x") as f:
        f.write(content)
    path.chmod(mode)


def trusted(path, directory=False):
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    need(kind(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
         f"untrusted path {path}")


def primary_files(path, seen):
    # A Match block or alternative access provider needs separate local review.
    path = Path(path)
    if path in seen:
        return
    seen.add(path)
    for line in path.read_text().splitlines():
        words = shlex.split(re.sub(r"^([ \t]*[A-Za-z]+)[ \t]*=[ \t]*", r"\1 ", line), comments=True)
        if not words:
            continue
        need(words[0].lower() != "match", "primary sshd Match rules need review")
        if words[0].lower() == "include":
            for pattern in words[1:]:
                for child in glob.glob(str(Path("/etc/ssh") / pattern)):
                    primary_files(child, seen)


def check_primary():
    primary_files("/etc/ssh/sshd_config", set())
    config = dict(line.split(" ", 1) for line in call("/usr/sbin/sshd", "-T", "-C",
                  f"user={USER},host=nika,addr={IP},laddr={IP},lport=22").splitlines() if " " in line)
    if USER in config.get("denyusers", "").split():
        return
    for key in ("hostbasedauthentication", "gssapiauthentication", "kbdinteractiveauthentication",
                "permitemptypasswords"):
        need(config.get(key) == "no", "primary sshd enables " + key)
    if config["usepam"] == "yes" and config["passwordauthentication"] == "yes":
        def lines(name):
            return [" ".join(words) for line in Path("/etc/pam.d", name).read_text().splitlines()
                    if (words := shlex.split(line, comments=True))]

        ssh_auth = [line for line in lines("sshd")
                    if line.startswith(("auth ", "-auth ", "@include "))]
        # Ubuntu also includes the account/session/password stacks; ensure they
        # introduce no authentication lines or further includes.
        for name in ("common-account", "common-session", "common-password"):
            entry = "@include " + name
            if entry in ssh_auth:
                need(not any(x.startswith(("auth ", "-auth ", "@include ")) for x in lines(name)),
                     "additional PAM authentication path")
                ssh_auth.remove(entry)
        need(ssh_auth == ["@include common-auth"], "unreviewed sshd PAM authentication")
        common = lines("common-auth")
        if common and common[-1] == "auth optional pam_cap.so":
            common.pop()
        need(len(common) == 3 and common[0] in
             ("auth [success=1 default=ignore] pam_unix.so nullok",
              "auth [success=1 default=ignore] pam_unix.so")
             and common[1:] == ["auth requisite pam_deny.so", "auth required pam_permit.so"],
             "unreviewed primary PAM authentication")
    need(config.get("authorizedkeyscommand") == config.get("trustedusercakeys") == "none",
         "primary external key source")
    safe = {"none", ".ssh/authorized_keys", ".ssh/authorized_keys2"}
    need(set(config["authorizedkeysfile"].split()) <= safe, "primary external key path")


def site():
    need(socket.gethostname().split(".")[0] == "nika" and
         'PRETTY_NAME="Ubuntu 24.04.3 LTS"' in Path("/etc/os-release").read_text().splitlines(),
         "unexpected host or release")
    addresses = json.loads(call("ip", "-j", "-4", "addr", "show", "dev", "tailscale0"))
    need(any(a["local"] == IP for link in addresses for a in link["addr_info"]), "tailscale address absent")
    primary_pid = call("systemctl", "show", "-p", "MainPID", "--value", "ssh.service")
    need(primary_pid.isdigit() and int(primary_pid) > 1, "existing management sshd is not active")
    proc = Path("/proc", primary_pid)
    need((proc / "exe").resolve() == Path("/usr/sbin/sshd")
         and not re.search(rb"(?:^|[\x00 ])-[fo]", (proc / "cmdline").read_bytes()),
         "primary sshd overrides need separate review")
    check_primary()
    need(Path("/usr/lib/postgresql/16/bin/pg_isready").is_file(), "PG16 client absent")


def host_public():
    return call("ssh-keygen", "-y", "-f", str(CFG / "host_key")).split()[:2]


def content(ca):
    conf = (SRC / "sshd.conf").read_text().replace("/etc/ssh/homelab-access-host", str(CFG / "host_key"))
    conf = conf.replace("/etc/ssh/homelab-access-ca.pub", str(CFG / "ca.pub"))
    return {SERVER: (SRC / "server").read_text(), SUDO: (SRC / "sudoers").read_text(),
            UNIT: (SRC / "nika/homelab-status.service").read_text(),
            CFG / "sshd.conf": f"AddressFamily inet\nListenAddress {IP}\n" + conf,
            CFG / "ca.pub": ca + "\n", CFG / "site.json": json.dumps({"host": IP, "vault": VAULT}) + "\n"}


def revoked_config(ca):
    active = content(ca)[CFG / "sshd.conf"]
    return f"DenyUsers {USER}\n" + active.replace(f"TrustedUserCAKeys {CFG}/ca.pub", "TrustedUserCAKeys none")


def pause_receipt(ca):
    return json.dumps([pwd.getpwnam(USER).pw_uid, ca, host_public()]) + "\n"


def audit_snapshot():
    """Pin regular inodes before reading from the service-owned directory as root."""
    directory = os.open(STATE, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        before = os.fstat(directory)
        uid = pwd.getpwnam(USER).pw_uid
        need(before.st_uid == uid and stat.S_IMODE(before.st_mode) == 0o700, "unsafe audit directory")
        entries = {}
        for name in os.listdir(directory):
            need(re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", name),
                 "unexpected audit filename")
            fd = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=directory)
            try:
                info = os.fstat(fd)
                need(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600
                     and info.st_uid == uid and info.st_nlink == 1 and info.st_size <= 256,
                     "unsafe audit entry")
                with open(f"/proc/self/fd/{fd}", "rb") as record:
                    data = record.read(257)  # server writes at most two short audit lines
                    need(len(data) <= 256, "oversized audit entry")
                    entries[name] = hashlib.sha256(data).hexdigest()
                need(os.fstat(fd).st_ctime_ns == info.st_ctime_ns, "audit entry changed during scan")
            finally:
                os.close(fd)
        need(os.fstat(directory).st_ctime_ns == before.st_ctime_ns, "audit directory changed during scan")
        return json.dumps(entries, sort_keys=True) + "\n"
    finally:
        os.close(directory)


def verify_history(marker, receipt):
    trusted(marker)
    info = marker.stat()
    need(info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600, "unsafe pause receipt")
    need(marker.read_text() == receipt + audit_snapshot(), "pause receipt or audit history mismatch")


def verify(ca, transition=False):
    """During interrupted transitions accept only the two exact managed variants."""
    trusted(CFG, True)
    for path, text in content(ca).items():
        if transition and path == SUDO and not os.path.lexists(path):
            continue
        trusted(path)
        if transition and path == CFG / "sshd.conf" and path.read_text() == revoked_config(ca):
            continue
        need(path.read_text() == text, f"conflict at {path}")
    trusted(HOME, True)
    account = pwd.getpwnam(USER)
    need(account.pw_dir == str(HOME) and account.pw_shell in ({str(SERVER), "/usr/sbin/nologin"} if transition else {str(SERVER)}) and not any(HOME.iterdir())
         and call("getent", "shadow", USER).split(":")[1] == "*"
         and call("id", "-Gn", USER) == USER, "dedicated account drift")
    info = STATE.lstat()
    need(stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o700 and
         info.st_uid == account.pw_uid, "replay directory drift")
    trusted(CFG / "host_key")
    need(stat.S_IMODE((CFG / "host_key").stat().st_mode) == 0o600, "host key permissions")
    trusted(CFG / "known_hosts")
    need((CFG / "known_hosts").read_text() == f"[{IP}]:2222 " + " ".join(host_public()) + "\n", "host pin drift")
    trusted(CFG / "managed")
    need((CFG / "managed").read_text() == str(account.pw_uid) + "\n", "missing installation receipt")
    call("visudo", "-c")
    if not transition:
        verify_active_sudo()
    call("/usr/sbin/sshd", "-t", "-f", str(CFG / "sshd.conf"))
    need(call("systemctl", "show", "-p", "FragmentPath", "--value", UNIT.name) == str(UNIT)
         and not call("systemctl", "show", "-p", "DropInPaths", "--value", UNIT.name), "unit override")


def sudo_rules():
    return {line.strip().replace("\\:", ":").replace("\\=", "=") for line in call("sudo", "-l", "-U", USER).splitlines()
             if line.lstrip().startswith("(")}


def verify_active_sudo():
    need(sudo_rules() == {"(nobody) NOPASSWD: /usr/bin/dpkg-query -W -f=${db:Status-Status} postgresql-16",
                   "(postgres) NOPASSWD: /usr/lib/postgresql/16/bin/pg_isready -q -h /var/run/postgresql -p 5432"},
         "unexpected effective sudo rules")


def listeners():
    return [line.split()[3] for line in call("ss", "-H", "-ltn", "sport = :2222").splitlines()]


def create(ca):
    paths = [CFG, HOME, STATE, SERVER, SUDO, UNIT, Path("/run/homelab-access-sshd.pid")]
    for path in paths:
        need(not os.path.lexists(path), f"existing resource {path}")
        for parent in path.parents:
            if parent.exists() and parent != Path("/var/run"):
                trusted(parent, True)
    need(call("systemctl", "show", "-p", "LoadState", "--value", UNIT.name) == "not-found",
         "existing systemd unit")
    need(not listeners(), "port 2222 occupied")
    for lookup in (pwd.getpwnam, grp.getgrnam):
        with suppress(KeyError):
            lookup(USER)
            raise ValueError("account or group exists")
    call("visudo", "-cf", str(SRC / "sudoers"))
    for path in (CFG, HOME, SERVER.parent):
        path.mkdir(parents=True, exist_ok=True, mode=0o755)
        trusted(path, True)
    call("useradd", "--system", "--user-group", "--no-create-home", "--home-dir", str(HOME),
         "--shell", str(SERVER), "--password", "*", USER)
    STATE.mkdir(mode=0o700)
    account = pwd.getpwnam(USER)
    os.chown(STATE, account.pw_uid, account.pw_gid)
    for path, text in content(ca).items():
        file(path, text, 0o755 if path == SERVER else 0o440 if path == SUDO else 0o644)
    call("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(CFG / "host_key"))
    file(CFG / "known_hosts", f"[{IP}]:2222 " + " ".join(host_public()) + "\n")
    call("systemctl", "daemon-reload")
    file(CFG / "managed", str(account.pw_uid) + "\n", 0o600)


def publish(path, text, mode, replace=False):
    # sudo ignores dotted filenames. Publish only complete files at the active path.
    with tempfile.NamedTemporaryFile(mode="w", prefix=".homelab-", dir=path.parent, delete=False) as tmp:
        staged = Path(tmp.name)
        try:
            tmp.write(text)
            tmp.flush()
            os.fchmod(tmp.fileno(), mode)
            os.fsync(tmp.fileno())
            if replace:
                os.replace(staged, path)
            else:
                os.link(staged, path)
        finally:
            staged.unlink(missing_ok=True)


def stopped():
    for prop, expected in (("ActiveState", "inactive"), ("UnitFileState", "disabled"), ("MainPID", "0")):
        need(call("systemctl", "show", "-p", prop, "--value", UNIT.name) == expected,
             "unit is not fully stopped and disabled")
    need(not listeners(), "port still listening")


def check_revoked(ca):
    stopped()
    verify(ca, transition=True)
    need((CFG / "sshd.conf").read_text() == revoked_config(ca) and not os.path.lexists(SUDO)
         and pwd.getpwnam(USER).pw_shell == "/usr/sbin/nologin", "incomplete revocation")
    effective = call("/usr/sbin/sshd", "-T", "-f", str(CFG / "sshd.conf"), "-C",
                     f"user={USER},host=nika,addr={IP}").splitlines()
    need("trustedusercakeys none" in effective and "denyusers " + USER in effective,
         "dedicated SSH still trusts a CA or allows login")
    need(not sudo_rules(), "account still has effective sudo rules")
    for runas, command in (("nobody", ["/usr/bin/dpkg-query", "-W", "-f=${db:Status-Status}", "postgresql-16"]),
                           ("postgres", ["/usr/lib/postgresql/16/bin/pg_isready", "-q", "-h", "/var/run/postgresql", "-p", "5432"])):
        result = subprocess.run(["sudo", "-n", "-l", "-U", USER, "-u", runas, *command],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        need(result.returncode == 1, "sudo authorization still effective or indeterminate")


def pause(ca, receipt=None):
    # Establish unit ownership before stopping anything, including on activation failure.
    trusted(CFG, True)
    trusted(UNIT)
    trusted(CFG / "managed")
    trusted(CFG / "ca.pub")
    need((CFG / "managed").read_text() == str(pwd.getpwnam(USER).pw_uid) + "\n"
         and (CFG / "ca.pub").read_text() == ca + "\n" and UNIT.read_text() == content(ca)[UNIT]
         and call("systemctl", "show", "-p", "FragmentPath", "--value", UNIT.name) == str(UNIT)
         and not call("systemctl", "show", "-p", "DropInPaths", "--value", UNIT.name), "foreign installation")
    group = call("systemctl", "show", "-p", "ControlGroup", "--value", UNIT.name)
    try:
        call("systemctl", "disable", "--now", UNIT.name)
    finally:
        # Still remove the verified grants if systemd reported a stop/disable error.
        marker = CFG / "paused"
        recovering = os.path.lexists(marker)
        # Do not require the active health checks (e.g. host-key tooling or sudo
        # listing) to succeed again to withdraw grants after a late failure.
        shell = pwd.getpwnam(USER)
        need(shell.pw_dir == str(HOME) and shell.pw_shell in {str(SERVER), "/usr/sbin/nologin"},
             "foreign account")
        settings = CFG / "sshd.conf"
        trusted(settings)
        need(settings.read_text() in {content(ca)[settings], revoked_config(ca)}, "foreign sshd settings")
        if os.path.lexists(SUDO):
            trusted(SUDO)
            need(SUDO.read_text() == content(ca)[SUDO], "foreign sudoers")
        was_active = (shell.pw_shell == str(SERVER) and SUDO.exists()
                      and settings.read_text() == content(ca)[settings])
        try:
            if receipt is None:
                receipt = pause_receipt(ca)
            if not recovering:
                publish(marker, receipt, 0o600)
        finally:
            SUDO.unlink(missing_ok=True)
            publish(CFG / "sshd.conf", revoked_config(ca), 0o644, replace=True)
            if pwd.getpwnam(USER).pw_shell != "/usr/sbin/nologin":
                call("usermod", "-s", "/usr/sbin/nologin", USER)
    if group:
        events = Path("/sys/fs/cgroup") / group.lstrip("/") / "cgroup.events"
        need(not events.parent.exists() or "populated 0" in events.read_text().splitlines(), "unit still has children")
    check_revoked(ca)
    if recovering:
        verify_history(marker, receipt)
    else:
        need(was_active, "missing prior audit snapshot")
        publish(marker, receipt + audit_snapshot(), 0o600, replace=True)


def main(args, arming=None):
    need(os.getuid() == 0 and len(args) == 3 and args[0] in {"apply", "check", "pause", "resume"},
         "usage: host.py apply|check|pause|resume CA.pub SHA256:fingerprint")
    for path in (SRC, *SRC.parents, SRC / "nika"):
        trusted(path, True)
    for path in (Path(__file__), SRC / "sshd.conf", SRC / "server", SRC / "sudoers",
                 SRC / "nika/homelab-status.service"):
        trusted(path)
    for path in (CFG, SUDO.parent, UNIT.parent, SERVER.parent):
        for directory in (path, *path.parents):
            if os.path.lexists(directory):
                trusted(directory, True)
    mode, public, fingerprint = args
    parts = Path(public).read_text().split()
    need(len(parts) >= 2 and parts[0] == "ssh-ed25519", "invalid CA")
    digest = hashlib.sha256(base64.b64decode(parts[1], validate=True)).digest()
    need(fingerprint == "SHA256:" + base64.b64encode(digest).decode().rstrip("="), "CA fingerprint mismatch")
    ca = " ".join(parts[:2])
    with open("/run/homelab-status-bootstrap.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        marker = CFG / "paused"
        if mode == "pause":
            pause(ca)
            return
        site()
        if mode == "apply" and not os.path.lexists(CFG):
            create(ca)
        if mode == "resume":
            check_revoked(ca)
            verify_history(marker, pause_receipt(ca))
        else:
            need(not os.path.lexists(marker), "paused installation requires explicit resume")
            verify(ca)
        receipt = pause_receipt(ca)
        try:
            if arming and mode in {"apply", "resume"}:
                arming()
            if mode == "resume":
                publish(CFG / "sshd.conf", content(ca)[CFG / "sshd.conf"], 0o644, replace=True)
                call("usermod", "-s", str(SERVER), USER)
                publish(SUDO, content(ca)[SUDO], 0o440)
                verify(ca)
            if mode in {"apply", "resume"}:
                call("systemctl", "enable", "--now", UNIT.name)
                call("systemctl", "is-active", "--quiet", UNIT.name)
                for _ in range(50):
                    if listeners() == [IP + ":2222"]:
                        break
                    time.sleep(.1)
            need(listeners() == [IP + ":2222"], "unexpected listener")
            pid = call("systemctl", "show", "-p", "MainPID", "--value", UNIT.name)
            need(pid.isdigit() and int(pid) > 1 and f"pid={pid}," in
                 call("ss", "-H", "-ltnp", "sport = :2222"), "unexpected listener owner")
            print(call("ssh-keygen", "-lf", str(CFG / "known_hosts")), flush=True)
            if mode == "resume":
                marker.unlink()
        except BaseException:
            if mode in {"apply", "resume"}:
                pause(ca, receipt)
            raise


def session(args):
    active = False

    def arm():
        nonlocal active
        active = True

    try:
        for step in ("apply", "pause", "resume"):
            if step != "apply":
                need(sys.stdin.readline() == step + "\n", "session interrupted")
            main([step, *args], arming=arm)
            active = step != "pause"
            print("completed " + step, flush=True)
        need(sys.stdin.readline() == "finish\n", "recovery check missing")
        active = False
    finally:
        if active:
            main(["pause", *args])


if __name__ == "__main__":
    os.environ.clear()
    os.environ.update(PATH="/usr/sbin:/usr/bin:/sbin:/bin", LC_ALL="C")
    os.umask(0o022)
    try:
        args = sys.argv[1:]
        if args[:1] == ["session"]:
            session(args[1:])
        else:
            main(args)
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(str(error) if isinstance(error, ValueError) else "Host operation refused. Inspect dedicated resources.")
