#!/usr/bin/env python3
"""Single-run EC2 watchdog. One invocation per timer tick, read-only by default."""
import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ACCOUNT = '579138739082'
REGION = 'ap-northeast-2'
PROFILE = f'arn:aws:iam::{ACCOUNT}:instance-profile/homelab-k3s-worker-bootstrap'
POOL = 'homelab-cpu-poc'


def tags(run):
    return {'HomelabRun': run, 'HomelabExperiment': 'karpenter-single-cpu',
            'HomelabPool': POOL, 'eks:eks-cluster-name': 'homelab',
            'karpenter.sh/nodepool': POOL, 'karpenter.k8s.aws/ec2nodeclass': POOL,
            'kubernetes.io/cluster/homelab': 'owned'}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def aws(service, method, *args):
    result = subprocess.run(
        ['aws', service, method, '--region', REGION, '--output', 'json',
         '--no-cli-pager', *args], capture_output=True, check=True, timeout=20,
        env=dict(os.environ, AWS_IGNORE_CONFIGURED_ENDPOINT_URLS='true',
                 AWS_CLI_AUTO_PROMPT='off'))
    return json.loads(result.stdout)


def identity():
    require(aws('sts', 'get-caller-identity')['Account'] == ACCOUNT, 'account mismatch')


def instances(run, start, *args, previously_seen=()):
    found = {}
    for reservation in aws('ec2', 'describe-instances', *args)['Reservations']:
        require(reservation['OwnerId'] == ACCOUNT, 'reservation owner mismatch')
        for row in reservation['Instances']:
            iid = row['InstanceId']
            require(re.fullmatch('i-[0-9a-f]{17}', iid), 'invalid instance ID')
            labels = {t['Key']: t['Value'] for t in row['Tags']}
            expected = tags(run)
            # v1.15.5 validation uses an unlabeled synthetic claim. An absent
            # provider tag is never equivalent to an explicitly empty one.
            provider_pool = expected.pop('karpenter.sh/nodepool')
            require(len(labels) == len(row['Tags']) and
                    labels.get('karpenter.sh/nodepool') in (provider_pool, '') and
                    expected.items() <= labels.items(), 'ownership tags mismatch')
            # EC2 can omit the profile after termination. Only discovery receives
            # prior verified IDs. The final per-ID check always requires the ARN.
            profile = row.get('IamInstanceProfile')
            verified = isinstance(profile, dict) and profile.get('Arn') == PROFILE
            detached = ('IamInstanceProfile' not in row and iid in previously_seen
                        and row['State']['Name'] == 'terminated')
            require(row['InstanceType'] == 't3.small' and (verified or detached) and
                    re.fullmatch(REGION + '[a-z]', row['Placement'].get('AvailabilityZone', '')),
                    'instance contract mismatch')
            launched = datetime.fromisoformat(row['LaunchTime'].replace('Z', '+00:00'))
            require(launched.tzinfo and launched.timestamp() >= start, 'predates experiment')
            found[iid] = row
    return found


def ids(rows, key, prefix):
    values = {row[key] for row in rows}
    require(all(re.fullmatch(prefix + '-[0-9a-f]{17}', v) for v in values), 'invalid ID')
    return values


def residuals(run, state):
    tagged = 'Name=tag:HomelabRun,Values=' + run

    def resources(method, group, key, prefix, name, recorded):
        filters = [tagged]
        if recorded:
            filters.append('Name=' + name + ',Values=' + ','.join(recorded))
        values = set()
        for selector in filters:
            values.update(ids(aws('ec2', method, '--filters', selector)[group], key, prefix))
        return sorted(values)

    return {
        'volumes': resources('describe-volumes', 'Volumes', 'VolumeId', 'vol',
                             'volume-id', state['volumes']),
        'interfaces': resources('describe-network-interfaces', 'NetworkInterfaces',
                                'NetworkInterfaceId', 'eni', 'network-interface-id',
                                state['interfaces']),
        'templates': resources('describe-launch-templates', 'LaunchTemplates',
                               'LaunchTemplateId', 'lt', '', []),
    }


