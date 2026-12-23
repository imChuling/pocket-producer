from part_data import partition, artist


def test_no_shared_artist_or_song():
    names = [f"train/A{i} - tune/vocals.wav" for i in range(30)]
    names += ["train/A3 - second/vocals.wav", "test/a3 - different/vocals.wav"]
    parts = partition(names)
    assert parts == partition(list(reversed(names)))
    assert sum(map(len, parts.values())) == 30
    labels = [set(map(artist, p)) for p in parts.values()]
    assert all(labels) and sum(map(len, labels)) == len(set.union(*labels))
