# FSLD data directory

This directory holds the local copy of the Freesound Loop Dataset (FSL10K,
called FSLD in file names) and the files the research scripts derive from
it. Only `role_prompts.json` is tracked; everything else is git-ignored,
and nothing derived from the FSLD audio is distributed with this repository.

## Source

Freesound Loop Dataset (FSL10K), Zenodo record
[3967852](https://zenodo.org/records/3967852). Per-item licenses are
recorded in `manifest.jsonl` (`license_class`: cc-by 4,827 / cc0 3,230 /
cc-by-nc 1,215 / sampling-plus 221).

## Regenerating the ignored files

[`research/README.md`](../../README.md), "Regenerating the embeddings from
FSL10K", gives the full chain: manifest, both embeddings, chroma, pack-only
files and the train side of the split. It also explains why regenerated
vectors will not be bit-identical to the paper's. The MERT file
(`items_mert_packonly.jsonl`) is built from Freesound preview MP3s with
`research/download_all_previews.py` and then
`research/embed_mert_from_previews.py`.

## Content hashes of the files behind the paper (sha256)

The committed artifacts were computed from exactly these files, so anyone
who receives the originals from the author can verify them.

| File | sha256 |
|---|---|
| `chroma.jsonl` | `4aaa1bba5bc138523f9aeb248d3286417ee47c1c949c2ecd3bfd4bd0960acd7f` |
| `items_laion-clap-music.jsonl` (2,558 items, 512-d) | `8e8db7335cd053f94752075f5f60d13d1158430cee193ff9314410533181ce3e` |
| `items_laion-clap-music_packonly.jsonl` (1,797 items) | `7995f56371bfda703d9c4045bb52834cb1880a70c19de850e3c3a7e21c0d6b1e` |
| `items_laion-clap-music_packonly_train.jsonl` | `caf253d3a0030cfdc15c990619df1e16233af208670687004530ccd36633cffe` |
| `items_mert_packonly.jsonl` (768-d) | `7f113ef15f2e43739f6c0b31b3efeb62f70ca58f5a288924acf06e136cea9355` |
| `items_msclap_packonly.jsonl` (1024-d) | `5574f40ed5645c45366068bc5a0aedf54bdafb9a0fb8692656d7b3304a201ba3` |
| `items_msclap_packonly_train.jsonl` | `3a78de4f58a01e38f0310013a115d1136ffa1ec25b61eee873f572b9787be6e0` |
| `manifest.jsonl` | `27576a06f8ac8eba3f633e5273f4acb0a0b809a0f51ba11dd8385cf3f9a63818` |
