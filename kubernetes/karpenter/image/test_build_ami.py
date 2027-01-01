"""Offline contract tests. Never resolve AWS credentials."""
import json
import tempfile
from pathlib import Path
from datetime import datetime, timezone
from unittest import TestCase, mock

import build_ami as b


RUN = 'build-20260101T000000Z-abcdef12'
IID = 'i-' + '1'*17
VOL = 'vol-' + '1'*17
AMI = 'ami-' + '1'*17
SNAP = 'snap-' + '1'*17
SUB = 'subnet-' + '1'*17
SG = 'sg-' + '1'*17


class Build(TestCase):
    def test_dry_by_default(self):
        args = [RUN, '--ca-sha256', 'a'*64, '--subnet', SUB, '--sg', SG]
        with mock.patch.object(b, 'clients') as clients, mock.patch('builtins.print') as output:
            b.main(args)
            clients.assert_not_called()
            self.assertTrue(json.loads(output.call_args.args[0])['dry_run'])
            with self.assertRaises(ValueError):
                b.main(args + ['--confirm-build', 'other'])
            clients.assert_not_called()

    def test_request(self):
        p = b.launch(RUN, SUB, SG, 'a'*64)
        self.assertEqual((p['MinCount'], p['MaxCount'], p['InstanceType']), (1, 1, 't3.small'))
        self.assertEqual(p['ImageId'], b.IMAGE)
        self.assertEqual(p['ClientToken'], RUN)
        self.assertNotIn('IamInstanceProfile', p)
        self.assertNotIn('KeyName', p)
        self.assertEqual(p['BlockDeviceMappings'][0]['Ebs'],
                         dict(VolumeSize=8, VolumeType='gp3', DeleteOnTermination=True, Encrypted=True))
        self.assertIn('HOMELAB_BUILD_OK ' + RUN, p['UserData'])
        self.assertLessEqual(len(p['UserData'].encode()), 16384)

    def setUp(self):
        self.ec = mock.Mock()
        self.ec.meta.region_name = b.REGION
        sts = mock.Mock()
        sts.get_caller_identity.return_value = {'Account': b.ACCOUNT}
        self.b = b.Builder(RUN, sts, self.ec)
        self.object = dict(InstanceId=IID, ImageId=b.IMAGE, InstanceType='t3.small',
                           Tags=b.labels(RUN), Placement=dict(AvailabilityZone=b.REGION + 'a'),
                           LaunchTime=datetime(2026, 1, 1, tzinfo=timezone.utc),
                           BlockDeviceMappings=[dict(DeviceName='/dev/sda1',
                                                     Ebs=dict(VolumeId=VOL, DeleteOnTermination=True))])
        self.ec.describe_volumes.return_value = dict(Volumes=[dict(
            Tags=b.labels(RUN), Encrypted=True, Size=8, VolumeType='gp3')])
        self.image = dict(Tags=b.labels(RUN), OwnerId=b.ACCOUNT, Public=False, Architecture='x86_64',
                          RootDeviceName='/dev/sda1', State='available', Name='homelab-'+RUN,
                          ImageId=AMI, BlockDeviceMappings=[dict(DeviceName='/dev/sda1',
                                                                Ebs=dict(SnapshotId=SNAP))])
        self.snap = dict(SnapshotId=SNAP, VolumeId=VOL, Encrypted=True, VolumeSize=8, State='completed',
                         OwnerId=b.ACCOUNT, Tags=b.labels(RUN))
        self.ec.describe_images.return_value = dict(Images=[self.image])
        self.ec.describe_snapshots.return_value = dict(Snapshots=[self.snap])
        self.ec.run_instances.return_value = dict(Instances=[dict(InstanceId=IID)])
        self.ec.create_image.return_value = dict(ImageId=AMI)
        self.ec.describe_instances.return_value = dict(Reservations=[])
        self.ec.describe_subnets.return_value = dict(Subnets=[dict(VpcId='vpc', OwnerId=b.ACCOUNT)])
        self.group = dict(VpcId='vpc', OwnerId=b.ACCOUNT, IpPermissions=[])
        self.ec.describe_security_groups.return_value = dict(SecurityGroups=[self.group])
        timer = mock.patch('build_ami.timer', side_effect=lambda run, iid=None: [iid] if iid else [])
        timer.start()
        self.addCleanup(timer.stop)
        for target, value in [('dry_run', None), ('time.sleep', None),
                              ('time.time', b.start_time(RUN)+10)]:
            patcher = mock.patch('build_ami.' + target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.request = b.launch(RUN, SUB, SG, 'a'*64)

    def row(self, state, **overrides):
        return dict(Reservations=[dict(OwnerId=b.ACCOUNT, Instances=[
            dict(self.object, State={'Name': state}, **overrides)])])

    def test_marker_before_stop(self):
        self.ec.describe_instances.side_effect = [dict(Reservations=[]), self.row('running'),
                self.row('stopping'), self.row('stopped'), self.row('stopped'), self.row('stopped'),
                self.row('terminated')]
        self.ec.get_console_output.side_effect = [dict(Output='HOMELAB_BUILD_OK ' + RUN),
                                                  {}, dict(Output=None)]
        self.assertEqual(self.b.execute(self.request), dict(image=AMI, snapshot=SNAP))
        self.ec.run_instances.assert_called_once()
        self.ec.create_image.assert_called_once_with(InstanceId=IID, Name='homelab-'+RUN,
                    NoReboot=True, TagSpecifications=b.tags(RUN, 'image', 'snapshot'))
        self.ec.terminate_instances.assert_called_once_with(InstanceIds=[IID])

    def test_missing_marker_times_out(self):
        self.ec.describe_instances.side_effect = [dict(Reservations=[]), self.row('stopped'),
                                                   self.row('stopped')]
        self.ec.get_console_output.return_value = dict(Output='HOMELAB_BUILD_OK other')
        b.time.time.side_effect = [self.b.start+1, self.b.start+2, self.b.start+1500]
        with self.assertRaises(ValueError):
            self.b.execute(self.request)
        self.ec.create_image.assert_not_called()
        self.ec.terminate_instances.assert_called_once()

    def test_failure_after_success_rejects_image(self):
        self.ec.describe_instances.side_effect = [dict(Reservations=[]), self.row('running'),
                                                  self.row('stopped'), self.row('stopped')]
        self.ec.get_console_output.side_effect = [dict(Output='HOMELAB_BUILD_OK ' + RUN),
                                                  dict(Output='HOMELAB_BUILD_FAILED ' + RUN)]
        with self.assertRaises(ValueError):
            self.b.execute(self.request)
        self.ec.create_image.assert_not_called()
        self.ec.terminate_instances.assert_called_once()

    def test_wrong_profile_before_termination(self):
        self.ec.describe_instances.side_effect = [dict(Reservations=[]), self.row('running'),
                                                   self.row('running', IamInstanceProfile={})]
        self.ec.get_console_output.return_value = dict(Output='HOMELAB_BUILD_FAILED ' + RUN)
        with self.assertRaises(ValueError):
            self.b.execute(self.request)
        self.ec.terminate_instances.assert_not_called()

    def test_image_mappings(self):
        root, = self.image['BlockDeviceMappings']
        first = dict(DeviceName='/dev/sdb', VirtualName='ephemeral0')
        second = dict(DeviceName='/dev/sdc', VirtualName='ephemeral1')
        for mappings in ([root], [second, root, first]):
            with mock.patch.dict(self.image, BlockDeviceMappings=mappings):
                self.assertEqual(self.b.verify(AMI, VOL), SNAP)
        self.ec.describe_snapshots.reset_mock()
        for bad in ([], [first, second], [root, first], [root, root], [root, first, first],
                    [root, first, second, second], [root, first, dict(second, Ebs=root['Ebs'])],
                    [root, first, dict(second, DeviceName='/dev/sdd')],
                    [root, first, dict(second, VirtualName='ephemeral2')],
                    [dict(root, VirtualName='ephemeral0')]):
            with self.subTest(mappings=bad), mock.patch.dict(self.image, BlockDeviceMappings=bad):
                with self.assertRaises(ValueError):
                    self.b.verify(AMI, VOL)
        self.ec.describe_snapshots.assert_not_called()

    def test_metadata(self):
        for resource, key, bad in [(self.image, 'Public', True), (self.image, 'Tags', []),
                                   (self.snap, 'OwnerId', 'other'), (self.snap, 'VolumeId', 'other'),
                                   (self.snap, 'Encrypted', False), (self.snap, 'Tags', [])]:
            with self.subTest(key=key), mock.patch.dict(resource, {key: bad}):
                with self.assertRaises(ValueError):
                    self.b.verify(AMI, VOL)

    def test_guard_required(self):
        b.timer.side_effect = ValueError()
        with self.assertRaises(ValueError):
            self.b.execute(self.request)
        self.ec.run_instances.assert_not_called()

    def test_wrong_account(self):
        self.b.sts.get_caller_identity.return_value = dict(Account='other')
        with self.assertRaises(ValueError):
            self.b.execute(self.request)
        self.ec.run_instances.assert_not_called()

    def test_reviewed_single_ssh_only(self):
        cidr = '192.0.2.1/32'
        source = dict(IpProtocol='tcp', FromPort=22, ToPort=22, IpRanges=[dict(CidrIp=cidr)])
        self.group['IpPermissions'] = [source]
        with self.assertRaises(ValueError):
            self.b.preflight(self.request)
        self.b.preflight(self.request, cidr)
        for override in [dict(Ipv6Ranges=[{}]), dict(UserIdGroupPairs=[{}]), dict(FromPort=21),
                         dict(IpRanges=[dict(CidrIp='0.0.0.0/0')]), dict(IpProtocol='udp')]:
            with mock.patch.dict(source, override), self.assertRaises(ValueError):
                self.b.preflight(self.request, cidr)


class Timer(TestCase):
    def test_exact_target_history_and_command(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(b, 'STATE', Path(tmp)), \
                mock.patch.object(b.subprocess, 'check_output') as output:
            path = Path(tmp) / (RUN + '.json')
            path.write_text('[]')
            script = Path(b.__file__).resolve().parents[1] / 'guard/builder_guard.py'
            output.return_value = f'argv[]=/usr/bin/python3 -B {script} {RUN} --confirm-reap {RUN} ;'
            self.assertEqual(b.timer(RUN), [])
            path.write_text(json.dumps([IID]))
            with self.assertRaises(ValueError):
                b.timer(RUN)
            self.assertEqual(b.timer(RUN, IID), [IID])
            with mock.patch.object(b.time, 'time', return_value=path.stat().st_mtime+121):
                with self.assertRaises(ValueError):
                    b.timer(RUN, IID)
            output.return_value = f'argv[]=/usr/bin/python3 -B {script} {RUN} ;'
            with self.assertRaises(ValueError):
                b.timer(RUN, IID)
