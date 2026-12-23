"""Archive aggregate metrics only. Verify ancestry and automatic-retrieval parity."""

from pathlib import Path
import json
import hashlib
import sys


def collect(base, old, new):
    def parse(name):
        result = {}
        for row in (base / (name + ".log")).read_text().splitlines():
            k, _, v = row.partition(" ")
            if not k.startswith("(node:") and v.startswith(("[", "{")):
                result[k] = json.loads(v)
        return result

    ev = parse("eval")
    assert ev["hashes"] == [
        hashlib.sha256(x.read_bytes()).hexdigest() for x in (old, new)
    ]
    ev["fs24"] = ev.pop("fs21")
    ev["fs25"] = ev.pop("fs22")
    pools = parse("pools")
    assert len(pools) == 9
    for p in pools.values():
        p["R24"] = p.pop("r18")
        p["R25"] = p.pop("r19")
        assert p["R25"]["gains"] == p["R25"]["losses"] == 0
        assert all(p["R25"][k] == v for k, v in p["R24"].items())
    raw = json.loads(new.read_text())
    cfg = raw["library"]["harmonic"]["melody"]["preserve"]["joint"].pop("intent")
    assert raw == json.loads(old.read_text())
    personal = [
        json.loads(r)
        for r in (base / "personal-final.log").read_text().splitlines()
        if r.startswith("{")
    ]
    assert len(personal) == 12
    schema = dict(
        order="R24 then R25. For waveform 4/5/6 only, two further rows are Timing only in the same order.",
        waveform="Counts per model: pitch hit, time hit, joint hit, untouched time, moved but missed, explicit refusal of timing. The last is a subset of untouched time. For unrelated tracks only actions have meaning. MAE and gain in ms, positive gain favors R25. Transitions are gained/lost hits.",
        natural="Unmodified occurrence followed by controlled offset. Counts: time and full preservation, time hit after offset, moved but missed.",
        third="Rows are models, then native, offset, joint. Each has pitch, time and joint hits.",
        preserve="Native pitch, timing and both kept. Delayed and transposed: pitch, timing and joint restored, pitch unchanged, wrong pitch change. fixed21/fixed22 condition on R24/R25 selected candidate respectively.",
        isolated="Pitch restored, wrong pitch edit, unchanged pitch on 11 rotations. Last count is timing recovered on separate padded delays.",
        shared="Native pitch, timing and both kept. Delayed and transposed: pitch, timing and joint restored.",
        fs="All-pair counts: near before and after edit, lost, gained, no pitch change.",
        keys="R24 relative scale, chroma-only relative and full, with bass relative and full, conditional on predicted scale offered and exact, oracle scale offered and exact, always-major on predicted scale, R25 learned prior relative and full, R25 functional posterior relative and full.",
        taste="Simulated only. k=24,25,28,27 measure pitch size, absolute entry shift, local variation and harmonic support. Direction +1 favors larger pitch changes on guitar and smaller on piano.",
        scales="Simulated limits. Total and correct count grid decisions. absoluteError sums estimated threshold error over 40 instrument profiles. conflictHints counts hints after equal opposing choices.",
        intervals="Descriptive paired bootstrap, 5000 draws at song level. Windows from the same song are dependent.",
    )
    return dict(
        schema=schema,
        parameters={k: v for k, v in cfg.items() if k not in ("key", "time")},
        waveform6=parse("six")["phrase"],
        waveform4=parse("four")["phrase"],
        waveform5=parse("five")["phrase"],
        natural=parse("natural")["natural"],
        third=parse("audio")["unpad"],
        preserve=ev,
        isolated=parse("isolated"),
        shared=parse("shared")["shared"],
        transfer=parse("transfer"),
        chords=parse("chords")["chords"],
        keys=parse("keys")["keys"],
        taste=personal,
        scales=parse("scales-final"),
        auto=pools,
    )


if __name__ == "__main__":
    print(json.dumps(collect(*map(Path, sys.argv[1:])), indent=2, allow_nan=False))
