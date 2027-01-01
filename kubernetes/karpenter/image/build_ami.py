#!/usr/bin/env python3
"""Build a private CPU worker AMI. Offline plan unless --confirm-build equals RUN."""
import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

import render_builder

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'guard'))
from builder_guard import ACTIVE, IMAGE
from guard import ACCOUNT, REGION, require

STATE = Path.home() / '.local/state/homelab-infra/builder-guard'


def start_time(run):
    match = re.fullmatch(r'build-([0-9]{8}T[0-9]{6}Z)-[0-9a-f]{8}', run)
    require(match, 'bad run')
    return datetime.strptime(match[1], '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc).timestamp()


def labels(run):
    return [{'Key': 'HomelabRun', 'Value': run},
            {'Key': 'HomelabExperiment', 'Value': 'karpenter-cpu-image'}]


def tags(run, *kinds):
    return [dict(ResourceType=k, Tags=labels(run)) for k in kinds]


def launch(run, subnet, sg, ca):
    start_time(run)
    require(re.fullmatch('subnet-[a-f0-9]{17}', subnet) and
            re.fullmatch('sg-[a-f0-9]{17}', sg), 'invalid network')
    return dict(ImageId=IMAGE, ClientToken=run, MinCount=1, MaxCount=1,
                InstanceType='t3.small', InstanceInitiatedShutdownBehavior='stop',
                MetadataOptions=dict(HttpTokens='required', HttpPutResponseHopLimit=1),
                CreditSpecification=dict(CpuCredits='standard'),
                UserData=render_builder.render(ACCOUNT, ca, run),
                NetworkInterfaces=[dict(DeviceIndex=0, AssociatePublicIpAddress=True,
                                        SubnetId=subnet, Groups=[sg], DeleteOnTermination=True)],
                BlockDeviceMappings=[dict(DeviceName='/dev/sda1', Ebs=dict(
                    VolumeSize=8, VolumeType='gp3', DeleteOnTermination=True, Encrypted=True))],
                TagSpecifications=tags(run, 'instance', 'volume', 'network-interface'))


def clients():
    import boto3
    from botocore.config import Config
    session = boto3.Session(region_name=REGION)
    config = Config(ignore_configured_endpoint_urls=True, connect_timeout=4, read_timeout=8,
                    retries={'total_max_attempts': 1})
    return session.client('sts', config=config), session.client('ec2', config=config)


def dry_run(fn, **params):
    from botocore.exceptions import ClientError
    try:
        fn(DryRun=True, **params)
    except ClientError as exc:
        if exc.response['Error']['Code'] == 'DryRunOperation':
            return
        raise
    raise ValueError('missing dry run response')


def timer(run, iid=None):
    def systemctl(*args):
        return subprocess.check_output(['systemctl', '--user', *args], text=True, timeout=5)
    systemctl('is-active', '--quiet', run + '.timer')
    cmd = systemctl('show', '--value', '-p', 'ExecStart', run + '.service')
    script = Path(__file__).resolve().parents[1] / 'guard/builder_guard.py'
    require(f' {script} {run} --confirm-reap {run} ;' in cmd, 'reap not armed')
    path = STATE / (run + '.json')
    require(not STATE.is_symlink() and STATE.stat().st_uid == os.getuid()
            and STATE.stat().st_mode & 0o077 == 0 and not path.is_symlink()
            and 0 <= time.time() - path.stat().st_mtime < 120, 'stale guard')
    seen = json.loads(path.read_text())
    require(seen == [] or (iid and seen == [iid]), 'guard history mismatch')
    return seen


class Builder:
    def __init__(self, run, sts, ec):
        self.run, self.start, self.sts, self.ec = run, start_time(run), sts, ec

    def identity(self):
        require(self.ec.meta.region_name == REGION and
                self.sts.get_caller_identity()['Account'] == ACCOUNT, 'wrong target')

    def before(self, limit):
        require(0 <= time.time() - self.start < limit, 'deadline')

    def preflight(self, request, reviewed_ssh_cidr=None):
        self.identity()
        net, = request['NetworkInterfaces']
        group, = self.ec.describe_security_groups(GroupIds=net['Groups'])['SecurityGroups']
        subnet, = self.ec.describe_subnets(SubnetIds=[net['SubnetId']])['Subnets']
        rules = group['IpPermissions']
        if reviewed_ssh_cidr:
            require(ipaddress.IPv4Network(reviewed_ssh_cidr).prefixlen >= 24, 'SSH scope')
            rule, = rules
            source, = rule['IpRanges']
            require(rule['IpProtocol'] == 'tcp' and rule['FromPort'] == rule['ToPort'] == 22
                    and source['CidrIp'] == reviewed_ssh_cidr and not rule.get('Ipv6Ranges')
                    and not rule.get('UserIdGroupPairs') and not rule.get('PrefixListIds'), 'SSH rule')
        else:
            require(not rules, 'inbound traffic')
        require(group['VpcId'] == subnet['VpcId']
                and group['OwnerId'] == subnet['OwnerId'] == ACCOUNT, 'network')
        require(not self.ec.describe_instances(Filters=[
            dict(Name='instance-state-name', Values=sorted(ACTIVE))])['Reservations'], 'overlap')
        dry_run(self.ec.run_instances, **request)
        require(timer(self.run) == [], 'run already used')
        self.before(480)

    def fetch(self, iid):
        self.identity()
        row, = self.ec.describe_instances(InstanceIds=[iid])['Reservations']
        obj, = row['Instances']
        require(row['OwnerId'] == ACCOUNT and obj['InstanceId'] == iid and
                obj['ImageId'] == IMAGE and obj['InstanceType'] == 't3.small' and
                'IamInstanceProfile' not in obj and not obj.get('KeyName') and
                re.fullmatch(REGION + '[a-z]', obj['Placement']['AvailabilityZone']) and
                obj['LaunchTime'].timestamp() >= self.start and
                all(t in obj['Tags'] for t in labels(self.run)), 'builder mismatch')
        return obj

    def ready(self, iid):
        success = False
        while True:
            self.before(1500)
            seen = timer(self.run, iid)
            obj = self.fetch(iid)
            state = obj['State']['Name']
            require(state in ACTIVE, 'unexpected state')
            if state != 'pending':
                out = self.ec.get_console_output(InstanceId=iid, Latest=True)
                lines = (out.get('Output') or '').splitlines()
                require(not any('HOMELAB_BUILD_FAILED' in l for l in lines), 'builder failed')
                success |= 'HOMELAB_BUILD_OK ' + self.run in lines
                if success and state == 'stopped' and seen == [iid]:
                    return self.root(obj)
            time.sleep(10)

    def root(self, obj):
        device, = obj['BlockDeviceMappings']
        require(device['DeviceName'] == '/dev/sda1' and device['Ebs']['DeleteOnTermination'],
                'root mapping')
        vid = device['Ebs']['VolumeId']
        volume, = self.ec.describe_volumes(VolumeIds=[vid])['Volumes']
        require(volume['Encrypted'] and volume['VolumeType'] == 'gp3' and volume['Size'] == 8
                and all(t in volume['Tags'] for t in labels(self.run)), 'unexpected volume')
        return vid

    def verify(self, aid, vid):
        while True:
            self.before(2700)
            images = self.ec.describe_images(Owners=['self'], Filters=[
                dict(Name='image-id', Values=[aid])])['Images']
            if images:
                im, = images
                if im['State'] == 'available':
                    break
                require(im['State'] == 'pending', 'image failed')
            time.sleep(15)
        require(im['ImageId'] == aid and im['Name'] == 'homelab-' + self.run and not im['Public']
                and im['Architecture'] == 'x86_64' and im['RootDeviceName'] == '/dev/sda1', 'image')
        # Ubuntu may retain two virtual instance-store mappings in the AMI.
        mappings = im['BlockDeviceMappings']
        root, = [m for m in mappings if m['DeviceName'] == im['RootDeviceName']]
        require(set(root) == {'DeviceName', 'Ebs'}, 'root mapping')
        extra = [m for m in mappings if m['DeviceName'] != im['RootDeviceName']]
        require(not extra or (len(extra) == 2 and
                dict(DeviceName='/dev/sdb', VirtualName='ephemeral0') in extra and
                dict(DeviceName='/dev/sdc', VirtualName='ephemeral1') in extra), 'virtual mappings')
        sid = root['Ebs']['SnapshotId']
        snap, = self.ec.describe_snapshots(OwnerIds=['self'], SnapshotIds=[sid])['Snapshots']
        for obj in (im, snap):
            require(obj['OwnerId'] == ACCOUNT and all(t in obj['Tags'] for t in labels(self.run)),
                    'ownership')
        require(snap['SnapshotId'] == sid and snap['State'] == 'completed' and snap['Encrypted']
                and snap['VolumeSize'] == 8 and snap['VolumeId'] == vid, 'snapshot')
        return sid

    def execute(self, request, reviewed_ssh_cidr=None):
        self.preflight(request, reviewed_ssh_cidr)
        instances = self.ec.run_instances(**request)['Instances']
        obj, = instances
        iid = obj['InstanceId']
        try:
            dry_run(self.ec.terminate_instances, InstanceIds=[iid])
            vid = self.ready(iid)
            args = dict(InstanceId=iid, Name='homelab-' + self.run, NoReboot=True,
                        TagSpecifications=tags(self.run, 'image', 'snapshot'))
            dry_run(self.ec.create_image, **args)
            require(timer(self.run, iid) == [iid], 'missing guard observation')
            current = self.fetch(iid)
            require(current['State']['Name'] == 'stopped' and self.root(current) == vid, 'changed')
            self.before(1800)
            aid = self.ec.create_image(**args)['ImageId']
        finally:
            if self.fetch(iid)['State']['Name'] in ACTIVE:
                self.ec.terminate_instances(InstanceIds=[iid])
        sid = self.verify(aid, vid)
        require(self.fetch(iid)['State']['Name'] == 'terminated', 'verify termination')
        return dict(image=aid, snapshot=sid)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument('run')
    for name in ('ca-sha256', 'subnet', 'sg'):
        cli.add_argument('--' + name, required=True)
    cli.add_argument('--reviewed-ssh-cidr')
    cli.add_argument('--confirm-build')
    args = cli.parse_args(argv)
    require(args.confirm_build in (None, args.run), 'confirmation mismatch')
    req = launch(args.run, args.subnet, args.sg, args.ca_sha256)
    plan = dict(run=args.run, dry_run=args.confirm_build is None, region=REGION,
                instance_type=req['InstanceType'],
                payload_sha256=hashlib.sha256(req['UserData'].encode()).hexdigest())
    if args.confirm_build is not None:
        plan.update(Builder(args.run, *clients()).execute(req, args.reviewed_ssh_cidr))
    print(json.dumps(plan))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        sys.exit(f'{type(exc).__name__}: build stopped. Check timer and all run-tagged resources.')
