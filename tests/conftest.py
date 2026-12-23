"""Shared test setup."""
import gc

import pytest


@pytest.fixture(autouse=True)
def _destroy_windows_after_each_test():
    """Destroy the windows a test created, so hundreds do not pile up over a run.

    Every application-wide restyle walks all live widgets; with that many leftovers the process crashed now and then.
    """
    try:
        from PySide6.QtCore import QCoreApplication, QEvent
        from PySide6.QtWidgets import QApplication
    except ImportError:
        yield
        return
    app = QApplication.instance()
    before = set(app.topLevelWidgets()) if app else set()
    yield
    app = QApplication.instance()
    if app is None:
        return
    new = [w for w in app.topLevelWidgets() if w not in before and w.parentWidget() is None]
    for w in new:
        pool = getattr(w, "_pool", None)
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)     # no probe may report into a window that is going away
        w.close()
        w.deleteLater()
    if new:
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        gc.collect()


class NoContainer:
    """Starts helpers with the ordinary limits. Tests run from source, where the product refuses to go on without asking."""

    @staticmethod
    def start(cmd, env, memory):
        from shiva import sandbox
        return sandbox.start(cmd, env, memory)


@pytest.fixture(autouse=True)
def _helpers_without_a_container(monkeypatch, request):
    from shiva import container
    if request.module.__name__ != "test_container":
        monkeypatch.setattr(container, "current", lambda: NoContainer)


@pytest.fixture(scope="session", autouse=True)
def _release_qt_objects_before_exit():
    """Free every window while the application still exists.

    Windows left in reference cycles would otherwise be collected while Python shuts down, after Qt has
    already torn the application down, and the process aborts at exit although every test passed.
    """
    yield
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        return
    app = QApplication.instance()
    if app is None:
        return
    for w in app.topLevelWidgets():
        w.close()
        w.deleteLater()
    app.processEvents()
    gc.collect()
    app.processEvents()
    gc.collect()
