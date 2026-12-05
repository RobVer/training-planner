

def test_extension_settings_come_from_the_environment(tmp_path, monkeypatch):
    """The Claude Desktop extension passes its settings as environment variables; an empty one arrives unfilled."""
    from garmin_planner.config import load_settings

    monkeypatch.setenv("GARMIN_PLANNER_HOME", str(tmp_path))
    monkeypatch.setenv("GARMIN_PLANNER_PLANS_DIR", str(tmp_path / "Training plans"))
    monkeypatch.setenv("GARMIN_PLANNER_HORIZON_DAYS", "10")
    s = load_settings()
    assert s.plans_dir == tmp_path / "Training plans" and s.horizon_days == 10
    monkeypatch.setenv("GARMIN_PLANNER_PLANS_DIR", "${user_config.plans_dir}")
    monkeypatch.setenv("GARMIN_PLANNER_HORIZON_DAYS", "")
    s = load_settings()
    assert s.plans_dir == tmp_path / "plans" and s.horizon_days == 7


def test_every_module_imports():
    """A syntax error in a module no test touches (cli.py once) still fails the suite."""
    import importlib
    import pkgutil

    import garmin_planner

    for m in pkgutil.walk_packages(garmin_planner.__path__, "garmin_planner."):
        if not m.name.endswith("__main__"):  # those run the program
            importlib.import_module(m.name)
