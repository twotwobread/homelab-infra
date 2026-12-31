"""Read the AWS root's terraform show -json on stdin and emit only the controller config."""
import json
import re
import sys

resources = json.load(sys.stdin)["values"]["root_module"]["resources"]
target = "homelab-karpenter-controller"


def selected(kind):
    entry, = [r["values"] for r in resources if r["type"] == kind and
              r["name"] == "controller" and r["index"] == "controller"]
    if entry["name"] != target:
        sys.exit("Unexpected resource name")
    return entry


role = selected("aws_iam_role")["arn"]
match = re.fullmatch(r"arn:aws:iam::([0-9]{12}):role/" + target, role)
if not match:
    sys.exit("Unexpected controller role")
prefix = "arn:aws:rolesanywhere:ap-northeast-2:" + match[1] + ":"
profile = selected("aws_rolesanywhere_profile")
anchor = selected("aws_rolesanywhere_trust_anchor")
for obj, kind in [(anchor, "trust-anchor"), (profile, "profile")]:
    if not obj["enabled"] or not re.fullmatch(prefix + kind + "/[0-9a-f-]{36}", obj["arn"]):
        sys.exit("Unexpected or disabled Roles Anywhere resource")
if profile["role_arns"] != [role] or profile["duration_seconds"] != 900:
    sys.exit("Profile must be restricted to one controller role for 15 minutes")
command = (
    "/opt/aws/aws_signing_helper credential-process --certificate /identity/tls.crt "
    "--private-key /identity/tls.key --session-duration 900 "
    f"--trust-anchor-arn {anchor['arn']} --profile-arn {profile['arn']} --role-arn {role}"
)
config = "[default]\nregion = ap-northeast-2\ncredential_process = " + command + "\n"
json.dump(dict(apiVersion="v1", kind="ConfigMap",
               metadata=dict(name="karpenter-controller-aws-config", namespace="karpenter"),
               data=dict(config=config)), sys.stdout)
