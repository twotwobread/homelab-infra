import json
import tempfile
import unittest
from unittest.mock import patch

import builder_guard
import guard

RUN = 'build-20270101T000000Z-1a2b3c4d'
START = 1798761600
ONE = 'i-' + '1' * 17
TWO = 'i-' + '2' * 17


def builder(iid=ONE):
    return {
        'InstanceId': iid, 'InstanceType': 't3.small', 'ImageId': 'ami-0989d715481214803',
        'Placement': {'AvailabilityZone': 'ap-northeast-2b'},
        'LaunchTime': '2027-01-01T00:00:03Z', 'State': {'Name': 'running'},
        'Tags': [{'Key': 'HomelabRun', 'Value': RUN},
                 {'Key': 'HomelabExperiment', 'Value': 'karpenter-cpu-image'},
                 {'Key': 'Other', 'Value': 'do-not-print'}],
    }


class BuilderGuardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = tmp.name
        self.account = self.owner = '579138739082'
        self.instances = [builder()]
        self.recheck = None
        self.killed = []
        api = patch.object(guard, 'aws', side_effect=self.fake)
        self.addCleanup(api.stop)
        api.start()

    def fake(self, service, method, *args):
        if method == 'get-caller-identity':
            return {'Account': self.account}
        self.assertEqual(service, 'ec2')
        if method == 'describe-instances':
            if '--instance-ids' in args:
                rows = self.recheck if self.recheck is not None else [
                    row for row in self.instances if row['InstanceId'] == args[-1]]
            else:
                self.assertEqual(args, ('--filters', 'Name=tag:HomelabRun,Values=' + RUN))
                rows = self.instances
            return {'Reservations': [{'OwnerId': self.owner, 'Instances': rows}]}
        self.assertEqual(method, 'terminate-instances')
        self.assertEqual(args, ('--instance-ids', args[-1]))
        self.killed.append(args[-1])
        return {'TerminatingInstances': [{'InstanceId': args[-1]}]}

    def scan(self, elapsed=2100, confirm=None, run=RUN):
        return builder_guard.scan(run, self.path, confirm, START + elapsed)

    def test_deadline(self):
        self.scan(2099, RUN)
        report = self.scan()
        self.assertEqual(report['phase'], 'reap')
        self.assertNotIn('do-not-print', json.dumps(report))
        self.assertFalse(self.killed)
        self.scan(2100, RUN)
        self.assertEqual(self.killed, [ONE])

    def test_multiple(self):
        self.instances.append(builder(TWO))
        self.scan(50)
        self.assertFalse(self.killed)
        self.scan(50, RUN)
        self.assertCountEqual(self.killed, [ONE, TWO])

    def test_replacement(self):
        self.scan(50, RUN)
        self.instances = [builder(TWO)]
        self.scan(51, RUN)
        self.assertEqual(self.killed, [TWO])

    def test_wrong_target_or_confirmation(self):
        for run in ('*', 'cpu-20270101T000000Z-1a2b3c4d', RUN + '*'):
            with self.assertRaises(ValueError):
                self.scan(run=run)
        with self.assertRaises(ValueError):
            self.scan(confirm='wrong')
        for key in ('owner', 'account'):
            setattr(self, key, '000000000000')
            with self.assertRaises(ValueError):
                self.scan(confirm=RUN)
            setattr(self, key, guard.ACCOUNT)
        self.assertFalse(self.killed)

    def test_recheck(self):
        for patch_row in ({'InstanceId': TWO}, {'ImageId': 'unknown'}, {'InstanceType': 'm5.large'},
                          {'Tags': []}, {'IamInstanceProfile': {}}, {'Placement': {}},
                          {'LaunchTime': '2026-12-31T23:59:59Z'}):
            self.recheck = [dict(builder(), **patch_row)]
            with self.assertRaises(ValueError):
                self.scan(confirm=RUN)
        self.assertFalse(self.killed)

    def test_already_gone(self):
        self.instances[0]['State']['Name'] = 'terminated'
        self.scan(confirm=RUN)
        self.assertFalse(self.killed)
