import importlib.util
import json
from pathlib import Path

import pytest

spec=importlib.util.spec_from_file_location('cleanup',Path(__file__).parents[1]/'scripts/cleanup-river-output.py')
c=importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


def build(tmp_path, entries=None):
    (tmp_path/'rivers/Q1').mkdir(parents=True)
    (tmp_path/'rivers/R2').mkdir()
    (tmp_path/'rivers/W3').mkdir()
    for name in ['Q1','R2','W3']:
        (tmp_path/'rivers'/name/'river.json').write_bytes(b'12345')
    (tmp_path/'manifest.json').write_text(json.dumps({'schema_version':1,'rivers':entries if entries is not None else [{'wikidata_id':'Q1'},{'river_id':'R2','wikidata_id':None}]}))
    (tmp_path/'index.html').write_text('website')
    return tmp_path


def test_preview_lists_only_obsolete_and_changes_nothing(tmp_path,capsys):
    root=build(tmp_path)
    before={str(p):p.read_bytes() for p in root.rglob('*') if p.is_file()}
    c.cleanup(root)
    text=capsys.readouterr().out
    assert 'W3:' in text and 'Q1:' not in text and 'R2:' not in text
    assert '1 überzählige' in text and 'Nur Vorschau' in text
    assert before=={str(p):p.read_bytes() for p in root.rglob('*') if p.is_file()}


def test_explicit_delete_preserves_active_and_unrelated_files(tmp_path):
    root=build(tmp_path)
    (root/'rivers/notes').mkdir()
    c.cleanup(root,delete=True)
    assert not (root/'rivers/W3').exists()
    assert (root/'rivers/Q1/river.json').is_file()
    assert (root/'rivers/R2/river.json').is_file()
    assert (root/'rivers/notes').is_dir()
    assert (root/'index.html').read_text()=='website'


@pytest.mark.parametrize('data',[{}, {'schema_version':1,'rivers':[{'river_id':'../Q1'}]}, {'schema_version':1,'rivers':[{'wikidata_id':'Q1'},{'wikidata_id':'Q1'}]}])
def test_invalid_manifest_never_deletes(tmp_path,data):
    root=build(tmp_path)
    (root/'manifest.json').write_text(json.dumps(data))
    with pytest.raises(ValueError):c.cleanup(root,delete=True)
    assert (root/'rivers/W3/river.json').is_file()


def test_empty_manifest_cannot_delete_everything(tmp_path):
    root=build(tmp_path,[])
    c.cleanup(root)
    with pytest.raises(ValueError,match='Leeres Manifest'):c.cleanup(root,delete=True)
    assert (root/'rivers/Q1').is_dir()


def test_symlink_directories_and_nested_links_are_skipped(tmp_path):
    root=build(tmp_path)
    outside=tmp_path/'outside'
    outside.mkdir();(outside/'important').write_text('keep')
    (root/'rivers/Q9').symlink_to(outside,target_is_directory=True)
    (root/'rivers/W3/link').symlink_to(outside,target_is_directory=True)
    c.cleanup(root,delete=True)
    assert (outside/'important').read_text()=='keep'
    assert (root/'rivers/Q9').is_symlink()
    assert (root/'rivers/W3').is_dir()


def test_manifest_change_after_preview_blocks_delete(tmp_path,monkeypatch):
    root=build(tmp_path)
    original=c.directory_size
    def changed(path):
        size=original(path)
        (root/'manifest.json').write_text('{}')
        return size
    monkeypatch.setattr(c,'directory_size',changed)
    with pytest.raises(ValueError,match='verändert'):c.cleanup(root,delete=True)
    assert (root/'rivers/W3').is_dir()
