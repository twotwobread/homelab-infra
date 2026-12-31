#!/usr/bin/env python3
"""One timer tick for the Ubuntu AMI builder. Only --confirm-reap RUN permits termination."""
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

import guard
from guard import require

IMAGE = 'ami-0989d715481214803'
ACTIVE = {'pending', 'running', 'stopping', 'stopped'}


def builders(run, start, *args):
    found = {}
    reservations = guard.aws('ec2', 'describe-instances', *args)['Reservations']
    for reservation in reservations:
        require(reservation['OwnerId'] == guard.ACCOUNT, 'wrong owner')
        for item in reservation['Instances']:
            iid = item['InstanceId']
            require(re.fullmatch('i-[0-9a-f]{17}', iid) and iid not in found, 'invalid ID')
            labels = {t['Key']: t['Value'] for t in item.get('Tags', [])}
            require(labels.get('HomelabRun') == run and
                    labels.get('HomelabExperiment') == 'karpenter-cpu-image', 'wrong tags')
            require(item['ImageId'] == IMAGE and item['InstanceType'] == 't3.small' and
                    'IamInstanceProfile' not in item and
                    re.fullmatch(guard.REGION + '[a-z]', item['Placement'].get('AvailabilityZone', '')),
                    'unexpected builder')
            launched = datetime.fromisoformat(item['LaunchTime'].replace('Z', '+00:00'))
            require(launched.tzinfo and launched.timestamp() >= start, 'launch predates run')
            state = item['State']['Name']
            require(state in ACTIVE | {'shutting-down', 'terminated'}, 'unknown state')
            found[iid] = state
    return found


def scan(run, directory, confirm, now):
    match = re.fullmatch(r'build-([0-9]{8}T[0-9]{6}Z)-[a-f0-9]{8}', run)
    require(match and confirm in (None, run), 'invalid run or confirmation')
    start = datetime.strptime(match[1], '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc).timestamp()
    require(now >= start, 'clock before run')
    folder = Path(directory)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = folder.lstat()
    require(not folder.is_symlink() and info.st_uid == os.getuid()
            and not info.st_mode & 0o077, 'private directory required')
    path = folder / (run + '.json')
    with path.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        seen = json.loads(path.read_text()) if path.exists() else []
        require(isinstance(seen, list) and all(re.fullmatch('i-[0-9a-f]{17}', x)
                                                for x in seen), 'invalid history')
        guard.identity()
        states = builders(run, start, '--filters', 'Name=tag:HomelabRun,Values=' + run)
        seen = sorted(set(seen) | states.keys())
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(seen))
        tmp.replace(path)
        elapsed = int(now - start)
        emergency = elapsed >= 35 * 60 or len(seen) > 1
        requested = []
        if emergency and confirm:
            for iid, state in states.items():
                if state not in ACTIVE:
                    continue
                guard.identity()
                current = builders(run, start, '--instance-ids', iid)
                require(set(current) == {iid}, 'target changed')
                if current[iid] in ACTIVE:
                    result = guard.aws('ec2', 'terminate-instances', '--instance-ids', iid)
                    require(guard.ids(result['TerminatingInstances'], 'InstanceId', 'i') == {iid},
                            'invalid receipt')
                    requested.append(iid)
        return dict(run=run, elapsed=elapsed, phase='reap' if emergency else 'observe',
                    dry_run=confirm is None, seen=seen, states=states, requested=requested)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument('run')
    cli.add_argument('--state-dir', default=Path.home() / '.local/state/homelab-infra/builder-guard')
    cli.add_argument('--confirm-reap', metavar='RUN')
    args = cli.parse_args()
    try:
        report = scan(args.run, args.state_dir, args.confirm_reap, time.time())
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        print('Builder guard failed. Check the run independently.', file=sys.stderr)
        return 1
    print(json.dumps(report))
    if report['phase'] == 'reap':
        if not report['seen'] or any(report['states'].get(i) != 'terminated' for i in report['seen']):
            return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
