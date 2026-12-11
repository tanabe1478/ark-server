import json
import os
from pathlib import Path
import tempfile
import unittest

from scripts import compose_retention as r


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'ark'
        self.stage = Path(self.tmp.name) / 'stage'
        for folder in ('backups', 'config', 'logs/shutdown', 'logs/updates', 'logs/process'):
            (self.root / folder).mkdir(parents=True)
        self.clock = 1_000_000

    def tearDown(self):
        self.tmp.cleanup()

    def folder(self, base, name):
        path = base / name
        path.mkdir(parents=True)
        (path / 'data').write_bytes(b'x')
        self.clock += 10
        os.utime(path, (self.clock, self.clock))
        return path

    def snapshot(self, kind):
        return self.folder(self.root / 'backups', kind + '-' + os.urandom(16).hex())

    def names(self):
        return {path.name for path in (self.root / 'backups').iterdir()}

    def test_keeps_the_newest_of_each_kind_and_what_records_name(self):
        stops = [self.snapshot('process-shutdown') for _ in range(5)]
        configs = [self.snapshot('compose-config') for _ in range(3)]
        updates = [self.snapshot('update') for _ in range(2)]
        # The oldest stop is still named by the last stop receipt: never removed.
        (self.root / 'logs/shutdown/last-stop.json').write_text(json.dumps({'snapshot': 'backups/' + stops[0].name}))
        other = self.folder(self.root / 'backups', 'compose-map-' + 'a' * 32)
        unknown = self.folder(self.root / 'backups', 'something-else')
        removed = r.prune(self.root, self.stage, {'job': 'b' * 32, 'phase': 'completed'})['removed']
        self.assertEqual(self.names(), {stops[0].name, stops[3].name, stops[4].name, configs[2].name,
                                        updates[1].name, other.name, unknown.name})
        self.assertEqual(len(removed), 2 + 2 + 1)

    def test_nothing_is_pruned_during_an_update_or_pending_maintenance(self):
        stops = [self.snapshot('process-shutdown') for _ in range(4)]
        self.assertEqual(r.prune(self.root, self.stage, {'job': 'b' * 32, 'phase': 'qualifying'}), {'skipped': 'update_in_progress'})
        (self.root / 'config/compose-config.pending.json').write_text('{}')
        r.prune(self.root, self.stage, None)
        self.assertEqual(self.names(), {path.name for path in stops})

    def test_old_stage_jobs_and_sources_go_but_the_current_job_stays(self):
        current = self.folder(self.stage / 'jobs', 'c' * 32)
        jobs = [self.folder(self.stage / 'jobs', os.urandom(16).hex()) for _ in range(4)]
        sources = [self.folder(self.stage / 'source', os.urandom(32).hex()) for _ in range(5)]
        loose = self.folder(self.stage, 'initial-' + 'd' * 32)
        r.prune(self.root, self.stage, {'job': current.name, 'phase': 'candidate_rejected'})
        self.assertEqual({path.name for path in (self.stage / 'jobs').iterdir()}, {current.name, jobs[2].name, jobs[3].name})
        self.assertEqual({path.name for path in (self.stage / 'source').iterdir()}, {path.name for path in sources[2:]})
        self.assertTrue(loose.exists())
        self.assertIn('removed', json.loads((self.root / 'logs/updates/retention.json').read_text()))


if __name__ == '__main__':
    unittest.main()
