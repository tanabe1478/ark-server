"""Keep only the newest preservations; the owner does not want old backups.

Every stop copies Saved (6-12 GB on ASA) and every update leaves a staging
folder, so without pruning the disk fills and updates are deferred. This
never touches a folder that a record still names, never runs while an
update or configuration is pending, and only removes names it created.
"""
from pathlib import Path
import re
import shutil

from . import ark_shutdown as n

# Folder prefix under backups/ -> how many of the newest to keep.
KEEP = {
    'process-shutdown': 2,
    'docker-shutdown': 1,
    'shutdown': 1,
    'update': 1,
    'update-input': 1,
    'compose-config': 1,
    'compose-bootstrap': 1,
    'owner-power-loss': 1,
}
NAME = re.compile(r'(?P<kind>[a-z-]+?)-[0-9a-f]{32}')
STAGE_JOBS_KEPT = 2
STAGE_SOURCES_KEPT = 3
RECORDS = ('config', 'logs/shutdown', 'logs/process', 'logs/updates')
PENDING = (Path('logs/updates/pending.json'), Path('config/compose-config.pending.json'),
           Path('config/migration.pending.json'), Path('config/docker-cutover.pending.json'))


def referenced(root):
    """Every backups/<name> that a current record mentions."""
    names = set()
    for folder in RECORDS:
        for path in (Path(root) / folder).glob('*.json'):
            try:
                text = path.read_text(errors='replace')
            except OSError:
                continue
            names |= set(re.findall(r'backups/([a-z-]+-[0-9a-f]{32})', text))
    return names


def newest_first(paths):
    return sorted(paths, key=lambda path: path.stat().st_mtime, reverse=True)


def prune_backups(root):
    root = Path(root)
    if any((root / path).exists() for path in PENDING):
        return []
    keep = referenced(root)
    groups = {}
    for path in (root / 'backups').iterdir():
        match = NAME.fullmatch(path.name)
        if match and path.is_dir() and not path.is_symlink() and match['kind'] in KEEP:
            groups.setdefault(match['kind'], []).append(path)
    removed = []
    for kind, paths in groups.items():
        for path in newest_first(paths)[KEEP[kind]:]:
            if path.name not in keep:
                shutil.rmtree(path)
                removed.append(path.name)
    return removed


def prune_stage(stage, current_job):
    """Old update work folders; the current job (maybe awaiting recovery) stays."""
    stage = Path(stage)
    removed = []
    jobs = [path for path in (stage / 'jobs').glob('*') if re.fullmatch('[0-9a-f]{32}', path.name) and path.is_dir()]
    for path in newest_first(jobs)[STAGE_JOBS_KEPT:]:
        if path.name != current_job:
            shutil.rmtree(path)
            removed.append('jobs/' + path.name)
    sources = [path for path in (stage / 'source').glob('*') if re.fullmatch('[0-9a-f]{64}', path.name) and path.is_dir()]
    for path in newest_first(sources)[STAGE_SOURCES_KEPT:]:
        shutil.rmtree(path)
        removed.append('source/' + path.name)
    return removed


def prune(root, stage, current):
    """Only between updates: a job that is not finished may still need its files."""
    from .compose_update import TERMINAL
    if current is not None and current.get('phase') not in TERMINAL:
        return {'skipped': 'update_in_progress'}
    removed = prune_backups(root)
    removed += prune_stage(stage, current.get('job') if current else None)
    if removed:
        n.save(Path(root) / 'logs/updates/retention.json', {'schema': 1, 'removed': removed})
    return {'removed': removed}
