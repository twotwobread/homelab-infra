"""Read-only rollout evidence. Supply the merged SHA and optionally the initial UID."""
import argparse
import base64
import ssl
import json
import re
import subprocess
import sys
from datetime import datetime, timezone


def call(*args):
    return json.loads(subprocess.check_output(args, stderr=subprocess.DEVNULL))


def get(kind, namespace="karpenter", *args):
    return call("kubectl", "--context", "homelab", "-n", namespace,
                "--request-timeout=15s", "get", kind, *args, "-o", "json")


def check(value, reason):
    if not value:
        sys.exit("HOLD " + reason)


def timestamp(value):
    return datetime.fromisoformat(value).astimezone(timezone.utc)


def events(name, start, expected_leaf=None):
    result = call("aws", "cloudtrail", "lookup-events", "--region", "ap-northeast-2",
                  "--start-time", start, "--lookup-attributes",
                  "AttributeKey=EventName,AttributeValue=" + name, "--output", "json")
    for entry in result["Events"]:
        event = json.loads(entry["CloudTrailEvent"])
        arn = event.get("userIdentity", {}).get("arn", "")
        if name == "CreateSession":
            arn = (event.get("requestParameters") or {}).get("roleArn", "")
        if not re.fullmatch(r"arn:aws:(iam|sts)::[0-9]{12}:(assumed-role|role)/homelab-karpenter-controller(/[^/]+)?", arn):
            continue
        # CheckEC2Connectivity intentionally requests a dry run at startup.
        # It proves neither a denial nor a completed data read.
        if name == "DescribeInstanceTypes" and event.get("errorCode") == "Client.DryRunOperation":
            continue
        check(not event.get("errorCode"), "AWS rejected " + name)
        if expected_leaf is not None:
            der = base64.b64decode(event["requestParameters"]["cert"], validate=True)
            if der != expected_leaf:
                continue
        yield event["eventTime"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sha")
    parser.add_argument("--uid")
    parser.add_argument("--after", help="Require CloudTrail proof after this UTC timestamp")
    parser.add_argument("--rotated", action="store_true")
    args = parser.parse_args()
    app = get("applications.argoproj.io/karpenter", "argocd")["status"]
    check(app["sync"]["status"] == "Synced" and args.sha in app["sync"]["revisions"], "Argo revision")
    check(app["health"]["status"] == "Healthy", "Argo health")
    dep = get("deployment/karpenter")
    check(dep["spec"]["replicas"] == dep["status"].get("readyReplicas", 0) == 1, "replicas")
    pods = get("pods", "karpenter", "-l", "app.kubernetes.io/name=karpenter")["items"]
    check(len(pods) == 1, "pod count")
    pod = pods[0]
    uid = pod["metadata"]["uid"]
    print("UTC", datetime.now(timezone.utc).isoformat(), "Pod UID", uid)
    check(not args.uid or uid == args.uid, "Pod replaced")
    check(pod["spec"]["nodeName"] == "minipc", "node")
    check(all(s["ready"] and not s["restartCount"] for s in pod["status"]["containerStatuses"]), "container")
    for kind in ("nodepools", "nodeclaims", "ec2nodeclasses"):
        check(not get(kind)["items"], kind)
    check({n["metadata"]["name"] for n in get("nodes")["items"]} == {"homelab-pi", "minipc"}, "node count")
    cert = get("certificate/karpenter-controller-identity")["status"]
    check(any(c["type"] == "Ready" and c["status"] == "True" for c in cert["conditions"]), "certificate")
    print("certificate revision", cert["revision"], "expires", cert["notAfter"])
    if args.rotated:
        check(cert["revision"] > 1, "certificate rotation")
        job = get("cronjob/karpenter-reviewer-refresh", "cert-manager")["status"]
        age = datetime.now(timezone.utc) - timestamp(job["lastSuccessfulTime"])
        check(age.total_seconds() < 86400, "reviewer renewal overdue")
    print("PASS controller ready, zero worker resources")
    if args.after:
        req = get("certificaterequest/karpenter-controller-identity-" + str(cert["revision"]))
        pem = base64.b64decode(req["status"]["certificate"]).decode()
        leaf = ssl.PEM_cert_to_DER_cert(pem.split("-----END CERTIFICATE-----")[0] + "-----END CERTIFICATE-----")
        sessions = list(events("CreateSession", args.after, leaf))
        check(sessions, "no successful controller session visible yet")
        print("latest session", max(sessions))
        for api in ("DescribeInstanceTypes", "DescribeSpotPriceHistory", "DescribeInstances",
                    "DescribeInstanceTypeOfferings", "DescribeAvailabilityZones"):
            reads = list(events(api, args.after))
            if reads and max(reads) >= min(sessions):
                print("PASS AWS", api, max(reads))
                return
        sys.exit("HOLD no subsequent EC2 read visible yet")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, subprocess.CalledProcessError) as err:
        sys.exit("HOLD could not verify " + type(err).__name__)
