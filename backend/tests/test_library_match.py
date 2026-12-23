import numpy as np
import pytest

from ranking import library_match as lib
from ranking.beat_sync import Frames
from ranking.sketch_match import compare, extract


def clip(p=22):
    i = np.arange(431)
    x = (i % p == 0).astype(float)
    chroma = np.eye(12)[(i // 22) % 12].T
    return Frames(chroma, x, (0.02 + x) * (i % 115 < 92), i * 512 / 22050, 10)


def test_batch_matches_scalar_evidence():
    xs = [extract(clip(p)) for p in (20, 22, 24)]
    np.testing.assert_allclose(lib.batch(xs[0], xs), [compare(xs[0], y) for y in xs], atol=1e-7)


def test_motion_symmetric_and_sensitive_to_order():
    a, b = clip(), clip(28)
    x = lib.motion(a, b)
    assert np.isfinite(x).all()
    np.testing.assert_allclose(x, lib.motion(b, a), atol=1e-6)
    assert lib.motion(a, a)[0] > x[0]
    assert lib.motion(a, a)[1] > x[1]
    assert lib.motion(a, a)[2] > x[2]
    assert lib.motion(a, a)[3] > x[3]


def test_reject_bad_library_head():
    with pytest.raises(ValueError):
        lib.Library(dict(gate=[0] * 12, sequence=[0] * 7, cuts=[3, 2, 1, 0]))


def test_index_skips_warm_payloads_but_rechecks_owner_and_lineage():
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from api.pipeline.library_index import LibraryIndex
    from ranking.beat_sync import encode_frames

    clock = MagicMock()
    clock.predict.return_value = np.ones(96) / 96
    model = SimpleNamespace(clock=clock, route=lambda d: d)
    db = MagicMock()
    doc = dict(
        _id=11,
        role_hint="vocal",
        representations={
            "audio_semantic": {"input_sha256": "a" * 64, "revision": "a", "vector": [1, 0]},
            "beat_frames": encode_frames(clip()),
        },
    )
    db.find.return_value = [doc]

    def index(owner):
        return LibraryIndex(db, {"user_id": owner}, model, {}, lambda d: d)

    a = index("one")
    rows = list(a.scan([doc]))
    assert "representations" not in rows[0]
    assert db.find.call_count == 1
    list(index("one").scan([doc]))
    assert db.find.call_count == 1
    list(index("two").scan([doc]))
    assert db.find.call_count == 2
    doc["representations"]["audio_semantic"]["input_sha256"] = "b" * 64
    assert not list(a.refresh(rows))
    assert db.find.call_args.args[0]["user_id"] == "one"
    list(a.scan([doc]))
    assert db.find.call_count == 4


def test_full_scan_stable_order_and_audition_does_not_relax_suggestions():
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from ranking.beat_sync import encode_frames
    from ranking.cross_role import find_fits

    clock = MagicMock()
    clock.predict.return_value = np.ones(96) / 96
    model = SimpleNamespace(clock=clock, route=lambda d: d)
    model.prior = SimpleNamespace(pulse=np.zeros(13), strength=lambda a, b, c: a)
    model.tonal = np.zeros(11)
    model.library = lib.Library(dict(gate=[0] * 12, sequence=[0] * 7, cuts=[1] * 5))

    def doc(idx, tag):
        return dict(
            _id=str(idx),
            type="audio",
            tags=[tag],
            user_edited_fields=["tags"],
            representations=dict(
                beat_frames=encode_frames(clip()), audio_semantic=dict(vector=[1.0, 0.0])
            ),
        )

    source = doc("q", "vocal")
    peers = [doc(i, "piano") for i in range(155, 0, -1)]
    weights = [1, 1, 0, 0, 0]
    assert not find_fits(source, peers, weights, sketch=model)
    more = find_fits(source, peers, weights, sketch=model, compare_only=True, personal=True)
    assert len(more) == 12 and all(not r["can_pair"] for r in more)
    assert more[0]["id"] == "1" and len(more[0]["taste"]) == 20
    assert more == find_fits(
        source, reversed(peers), weights, sketch=model, compare_only=True, personal=True
    )
    assert not find_fits(source, peers, weights, sketch=model)


def test_part_match_scores_remain_independent_of_library_head():
    from types import SimpleNamespace

    from ranking.beat_sync import encode_frames
    from ranking.cross_role import find_fits

    def doc(idx, tag):
        return dict(
            _id=idx,
            type="audio",
            tags=[tag],
            representations=dict(
                beat_frames=encode_frames(clip()), audio_semantic=dict(vector=[1.0, 0.0])
            ),
        )

    network = SimpleNamespace(score=lambda x: np.array([[0.45]]), blend=0.5)
    rows = find_fits(doc("q", "vocal"), [doc("p", "piano")], [1, 1, 0, 0, 0], network=network)
    assert rows[0]["part_match"] == 0.45 and "sketch_basis" not in rows[0]
