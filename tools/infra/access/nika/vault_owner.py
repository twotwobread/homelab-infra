"""Owner console for the status-only Vault resources on nika."""
import argparse
import getpass
import json
import logging
import os
from pathlib import Path
import resource
import stat
import sys
import warnings
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

BASE = "https://nika.tail132c0e.ts.net:8200"
MOUNT = "homelab-ssh"
NAME = "homelab-nika-status"
SIGN = MOUNT + "/roles/status"
POLICY = "sys/policies/acl/" + NAME
ISSUER = "auth/token/roles/" + NAME
FILES = Path(__file__).resolve().parents[1]
RECEIPT = Path.home() / ".homelab-nika-status.json"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def require(test, reason):
    if not test:
        raise ValueError(reason)


class Owner:
    def __init__(self, base, token, receipt):
        self.base, self.token, self.receipt = base, token, receipt

    def api(self, method, path, body=None, optional=False):
        request = Request(self.base + "/v1/" + path, method=method,
                          data=None if body is None else json.dumps(body).encode(),
                          headers={"X-Vault-Token": self.token, "Content-Type": "application/json"})
        try:
            with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=10) as r:
                return {} if r.status == 204 else json.load(r)
        except HTTPError as error:
            if optional and error.code == 404:
                return {}
            raise

    def data(self, path):
        return self.api("GET", path, optional=True).get("data")

    def mount(self):
        return self.api("GET", "sys/mounts")["data"].get(MOUNT + "/")

    def snapshot(self):
        mount = self.mount()
        require(mount and mount["type"] == "ssh", "mount conflict")
        return {"accessor": mount["accessor"], "ca": self.data(MOUNT + "/config/ca")["public_key"],
                "policy": self.data(POLICY), "issuer": self.data(ISSUER), "sign": self.data(SIGN)}

    def verify(self, suspended=False):
        saved = json.loads(self.receipt.read_text())
        current = self.snapshot()
        issuer = current["issuer"] or {}
        policy = current["policy"] or {}
        require(issuer.get("allowed_policies") == [NAME] and issuer.get("token_num_uses") == 1
                and issuer.get("token_explicit_max_ttl") == 60 and issuer.get("token_no_default_policy")
                and not issuer.get("renewable") and not issuer.get("allowed_policies_glob")
                and policy.get("policy", "").strip() == (FILES / "approve.hcl").read_text().strip(),
                "unexpected status issuer or policy")
        if suspended:
            saved["sign"] = None
        require(current == saved, "Vault resources differ from owner receipt")
        roles = self.api("LIST", MOUNT + "/roles", optional=True).get("data", {}).get("keys", [])
        require(roles == ([] if suspended else ["status"]), "unexpected SSH role")
        return current

    def bootstrap(self):
        if self.receipt.exists():
            return self.verify()["ca"]
        require(not self.mount() and self.data(POLICY) is None and self.data(ISSUER) is None,
                "existing resources without owner receipt")
        self.api("POST", "sys/mounts/" + MOUNT, {"type": "ssh", "description": NAME})
        self.api("POST", MOUNT + "/config/ca", {"generate_signing_key": True, "key_type": "ed25519"})
        self.api("POST", SIGN, json.loads((FILES / "role.json").read_text()))
        self.api("POST", POLICY, {"policy": (FILES / "approve.hcl").read_text()})
        self.api("POST", ISSUER, {"allowed_policies": [NAME], "disallowed_policies": ["default"],
                                 "renewable": False, "token_type": "service", "token_num_uses": 1,
                                 "token_no_default_policy": True, "token_explicit_max_ttl": 60})
        snapshot = self.snapshot()
        require(snapshot["issuer"].get("token_num_uses") == 1 and
                snapshot["issuer"]["token_explicit_max_ttl"] == 60, "Vault issuer constraint unsupported")
        with self.receipt.open("x") as f:
            json.dump(snapshot, f)
        return self.verify()["ca"]

    def issue(self):
        self.verify()
        reply = self.api("POST", "auth/token/create/" + NAME,
                         {"policies": [NAME], "ttl": "60s", "num_uses": 1, "no_default_policy": True})
        auth = reply["auth"]
        require(auth["policies"] == [NAME] and 0 < auth["lease_duration"] <= 60
                and not auth["renewable"], "issued token scope mismatch")
        return auth["client_token"]


def authenticate():
    os.close(os.open("/dev/tty", os.O_RDWR))
    token = getpass.getpass("Vault owner short-lived token: ")
    owner = Owner(BASE, token, RECEIPT)
    auth = owner.data("auth/token/lookup-self")
    require(auth and auth["ttl"] > 0, "owner credential must have a finite lifetime")
    return owner


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["bootstrap", "verify", "issue", "pause", "resume"])
    action = parser.parse_args().action
    if action == "issue":
        require(stat.S_ISFIFO(os.fstat(1).st_mode), "issue requires a private output pipe")
        site = json.loads(Path("/etc/homelab-access/site.json").read_text())
        require(site == {"host": "100.64.29.60", "vault": BASE}, "wrong approval console site")
    owner = authenticate()
    if action == "bootstrap":
        print(owner.bootstrap().strip())
    elif action == "issue":
        print(owner.issue())
    elif action == "pause":
        owner.verify()
        owner.api("DELETE", SIGN)
        owner.verify(suspended=True)
    elif action == "resume":
        owner.verify(suspended=True)
        owner.api("POST", SIGN, json.loads((FILES / "role.json").read_text()))
        owner.verify()
    else:
        print(owner.verify()["ca"].strip())


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.environ.pop("SSLKEYLOGFILE", None)
    warnings.simplefilter("error", getpass.GetPassWarning)
    logging.disable(logging.CRITICAL)
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, getpass.GetPassWarning):
        sys.exit("Owner operation refused. Check TLS, privileges, receipt and dedicated resources.")
