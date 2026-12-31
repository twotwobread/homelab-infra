import contextlib
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import bootstrap as b

INSTANCE = "i-" + "a" * 17
IP = "100.64.1.2"
CONFIG = dict(account="123456789012", caSHA256="a"*64, serverIPv4="172.30.1.70")
TOKEN = "K10" + CONFIG["caSHA256"] + "::" + "test01." + "b" * 16
OAUTH = "tskey-client-" + "x" * 18


class Bootstrap(unittest.TestCase):
    def setUp(self):
        self.doc = dict(instanceId=INSTANCE, instanceType="t3.small",
                        accountId=CONFIG["account"], availabilityZone=b.REGION+"a", region=b.REGION)
        self.peer = dict(Online=True, Tags=[b.TAG], TailscaleIPs=[IP], HostName=INSTANCE)
        self.login = False
        self.route = dict(dst="172.30.1.70", dev="tailscale0", prefsrc=IP)
        self.tokens = dict(value=TOKEN, client_secret=OAUTH)
        self.stages = ["AWSCURRENT"]
        self.commands = []
        self.imds = self.mock("imds", side_effect=self.metadata)
        self.mock("run", side_effect=self.command)
        self.start = self.mock("start_agent")

    def mock(self, name, **kw):
        p = patch.object(b, name, **kw)
        self.addCleanup(p.stop)
        return p.start()

    def metadata(self, method, path, headers):
        if method == "PUT" and path == "api/token":
            return "session"
        self.assertEqual(headers, {"X-aws-ec2-metadata-token": "session"})
        return json.dumps(self.doc)

    def command(self, *args, **kw):
        self.commands.append(args)
        if args == ("/usr/sbin/ip", "-j", "-4", "route", "get", "172.30.1.70"):
            return json.dumps([self.route])
        if args[0] == b.AWS:
            name = args[args.index("--secret-id")+1]
            self.assertIn("AWSCURRENT", args)
            return json.dumps(dict(Name=name, VersionStages=self.stages,
                                   SecretString=json.dumps(self.tokens)))
        if args[:2] == (b.TS, "status"):
            return json.dumps(dict(BackendState="Running" if self.login else "NeedsLogin",
                                   Self=self.peer))
        if args[:2] == (b.TS, "up"):
            self.assertEqual(kw["payload"], OAUTH.encode())
            self.assertIn("--accept-routes", args)
            self.assertIn("--auth-key=file:/proc/self/fd/0", args)
            self.assertIn("--advertise-tags="+b.TAG, args)
            self.login = True
            return ""
        self.assertEqual(args, (b.TS, "ip", "-4"))
        return IP

    def test_launch_and_restart(self):
        b.bootstrap(CONFIG)
        b.bootstrap(CONFIG)
        self.assertEqual(self.start.call_count, 2)
        self.assertEqual(sum(a[1] == "up" for a in self.commands), 1)
        args, payload = self.start.call_args.args
        self.assertEqual(payload, TOKEN.encode())
        self.assertIn("--token-file=/proc/self/fd/0", args)
        self.assertIn("--server=https://172.30.1.70:6443", args)
        self.assertIn("--node-ip="+IP, args)
        self.assertIn("--node-name="+INSTANCE, args)
        self.assertIn("--node-taint=karpenter.sh/unregistered:NoExecute", args)
        self.assertIn("--kubelet-arg=provider-id=aws:///ap-northeast-2a/"+INSTANCE, args)
        self.assertIn("--kubelet-arg=max-pods=110", args)
        self.assertIn("--flannel-iface=tailscale0", args)
        for value in (OAUTH, TOKEN):
            self.assertNotIn(value, repr((args, self.commands, b.ENV)))

    def test_reject_before_join(self):
        for mapping, field, bad in [
            (self.doc, "instanceType", "other"), (self.doc, "accountId", "other"),
            (self.doc, "instanceId", "invalid"), (self.doc, "availabilityZone", "wrong"),
            (self.tokens, "value", "short"), (self.tokens, "value", TOKEN.replace("a","0")),
            (self.tokens, "client_secret", OAUTH+"?baseURL=https://example.invalid")]:
            with self.subTest(field=field), patch.dict(mapping, {field: bad}):
                with self.assertRaises(ValueError):
                    b.bootstrap(CONFIG)
        self.stages = ["AWSPREVIOUS"]
        with self.assertRaises(ValueError):
            b.bootstrap(CONFIG)
        self.assertFalse(self.login)
        self.start.assert_not_called()

    def test_only_minipc_lan(self):
        for address in ("100.64.1.1", "172.30.1.71", "172.30.1.70:6443"):
            with self.subTest(address=address), self.assertRaises(ValueError):
                b.bootstrap(dict(CONFIG, serverIPv4=address))
        self.imds.assert_not_called()
        self.start.assert_not_called()

    def test_wrong_route(self):
        for key, value in [("dev", "eth0"), ("prefsrc", "100.64.1.9"), ("dst", "172.30.1.71")]:
            with patch.dict(self.route, {key: value}), self.assertRaises(ValueError):
                b.bootstrap(CONFIG)
        self.start.assert_not_called()

    def test_wrong_network(self):
        self.login = True
        for field, bad in [("HostName", "another"), ("Online", False),
                           ("TailscaleIPs", []), ("Tags", ["tag:other"])]:
            with patch.dict(self.peer, {field: bad}), self.assertRaises(ValueError):
                b.bootstrap(CONFIG)
        self.start.assert_not_called()

    def test_runtime_not_approved(self):
        with self.assertRaises((KeyError, ValueError)):
            b.preflight(CONFIG)
        self.imds.assert_not_called()

    def test_redaction(self):
        stream = io.StringIO()
        with patch.object(b.resource, "setrlimit"), patch.object(os, "umask"), \
                patch.object(Path, "read_text", side_effect=Exception(OAUTH+TOKEN)), \
                contextlib.redirect_stderr(stream), contextlib.redirect_stdout(stream):
            self.assertEqual(b.main(), 1)
        self.assertEqual(stream.getvalue(), "Worker bootstrap stopped\n")


