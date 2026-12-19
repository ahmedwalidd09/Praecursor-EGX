from tools import dev


def test_focused_test_preserves_interpreter_and_never_deselects(monkeypatch):
    monkeypatch.setattr(dev, "find_spec", lambda name: True)
    args = dev.command("test", ["tests/test_automation.py"])
    assert args[:3] == [dev.sys.executable, "-m", "pytest"]
    assert args[-1] == "tests/test_automation.py"
    assert "--testmon" not in args
    assert "--testmon" in dev.command("test", [])


def test_developer_tool_fallbacks(monkeypatch):
    monkeypatch.setattr(dev, "find_spec", lambda name: None)
    monkeypatch.setattr(dev.shutil, "which", lambda name: None)
    assert "--testmon" not in dev.command("test", [])
    assert dev.command("status", []) == ["git", "status", "--short"]
    assert dev.command("usage", []) == ["npx", "ccusage@20.1.3", "codex", "daily"]
    monkeypatch.setattr(dev.shutil, "which", lambda name: name)
    assert dev.command("status", [])[0] == "rtk"
    assert dev.command("usage", []) == ["ccusage", "codex", "daily"]
