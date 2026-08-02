from gamegate.config import hash_pin, verify_pin, load_config

def test_pin_hash_verifies():
    h = hash_pin("1234", "somesalt")
    assert verify_pin("1234", "somesalt", h) is True
    assert verify_pin("0000", "somesalt", h) is False

def test_load_default_config(tmp_path):
    # copy the shipped default into tmp and load it
    import shutil, pathlib
    src = pathlib.Path(__file__).parents[1] / "config.default.toml"
    dst = tmp_path / "config.toml"
    shutil.copy(src, dst)
    cfg = load_config(str(dst))
    assert cfg.english_region == "UK"
    assert cfg.extend_minutes == 15
    assert len(cfg.windows) == 2
    assert cfg.windows[0].name == "morning"
    assert cfg.windows[0].base_minutes == 60
