import pandas as pd

from ml.data import build_dataset as B
from ml.data import synthetic
from ml.data.sources import load_clinical_seed
from ml.labels import CATEGORIES, UNKNOWN


def _seed_csv(tmp_path):
    rows = []
    for i in range(100):  # the same sentence copied many times, half labelled high, half low (the original bug)
        rows.append(("Patient John Smith, SSN 123-45-6789, phone 555-1234.", "pii", "high" if i % 2 else "low"))
    for n in range(30):
        rows.append((f"All billing follows regulations. Standard protocol {n}.", "fraud", "low"))
    p = tmp_path / "seed.csv"
    pd.DataFrame(rows, columns=["text", "labels", "risk_level"]).to_csv(p, index=False)
    return str(p)


def test_seed_duplicates_collapsed_and_contradictions_dropped(tmp_path):
    df = load_clinical_seed(path=_seed_csv(tmp_path), overrides=str(tmp_path / "none.csv"))
    assert len(df) == 1                       # 30 suffix-variants -> 1; contradictory sentence dropped
    assert df.iloc[0]["fraud"] == 0 and df.iloc[0]["pii"] == UNKNOWN


def test_split_has_no_leakage():
    df = synthetic.generate(variants_per_core=8)
    df, _ = B.merge_duplicates(df)
    tr, va, te = B.group_split(df, seed=1)
    B.assert_no_leakage(tr, va, te)           # raises AssertionError on any overlap
    assert len(tr) and len(va) and len(te)


def test_conflicting_duplicates_removed_across_sources():
    a = pd.DataFrame([{"text": "same sentence here", "source": "a", "group": "a:1", **{c: UNKNOWN for c in CATEGORIES}}])
    b = a.copy(); a["bias"] = 1; b["bias"] = 0; b["source"] = "b"; b["group"] = "b:1"
    merged, info = B.merge_duplicates(pd.concat([a, b]))
    assert len(merged) == 0 and info["conflicts_dropped"] == 1
