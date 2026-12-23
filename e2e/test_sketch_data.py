from sketch_data import partition, pair_label, tonal_key


def test_grouped_and_quarantined():
    docs = [dict(user=str(i), pack=str(i), digest=str(i)) for i in range(30)]
    docs += [
        dict(user="7", pack="old", digest="d"),
        dict(user="5", pack="5", digest="d"),
    ]
    partition(docs, {"old"})
    assert {d["split"] for d in docs if d["user"] in ("7", "5")} == {"test"}
    assert {d["split"] for d in docs} == {"train", "dev", "test"}


def test_drum_pairs_ignore_key_but_ambiguous_tempo_abstains():
    def row(bpm, key, kind):
        return dict(tempo=bpm, key=key, kind=kind)

    x = row(80, 0, "vocal")
    assert pair_label(x, row(160, None, "drums")) == 1
    assert pair_label(x, row(85, None, "drums")) is None
    assert pair_label(x, row(96, None, "drums")) == 0
    assert pair_label(x, row(80, 3, "piano")) == 0
    assert pair_label(x, row(80, None, "piano")) is None
    assert pair_label(x, row(80, 7, "guitar")) == 1
    assert tonal_key("a", "min") == tonal_key("c", "maj") == 0
    assert tonal_key("a", "unknown") is None
