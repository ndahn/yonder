import crossfiledialog
import pytest

from yonder.gui.dialogs import file_dialog


DIALOGS = [
    ("open_file", file_dialog.open_file_dialog, {}),
    ("open_multiple", file_dialog.open_multiple_dialog, {}),
    ("save_file", file_dialog.save_file_dialog, {}),
    ("choose_folder", file_dialog.choose_folder, {}),
]


@pytest.mark.parametrize("native,func,kwargs", DIALOGS, ids=[d[0] for d in DIALOGS])
def test_dialog_returns_native_result(monkeypatch, native, func, kwargs):
    monkeypatch.setattr(crossfiledialog, native, lambda *a, **kw: "/some/path")
    assert func(**kwargs) == "/some/path"


@pytest.mark.xfail(
    strict=True,
    reason="BUG: a failing native dialog keeps all later file dialogs blocked",
)
@pytest.mark.parametrize("native,func,kwargs", DIALOGS, ids=[d[0] for d in DIALOGS])
def test_dialog_recovers_from_errors(monkeypatch, native, func, kwargs):
    def fail(*args, **kwargs):
        raise RuntimeError("no native dialog available")

    # Restores the module state even if the test fails
    monkeypatch.setattr(file_dialog, "_dialog_open", False)
    monkeypatch.setattr(crossfiledialog, native, fail)
    with pytest.raises(RuntimeError):
        func(**kwargs)

    monkeypatch.setattr(crossfiledialog, native, lambda *a, **kw: "/some/path")
    assert func(**kwargs) == "/some/path"
