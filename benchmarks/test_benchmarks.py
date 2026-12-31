import tempfile
import unittest
from pathlib import Path

from .data import load, split, verify
from .importers import prepare
from .metrics import counts, curve, events, metrics
from .report import render
from .run import evaluate


class OfflineTests(unittest.TestCase):
    def test_checksum(self):
        with self.assertRaises(ValueError):
            verify('machine.csv', b'corrupt')

    def test_ties_and_no_positives(self):
        _, ranking = curve([(7, True), (7, False)])
        self.assertEqual(ranking, {'roc_auc':.5, 'average_precision':.5})
        self.assertIsNone(metrics([0,2,0,4])['recall'])
        self.assertEqual(curve([(0, False)]), ([], {}))
        self.assertEqual(counts([1,1,1,0], [1,0,0,0]), [1,0,2,1])

    def test_stale_and_fresh_alarms(self):
        data = events(range(6), [0,1,0,1,1,1], [1,1,0,0,1,1])
        self.assertEqual(data['delays'], [None,1])
        self.assertEqual(data['false_starts'], 1)
        self.assertEqual(data['closed_seconds'], [2])
        self.assertTrue(data['still_active'])

    def test_machine_split(self):
        rows = [dict(machine=m, time=i) for m in 'AB' for i in range(3)]
        train, test = split(rows,'B',2)
        self.assertEqual(train, rows[:2])
        self.assertEqual(test, rows[-1:])
        with self.assertRaises(ValueError):
            split(rows,'A',4)

    def test_smoke_regression(self):
        data, points = evaluate(['smoke'], False, False, 100, 100)
        self.assertEqual(len(list(load('smoke'))), 400)
        self.assertEqual(points[-1][1:3], [1,1])
        result = dict(revision='test', utc='test', datasets={'smoke':data})
        with tempfile.TemporaryDirectory() as tmp:
            render(Path(tmp), result, True)
            data['board']['current']['tp'] += 1
            with self.assertRaises(SystemExit):
                render(Path(tmp), result, True)

    def test_importers(self):
        with tempfile.TemporaryDirectory() as tmp:
            def file(name, text):
                p = Path(tmp)/name
                p.write_text(text)
                return p

            fixtures = {
                'xjtu': [file('1.csv','H,V\n3,4\n3,4\n')],
                'ims': [file('2004.02.12.10.32.39','3 4\n3 4\n')],
                'hydraulic': [file('profile.txt','90 100 0 130 1'),file('PS1.txt','1 2 3')],
                'cmapss': [file('train.txt', '1 2 ' + '3 '*24)],
                'metropt': [file('m.csv',',timestamp,P\n0,2020-01-01 12:00:01,3')],
                'ai4i': [file('a.csv','Air temperature [K],Process temperature [K],Rotational speed [rpm],'
                              'Torque [Nm],Tool wear [min],Machine failure,TWF\n1,2,3,4,5,1,1')]
            }
            for kind, paths in fixtures.items():
                with self.subTest(kind=kind):
                    row, = prepare(kind, paths, 'test')
                    self.assertEqual(row[2], {'xjtu':[3,4], 'ims':[3,4], 'hydraulic':[2],
                                              'cmapss':[3]*24, 'metropt':[3], 'ai4i':[1,2,3,4,5]}[kind])
