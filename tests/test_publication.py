"""Release boundaries: local state, portable archive names and reproducibility."""
import importlib.util
import os
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('release_tool', ROOT / 'tools/build_release.py')
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


@pytest.mark.parametrize('name', ['.', '../x', '/x', 'src/a\\b', 'src/CON.txt',
                                  'src/com¹.txt', 'src/a.', 'src/a ', 'src/a:b'])
def test_nonportable_names(name):
    with pytest.raises(ValueError):
        release.validate_names([name])


@pytest.mark.parametrize('names', [['src/X/a.py', 'src/x/b.py'], ['src/a', 'src/a/b'],
                                  ['src/a/b', 'src/A'], ['src/a', 'src/a'],
                                  ['src/café.py', 'src/cafe\u0301.py']])
def test_collisions(names):
    with pytest.raises(ValueError):
        release.validate_names(names)


def test_local_state_excluded(tmp_path):
    for name in ('README.md', 'examples/pipelines/test.json', 'src/module.py',
                 'src/.cache/private.json', 'src/.local/private.txt', 'src/venv/file.py',
                 'output/secret.json', '.pipeline/private.json', 'RELEASE-MANIFEST.json'):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('synthetic')
    assert {rel.as_posix() for rel, _ in release.source_files(tmp_path)} == {
        'README.md', 'examples/pipelines/test.json', 'src/module.py'}


@pytest.mark.parametrize('name', ['TOKEN.JSON', '.env.local', 'service_account.json', '.npmrc'])
def test_nested_private_configuration_rejected(tmp_path, name):
    (tmp_path / 'docs').mkdir()
    (tmp_path / 'docs' / name).write_text('synthetic')
    with pytest.raises(ValueError, match='Private configuration'):
        list(release.source_files(tmp_path))


def test_linked_source_rejected(tmp_path):
    (tmp_path / 'src').mkdir()
    original = tmp_path / 'local.txt'
    original.write_text('synthetic')
    try:
        os.link(original, tmp_path / 'src' / 'linked.txt')
    except OSError:
        pytest.skip('Hardlinks unavailable')
    with pytest.raises(ValueError, match='multiply linked'):
        list(release.source_files(tmp_path))
