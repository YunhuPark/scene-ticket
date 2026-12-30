"""An assembly failure must not leave the heavy worker's private raw upload."""
from pathlib import Path
from unittest.mock import Mock

import pytest

from app import config, main, media, store


@pytest.fixture
def upload(tmp_path, monkeypatch):
    data, scratch = tmp_path / 'data', tmp_path / 'scratch'
    data.mkdir()
    scratch.mkdir()
    monkeypatch.setattr(config, 'DATA', data)
    monkeypatch.setattr(config, 'MEDIA', data / 'media')
    monkeypatch.setattr(config, 'DB', data / 'app.db')
    monkeypatch.setattr(config, 'DOCS', '')
    monkeypatch.setattr(main.tempfile, 'mkdtemp', lambda **kwargs: str(scratch))
    video = {'id': 'abc01234', 'owner': '', 'created': 1, 'file': 'o.mp4',
             'status': 'working', 'info': None, 'scenes': [], 'now': []}
    directory = main.folder(video['id'])
    directory.mkdir(parents=True)
    (directory / 'u000000000000.part').write_bytes(b'synthetic part A')
    (directory / 'u000000000016.part').write_bytes(b'synthetic part B')
    store.put('video', video['id'], video)
    analyze = Mock()
    monkeypatch.setattr(main, '_analyze', analyze)
    yield video, directory, scratch, analyze
    main.originals.pop(video['id'], None)


@pytest.mark.parametrize('message', [media.UNREADABLE, 'Synthetic duration error', 'Synthetic size error'])
def test_rejected_original_is_removed_and_video_records_failure(upload, monkeypatch, message):
    video, directory, scratch, analyze = upload
    monkeypatch.setattr(main, 'check', Mock(side_effect=media.MediaError(message)))
    main.look(video)
    assert not scratch.exists()
    assert not directory.exists()
    assert video['id'] not in main.originals
    row = store.get('video', video['id'])
    assert row['status'] == 'failed' and row['error'] == message
    analyze.assert_not_called()


@pytest.mark.parametrize('stage', ['enumerate', 'copy', 'check', 'store'])
def test_unexpected_assembly_errors_remove_temporary_original(upload, monkeypatch, stage):
    video, directory, scratch, analyze = upload
    check = Mock(return_value={'duration': 10, 'short_side': 100, 'audio': False})
    monkeypatch.setattr(main, 'check', check)
    if stage == 'enumerate':
        monkeypatch.setattr(Path, 'glob', Mock(side_effect=OSError('synthetic directory failure')))
    elif stage == 'copy':
        def fail_copy(source, destination, *args):
            destination.write(b'partial synthetic data')
            raise OSError('synthetic copy failure')
        monkeypatch.setattr(main.shutil, 'copyfileobj', fail_copy)
    elif stage == 'check':
        check.side_effect = OSError('synthetic probe failure')
    else:
        monkeypatch.setattr(store, 'put', Mock(side_effect=OSError('synthetic store failure')))
    with pytest.raises(OSError):
        main.look(video)
    assert not scratch.exists()
    assert directory.exists()  # retry data is kept for the existing retry policy
    assert video['id'] not in main.originals
    analyze.assert_not_called()


def test_success_hands_original_to_worker_without_deleting_it_early(upload, monkeypatch):
    video, directory, scratch, analyze = upload
    info = {'duration': 10, 'short_side': 100, 'audio': False}
    monkeypatch.setattr(main, 'check', Mock(return_value=info))
    def finish(id_, saved):
        assert main.originals[id_].read_bytes() == b'synthetic part Asynthetic part B'
        saved()
        store.update('video', id_, status='ready', scenes=[], now=[])
    analyze.side_effect = finish
    main.look(video)
    assert scratch.exists()
    assert main.originals[video['id']].read_bytes() == b'synthetic part Asynthetic part B'
    assert (directory / video['file']).read_bytes() == b'synthetic part Asynthetic part B'
    assert not list(directory.glob('u*.part'))
    assert store.get('video', video['id'])['status'] == 'ready'
    analyze.assert_called_once()
