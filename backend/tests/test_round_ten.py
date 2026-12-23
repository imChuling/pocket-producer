from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest


def test_only_baked_graph_is_staged_and_removed_even_on_failure(tmp_path, monkeypatch):
    from ranking.adapters.graph_io import load_graph

    graph = tmp_path / "graph"
    graph.write_bytes(b"model")
    seen = []

    def read(path, **kwargs):
        seen.append(Path(path))
        assert seen[-1].read_bytes() == b"model"
        assert kwargs["map_location"] == "cpu"
        raise ValueError("bad graph")

    monkeypatch.setenv("POCKET_STAGE_GRAPHS", "1")
    with pytest.raises(ValueError):
        load_graph(read, graph, {})
    assert seen[0] != graph and not seen[0].exists()
    monkeypatch.delenv("POCKET_STAGE_GRAPHS")
    loader = Mock()
    load_graph(loader, graph, {})
    loader.assert_called_once_with(str(graph), map_location="cpu", _extra_files={})


def test_staging_failure_can_still_load_original(tmp_path, monkeypatch):
    from ranking.adapters import graph_io

    graph = tmp_path / "graph"
    graph.write_bytes(b"model")
    monkeypatch.setenv("POCKET_STAGE_GRAPHS", "1")
    monkeypatch.setattr(graph_io.tempfile, "NamedTemporaryFile", Mock(side_effect=OSError))
    loader = Mock()
    graph_io.load_graph(loader, graph, {})
    loader.assert_called_once_with(str(graph), map_location="cpu", _extra_files={})


def test_dense_attacks_without_periodic_accents_do_not_establish_a_beat():
    from tools.audio_features import rhythm_evidence

    onsets = np.arange(0, 10, .1)
    energy = np.random.default_rng(19).uniform(0, 1, size=430)
    beats = np.arange(.5, 10, .5)
    assert rhythm_evidence(120, onsets, beats, energy, 43)["confidence"] == "low"
    energy[::22] += 4
    assert rhythm_evidence(120, onsets, beats, energy, 43)["confidence"] == "medium"


def test_short_irregular_clip_lacks_enough_cycles():
    from tools.audio_features import rhythm_evidence

    result = rhythm_evidence(90, [.1, .66, 1, 1.32, 2, 2.7], [.66, 1.33, 2, 2.66])
    assert result["confidence"] == "low"
