from gamegate.config import hash_pin, verify_pin, load_config, set_pin_in_file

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


def test_set_pin_in_file_roundtrips_and_verifies(tmp_path):
    import shutil, pathlib
    src = pathlib.Path(__file__).parents[1] / "config.default.toml"
    dst = tmp_path / "config.toml"
    shutil.copy(src, dst)
    salt, h = set_pin_in_file(str(dst), "4321")
    cfg = load_config(str(dst))
    # New PIN verifies; salt/hash persisted; other config intact.
    assert cfg.pin_salt == salt and cfg.pin_hash == h
    assert verify_pin("4321", cfg.pin_salt, cfg.pin_hash) is True
    assert verify_pin("0000", cfg.pin_salt, cfg.pin_hash) is False
    assert len(cfg.windows) == 2          # window blocks preserved


def test_set_pin_generates_fresh_salt_each_time(tmp_path):
    import shutil, pathlib
    src = pathlib.Path(__file__).parents[1] / "config.default.toml"
    dst = tmp_path / "config.toml"
    shutil.copy(src, dst)
    salt1, _ = set_pin_in_file(str(dst), "1111")
    salt2, _ = set_pin_in_file(str(dst), "1111")
    assert salt1 != salt2                 # random salt, not reused
