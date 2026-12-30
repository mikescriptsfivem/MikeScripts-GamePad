"""Open the real app window with the simulated stick and walk through it."""

import time

import pytest

tk = pytest.importorskip("tkinter")
pytest.importorskip("pygame")


def test_app_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import gui
    from bridge.input import DemoBackend
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    errors = []
    root.report_callback_exception = lambda *exc: errors.append(exc)
    app = gui.App(root, DemoBackend(), demo=True)

    def run(seconds):
        end = time.time() + seconds
        while time.time() < end:
            root.update()
            time.sleep(0.005)

    run(0.5)
    assert "Hotas One (aircraft)" in app.profile.name      # picked by device
    for page in ("Map", "Tune", "Setup"):
        app.show(page)
        run(0.3)
    assert app.snap["hz"] > 50
    app.dirty = False
    app.close()
    assert not errors
