import tempfile
import unittest
from unittest.mock import patch

import guard

RUN = 'cpu-20270101T000000Z-11112222'
START = 1798761600
I = 'i-' + '1' * 17
J = 'i-' + '2' * 17
VOL = 'vol-' + 'a' * 17
ENI = 'eni-' + '3' * 17


def worker(i=I):
    return {
        'InstanceId': i, 'InstanceType': 't3.small',
        'LaunchTime': '2027-01-01T00:00:01.000Z',
        'Placement': {'AvailabilityZone': 'ap-northeast-2a'},
        'State': {'Name': 'running'},
        'IamInstanceProfile': {'Arn': guard.PROFILE},
        'Tags': [{'Key': k, 'Value': v} for k, v in guard.tags(RUN).items()],
        'BlockDeviceMappings': [{'Ebs': {'VolumeId': VOL, 'DeleteOnTermination': True}}],
        'NetworkInterfaces': [{'NetworkInterfaceId': ENI}],
    }


class GuardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = tmp.name
        self.instances = [worker()]
        self.owner = self.account = guard.ACCOUNT
        self.responses = {'describe-volumes': {'Volumes': []},
                          'describe-network-interfaces': {'NetworkInterfaces': []},
                          'describe-launch-templates': {'LaunchTemplates': []}}
        self.killed = []
        self.recheck = None
        cli = patch.object(guard, 'aws', side_effect=self.fake)
        self.addCleanup(cli.stop)
        cli.start()

    def fake(self, service, method, *args):
        if method == 'get-caller-identity':
            return {'Account': self.account}
        if method == 'describe-instances':
            data = self.instances
            if '--instance-ids' in args:
                data = self.recheck if self.recheck is not None else [
                    row for row in data if row['InstanceId'] == args[-1]]
            return {'Reservations': [{'OwnerId': self.owner, 'Instances': data}]}
        if method == 'terminate-instances':
            self.killed.append(args[-1])
            return {'TerminatingInstances': [{'InstanceId': args[-1]}]}
        return self.responses[method]

    def scan(self, seconds=100, confirm=None, run=RUN):
        return guard.scan(run, self.path, confirm, START + seconds)

    def test_deadlines_read_only(self):
        self.assertEqual(self.scan()['phase'], 'observe')
        self.assertEqual(self.scan(600)['phase'], 'check-ready')
        self.assertEqual(self.scan(2100)['phase'], 'drain')
        self.assertEqual(self.scan(2400)['phase'], 'reap')
        self.assertFalse(self.killed)

    def test_prearmed(self):
        self.scan(confirm=RUN)
        self.assertFalse(self.killed)
        self.scan(2400, RUN)
        self.assertEqual(self.killed, [I])

    def test_wrong_run_and_account(self):
        for run in ('*', RUN + '*', 'cpu-20990101T000000Z-11223344'):
            with self.assertRaises(ValueError):
                self.scan(run=run)
        with self.assertRaises(ValueError):
            self.scan(2500, 'different')
        self.account = '000000000000'
        with self.assertRaises(ValueError):
            self.scan(2500, RUN)
        self.assertFalse(self.killed)

    def test_ownership(self):
        for change in ({'Tags': []}, {'IamInstanceProfile': {}}, {'InstanceType': 't3.nano'},
                       {'LaunchTime': '2026-12-31T23:59:59Z'}, {'Placement': {}}):
            self.instances = [dict(worker(), **change)]
            with self.assertRaises(ValueError):
                self.scan(2500, RUN)
        self.instances = [worker()]
        self.owner = '000000000000'
        with self.assertRaises(ValueError):
            self.scan(2500, RUN)
        self.assertFalse(self.killed)

    def test_revalidate(self):
        self.recheck = [dict(worker(), Tags=[])]
        with self.assertRaises(ValueError):
            self.scan(2500, RUN)
        self.assertFalse(self.killed)

    def test_replacement(self):
        self.scan()
        self.instances = [worker(J)]
        self.assertEqual(self.scan(200)['phase'], 'reap')
        self.assertFalse(self.killed)
        self.scan(201, RUN)
        self.assertEqual(self.killed, [J])

    def test_parallel(self):
        self.instances.append(worker(J))
        self.scan(100, RUN)
        self.assertCountEqual(self.killed, [I, J])

    def test_residuals(self):
        self.scan()
        self.instances[0]['State']['Name'] = 'terminated'
        self.responses['describe-volumes']['Volumes'] = [{'VolumeId': VOL}]
        self.responses['describe-network-interfaces']['NetworkInterfaces'] = [{'NetworkInterfaceId': ENI}]
        self.responses['describe-launch-templates']['LaunchTemplates'] = [{'LaunchTemplateId': 'lt-' + '1'*17}]
        r = self.scan(2500, RUN)
        self.assertEqual(r['volumes'], [VOL])
        self.assertEqual(r['interfaces'], [ENI])
        self.assertTrue(r['templates'])
        self.assertFalse(r['aws_clear'])
        self.assertFalse(self.killed)
        self.responses = {k: {next(iter(v)): []} for k, v in self.responses.items()}
        self.assertTrue(self.scan(2501)['aws_clear'])

    def test_missing_is_not_termination(self):
        self.scan()
        self.instances = []
        self.assertFalse(self.scan(2500)['aws_clear'])

    def test_missing_attachments_for_replacement(self):
        self.scan()
        self.instances[0]['State']['Name'] = 'terminated'
        self.instances.append(dict(worker(J), State={'Name': 'terminated'}, NetworkInterfaces=[]))
        self.assertFalse(self.scan(2500)['aws_clear'])

    def test_unowned_neighbor_blocks_mutation(self):
        self.instances.append(dict(worker(J), Tags=[]))
        with self.assertRaises(ValueError):
            self.scan(2500, RUN)
        self.assertFalse(self.killed)

    def test_changed_id_on_recheck(self):
        self.recheck = [worker(J)]
        with self.assertRaises(ValueError):
            self.scan(2500, RUN)
        self.assertFalse(self.killed)

    def test_explicit_empty_pool(self):
        for tag in self.instances[0]['Tags']:
            if tag['Key'] == 'karpenter.sh/nodepool':
                tag['Value'] = ''
        self.scan(2400, RUN)
        self.assertEqual(self.killed, [I])

    def test_empty_pool_still_requires_all_other_tags(self):
        for missing in ('HomelabPool', 'HomelabRun', 'HomelabExperiment',
                        'karpenter.k8s.aws/ec2nodeclass', 'kubernetes.io/cluster/homelab',
                        'eks:eks-cluster-name', 'karpenter.sh/nodepool'):
            labels = dict(guard.tags(RUN), **{'karpenter.sh/nodepool': ''})
            labels.pop(missing, None)
            self.instances[0]['Tags'] = [{'Key': k, 'Value': v} for k, v in labels.items()]
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                self.scan(2400, RUN)
        self.assertFalse(self.killed)

    def test_other_pool_never_reaped(self):
        for override in ({'HomelabPool': 'another', 'karpenter.sh/nodepool': ''},
                         {'karpenter.sh/nodepool': 'another'}, {'karpenter.sh/nodepool': None}):
            labels = dict(guard.tags(RUN), **override)
            self.recheck = [dict(worker(), Tags=[{'Key': k, 'Value': v} for k, v in labels.items()])]
            with self.assertRaises(ValueError):
                self.scan(2400, RUN)
        self.assertFalse(self.killed)

    def test_profile_removed_after_verified_termination(self):
        self.scan()
        row = self.instances[0]
        del row['IamInstanceProfile']
        row['State']['Name'] = 'terminated'
        self.assertTrue(self.scan(2500, RUN)['aws_clear'])
        self.assertFalse(self.killed)

    def test_missing_profile_never_authorizes_termination(self):
        self.scan()
        row = self.instances[0]
        del row['IamInstanceProfile']
        for state in ('running', 'stopped', 'shutting-down'):
            row['State']['Name'] = state
            with self.assertRaises(ValueError):
                self.scan(2500, RUN)
        row['State']['Name'] = 'terminated'
        for override in ({'InstanceId': J}, {'IamInstanceProfile': None},
                         {'IamInstanceProfile': {}}, {'IamInstanceProfile': {'Arn': 'other'}},
                         {'Tags': []}):
            self.instances = [dict(row, **override)]
            with self.assertRaises(ValueError):
                self.scan(2500, RUN)
        self.instances = [worker()]
        self.recheck = [row]
        with self.assertRaises(ValueError):
            self.scan(2500, RUN)
        self.assertFalse(self.killed)
