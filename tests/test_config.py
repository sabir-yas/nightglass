import pytest
import yaml

from nightglass.config import CONFIG_DIR, load_site


@pytest.mark.parametrize("site_id,rr_delta", [("site_a", 4.0), ("site_b", 3.0)])
def test_site_loads(site_id, rr_delta):
    assert load_site(site_id).thresholds.rr_delta == rr_delta


@pytest.mark.parametrize(
    "change,message",
    [
        (lambda d: d.update(extra=1), "Extra inputs"),
        (lambda d: d["thresholds"].update(rr_detla=4.0), "Extra inputs"),
        (lambda d: d["routing"]["watch"].update(color="red"), "Extra inputs"),
        (lambda d: d["thresholds"].pop("rr_delta"), "Field required"),
        (lambda d: d["thresholds"].update(watch_at=4), "watch_at must be below"),
        (lambda d: d["thresholds"].update(rr_delta=float("nan")), "finite number"),
        (lambda d: d["routing"]["watch"].update(priority="high"), "routine"),
        (lambda d: d.update(timezone="America/Nowhere"), "unknown timezone"),
        (lambda d: d.update(site_id="site_b"), "declares site_id"),
    ],
    ids=[
        "unknown-top-key",
        "unknown-threshold",
        "unknown-route-key",
        "missing-key",
        "bands-unordered",
        "nan",
        "bad-priority",
        "bad-timezone",
        "site-id-mismatch",
    ],
)
def test_bad_config_rejected(tmp_path, change, message):
    data = yaml.safe_load((CONFIG_DIR / "site_a.yaml").read_text(encoding="utf-8"))
    change(data)
    (tmp_path / "site_a.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    # pydantic's ValidationError subclasses ValueError.
    with pytest.raises(ValueError, match=message):
        load_site("site_a", tmp_path)
