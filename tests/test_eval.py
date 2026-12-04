from clearance.evals import run_e1


def test_e1_runs_on_the_sample():
    out = run_e1(None, max_pairs=50)
    names = [d["name"] for d in out["detectors"]]
    assert names[0] == "File lock (same path)"
    file_lock = out["detectors"][0]
    assert file_lock["recall"] == 0  # a file lock cannot see two different files, by construction
    assert out["positives"] > 0
