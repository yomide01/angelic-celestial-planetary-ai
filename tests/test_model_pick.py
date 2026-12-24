"""Which model a brain gets when the provider's list can't be read (no internet at the start)."""
import time
import types

from jarvis.model_watch import ModelWatcher


def test_the_settings_win_over_yesterdays_choice():
    w = ModelWatcher.__new__(ModelWatcher)
    w.cache = {"b": {"config": ["nvidia", "old"], "model": "old-pick", "checked_at": time.time()}}
    w.list_models = lambda brain: (_ for _ in ()).throw(OSError("offline"))
    w._apply = lambda brain, entry: setattr(brain, "model", entry["model"])
    brain = types.SimpleNamespace(name="b", provider="nvidia", configured_model="new", model=None, disabled=None)
    assert w.resolve(brain) == "new"
    brain.configured_model = "old"
    w.cache["b"]["checked_at"] = 0
    assert w.resolve(brain) == "old-pick"
