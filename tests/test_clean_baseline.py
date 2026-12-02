"""The current development baseline has one Studio and one workflow contract."""
import importlib.util
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
import pytest
from agentic_pipeline import Pipeline, PipelineError
from agentic_pipeline.storage import Store
from agentic_pipeline.retrieval import decode_vector, encode_vector
from agentic_pipeline.contracts import load_definition

ROOT = Path(__file__).resolve().parents[1]


def test_supported_cli_and_removed_interfaces():
    help_text = subprocess.check_output([sys.executable, str(ROOT/'agentic.py'), '--help'], text=True)
    for command in ('gui', 'builder', 'run', 'setup', 'managed-ai', 'automations'):
        assert command in help_text
    for command in ('legacy-gui', 'tui', 'migrate'):
        assert command not in help_text
    for module in ('gui', 'tui'):
        assert importlib.util.find_spec('agentic_pipeline.'+module) is None
    # Studio is now an internal package, not the retired standalone interface.
    spec = importlib.util.find_spec('agentic_pipeline.studio')
    assert spec is not None and spec.submodule_search_locations is not None
    from agentic_pipeline.studio.service import StudioService
    from agentic_pipeline.web_api import StudioService as PublicStudioService
    assert PublicStudioService is StudioService
    assert importlib.util.find_spec('agentic_pipeline.studio.__main__') is None


def test_current_workflow_schema_and_examples():
    definition = {'id':'sample', 'nodes':[{'id':'input','kind':'input','config':{'format':'inline','records':[]}}]}
    assert Pipeline.parse(definition).version == 2
    with pytest.raises(PipelineError, match='schema version'):
        Pipeline.parse({**definition, 'version':1})
    for path in (ROOT/'examples/pipelines').iterdir():
        assert load_definition(path).version == 2


def test_incompatible_journal_not_modified(tmp_path):
    home = tmp_path/'.pipeline'; home.mkdir()
    with sqlite3.connect(home/'runs.sqlite') as db:
        db.execute('CREATE TABLE previous(value TEXT)')
        db.execute("INSERT INTO previous VALUES('retain')")
        db.execute('PRAGMA user_version=1')
    with pytest.raises(PipelineError, match='fresh workspace'):
        Store(tmp_path)
    with sqlite3.connect(home/'runs.sqlite') as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == 1
        assert db.execute('SELECT value FROM previous').fetchone()[0] == 'retain'


def test_cache_only_accepts_current_blob_encodings(tmp_path):
    with pytest.raises(PipelineError):
        decode_vector('[0.1,0.2]')
    for raw in (b'APJ\x01[0.1,0.2]', b'APJ\x01[1,', b'APJ\x01\xff'):
        with pytest.raises(PipelineError):
            decode_vector(raw)
    s = Store(tmp_path)
    try:
        with pytest.raises(sqlite3.IntegrityError), s.db:
            s.db.execute('INSERT INTO embedding_cache VALUES(?,?,?,?)', ('k','[1,2]',5,0))
        values = [2**60+1, 0.125]
        raw = encode_vector(values)
        assert isinstance(raw, bytes) and decode_vector(raw) == values
    finally:
        s.close()
