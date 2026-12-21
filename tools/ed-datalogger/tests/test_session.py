import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from session import Session


def lines(p):
    return [json.loads(l) for l in Path(p).read_text().splitlines()]


def test_session(tmp_path):
    ed = tmp_path / "ed"; ed.mkdir()
    (ed / "Status.json").write_text('{"Flags":4,"Pips":[4,4,4]}')
    j = ed / "Journal.2026-10-18T021500.01.log"
    j.write_text('{"event":"Old"}\n')
    s = Session(tmp_path / "out", ed, keys=False)
    d = s.start()
    time.sleep(0.2)
    (ed / "Status.json").write_text('{"Flags":16777220,"Pips":[4,4,4]}')
    (ed / "Cargo.json").write_text('{"Count":0}')
    with open(j, "a") as f:
        f.write('{"event":"StartJump"}\n{"event":"FSDJ')   # halbe Zeile
    time.sleep(0.3)
    with open(j, "a") as f:
        f.write('ump"}\n')
    s.log_obs_sync(12.5, s.clock.now(), s.clock.now())
    time.sleep(0.3)
    s.stop(video_path="x.mkv")
    st = lines(d / "status.jsonl")
    assert st[0]["initial"] and st[-1]["data"]["Flags"] == 16777220
    ev = [r["data"]["event"] for r in lines(d / "journal.jsonl")]
    assert ev == ["StartJump", "FSDJump"], ev
    assert any(r["name"] == "Cargo.json" for r in lines(d / "files.jsonl"))
    assert any(r["type"] == "obs_sync" for r in lines(d / "events.jsonl"))
    meta = json.loads((d / "meta.json").read_text())
    assert meta["video_path"] == "x.mkv" and meta["counts"]["journal"] == 2