def scan(run, directory, confirm, now):
    match = re.fullmatch(r'cpu-([0-9]{8}T[0-9]{6}Z)-[a-f0-9]{8}', run)
    require(match and confirm in (None, run), 'invalid run or confirmation')
    start = datetime.strptime(match[1], '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc).timestamp()
    elapsed = int(now - start)
    require(elapsed >= 0, 'clock before run')
    folder = Path(directory)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = folder.lstat()
    require(not folder.is_symlink() and info.st_uid == os.getuid() and
            not info.st_mode & 0o077, 'private directory required')
    path = folder / (run + '.json')
    with path.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = json.loads(path.read_text()) if path.exists() else {
            'seen': [], 'terminated': [], 'volumes': [], 'interfaces': [], 'attachments': {}}
        identity()
        rows = instances(run, start, '--filters', 'Name=tag:HomelabRun,Values=' + run,
                         previously_seen=set(state['seen']))
        state['seen'] = sorted(set(state['seen']) | rows.keys())
        for iid, row in rows.items():
            if row['State']['Name'] == 'terminated' and iid not in state['terminated']:
                state['terminated'].append(iid)
            volumes = [m['Ebs'] for m in row.get('BlockDeviceMappings', []) if 'Ebs' in m]
            state['volumes'] = sorted(set(state['volumes']) | ids(volumes, 'VolumeId', 'vol'))
            interfaces = ids(row.get('NetworkInterfaces', []), 'NetworkInterfaceId', 'eni')
            state['interfaces'] = sorted(set(state['interfaces']) | interfaces)
            if volumes and interfaces:
                state['attachments'][iid] = {
                    'volumes': sorted(ids(volumes, 'VolumeId', 'vol')),
                    'interfaces': sorted(interfaces),
                }
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(state))
        tmp.replace(path)
        phase = 'observe'
        if elapsed >= 600:
            phase = 'check-ready'
        if elapsed >= 2100:
            phase = 'drain'
        if elapsed >= 2400 or len(state['seen']) > 1:
            phase = 'reap'
        sent = []
        if confirm and phase == 'reap':
            for iid, row in rows.items():
                if row['State']['Name'] in ('terminated', 'shutting-down'):
                    continue
                identity()
                current = instances(run, start, '--instance-ids', iid)
                require(set(current) == {iid}, 'instance changed before termination')
                if current[iid]['State']['Name'] in ('pending', 'running', 'stopping', 'stopped'):
                    result = aws('ec2', 'terminate-instances', '--instance-ids', iid)
                    require(ids(result['TerminatingInstances'], 'InstanceId', 'i') == {iid},
                            'termination receipt mismatch')
                    sent.append(iid)
        remaining = residuals(run, state)
        clear = (bool(state['seen']) and set(state['seen']) == set(state['attachments'])
                 and set(state['seen']) == set(state['terminated'])
                 and all(r['State']['Name'] == 'terminated' for r in rows.values())
                 and not any(remaining.values()))
        return dict(run=run, elapsed=elapsed, phase=phase, dry_run=confirm is None,
                    states={k: v['State']['Name'] for k, v in rows.items()},
                    seen=state['seen'], attachments=state['attachments'], requested=sent, aws_clear=clear, **remaining)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('run')
    cli.add_argument('--state-dir', default=Path.home() / '.local/state/homelab-infra/cpu-guard')
    cli.add_argument('--confirm-reap', metavar='RUN')
    args = cli.parse_args()
    try:
        report = scan(args.run, args.state_dir, args.confirm_reap, time.time())
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        print('Guard failed. Stop provisioning and check resources independently.', file=sys.stderr)
        return 1
    print(json.dumps(report))
    return 2 if report['phase'] in ('drain', 'reap') and not report['aws_clear'] else 0


if __name__ == '__main__':
    sys.exit(main())
