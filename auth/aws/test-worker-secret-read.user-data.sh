#!/bin/bash
set +x
set -eu
export AWS_DEFAULT_REGION=ap-northeast-2 AWS_PAGER=''
# No secret payloads in user data, arguments, disk or console output.
# Shutdown behavior MUST be terminate in the launch request.
shutdown -h +50 >/dev/null 2>&1
# Publish only non-secret test markers to serial console and local log.
exec > >(tee /var/log/worker-read-test.log >/dev/console) 2>&1
trap 'echo "WORKER_READ_TEST exit=$?"' EXIT
if ! command -v aws >/dev/null; then
  dnf install -y awscli >/dev/null 2>&1 || { echo 'WORKER_READ_TEST install_failed'; exit 1; }
fi
python3 - <<'PY'
import json, subprocess, sys

def call(args):
    r = subprocess.run(['aws', *args, '--output', 'json', '--no-cli-pager'],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45)
    if r.returncode:
        code = 'AccessDenied' if b'AccessDenied' in r.stderr else 'api_error'
        raise RuntimeError(code)
    return json.loads(r.stdout)

identity = call(['sts', 'get-caller-identity'])
assert identity['Account'] == '579138739082'
assert identity['Arn'].startswith('arn:aws:sts::579138739082:assumed-role/homelab-k3s-worker-bootstrap/')
print('WORKER_READ_TEST role_identity_pass', flush=True)
failed = False
for name in ('tailscale-oauth-client', 'k3s-agent-token'):
    # JMESPath projects metadata before CLI stdout serialization.
    try:
        metadata = call(['secretsmanager', 'get-secret-value', '--region', 'ap-northeast-2',
                         '--secret-id', 'homelab/k3s/worker-bootstrap/' + name,
                         '--version-stage', 'AWSCURRENT',
                         '--query', '{ARN:ARN,VersionId:VersionId,VersionStages:VersionStages}'])
        assert 'AWSCURRENT' in metadata['VersionStages']
    except (RuntimeError, AssertionError, subprocess.TimeoutExpired, ValueError) as exc:
        code = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        print('WORKER_READ_TEST ' + name + ' ' + code, flush=True)
        failed = True
        continue
    print('WORKER_READ_TEST ' + name + ' read_pass', flush=True)
sys.exit(int(failed))
PY