class SystemChecks(unittest.TestCase):
    def test_aws_isolated(self):
        with patch.object(b.subprocess, "run") as child:
            child.return_value.stdout = b"ok"
            b.run(b.AWS, "--version")
            kw = child.call_args.kwargs
            self.assertEqual(kw["stderr"], b.subprocess.DEVNULL)
            env = kw["env"]
            for key in ("AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE", "HOME"):
                self.assertEqual(env[key], "/dev/null")
            self.assertNotIn("AWS_ACCESS_KEY_ID", env)
            self.assertNotIn("AWS_SESSION_TOKEN", env)
            self.assertEqual(env["TMPDIR"], b.DATA)

    def test_tailscaled_must_be_ephemeral(self):
        with patch.object(b, "run", return_value="42"), patch.object(os.path, "samefile", return_value=True), patch.object(Path, "read_bytes") as cmd:
            cmd.return_value = "\0".join([b.TS_DAEMON, *b.TS_FLAGS]).encode()
            b.check_daemon()
            for bad in (b"--state=/disk", b"--no-logs-no-support=false"):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    cmd.return_value += b"\0" + bad
                    b.check_daemon()

    def test_storage_contract(self):
        with patch.object(Path, "read_text", return_value="header"), \
                patch.object(Path, "resolve", lambda path, strict: path), \
                patch.object(Path, "is_dir", return_value=True), \
                patch.object(Path, "stat") as mode, \
                patch.object(os.path, "samefile", return_value=True), \
                patch.object(os, "stat"), patch.object(b, "run") as cmd:
            mode.return_value.st_uid = 0
            mode.return_value.st_mode = 0o700
            fs = dict.fromkeys(b.VOLATILE, "tmpfs")
            fs[b.CONTAINERD] = "ext4"
            def lookup(*args):
                return "rw,exec" if "OPTIONS" in args else fs[args[-1]]
            cmd.side_effect = lookup
            b.mounts()
            for permissions in (0o000, 0o600, 0o755, 0o1700, 0o2700, 0o4700):
                mode.return_value.st_mode = permissions
                with self.subTest(permissions=permissions), self.assertRaises(ValueError):
                    b.mounts()
            mode.return_value.st_mode = 0o700
            for directory in ("/etc/rancher/node", "/var/lib/kubelet", "/var/lib/tailscale",
                              b.DATA, b.CONTAINERD):
                bad = "tmpfs" if directory == b.CONTAINERD else "ext4"
                with patch.dict(fs, {directory: bad}), self.assertRaises(ValueError):
                    b.mounts()


class Pipe(unittest.TestCase):
    def test_real_exec_stdin(self):
        pid = os.fork()
        if not pid:
            os.umask(0o077)
            b.K3S = sys.executable
            b.start_agent([sys.executable, "-c", """
import os,stat
assert os.umask(0o077) == 0o022
assert stat.S_ISFIFO(os.fstat(0).st_mode)
assert open('/proc/self/fd/0','rb').read() == b'x'*64
"""], b"x"*64)
            os._exit(1)
        self.assertEqual(os.waitpid(pid, 0)[1], 0)


if __name__ == "__main__":
    unittest.main()
