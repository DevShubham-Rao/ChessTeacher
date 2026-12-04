"""Crash fix: Python GC must only run on the GUI thread; Qt widgets stay Qt-owned."""
import gc
import threading

import chess

from conftest import wait_until


def test_guard_disables_automatic_gc_and_collects_on_timer(qapp):
    from ui.gc_guard import MainThreadGC

    guard = MainThreadGC()
    guard.INTERVAL_MS = 20
    guard._timer.setInterval(20)
    was_enabled = gc.isenabled()
    guard.start()
    try:
        assert not gc.isenabled()
        collected_on = []

        class Cycle:
            def __del__(self):
                collected_on.append(threading.current_thread() is threading.main_thread())

        a, b = Cycle(), Cycle()
        a.other, b.other = b, a                      # only the cyclic GC can free these
        del a, b

        def churn():                                 # a worker allocating lots of objects
            for _ in range(200_000):
                [object()]
        t = threading.Thread(target=churn)
        t.start()
        t.join()
        assert wait_until(lambda: len(collected_on) == 2, 5)
        assert all(collected_on)                     # finalised on the GUI thread
    finally:
        guard.stop()
        if not was_enabled:
            gc.disable()


def test_app_installs_guard():
    import main

    src = open(main.__file__, encoding="utf-8").read()
    assert "gc_guard.install(app)" in src and "_enable_crash_log()" in src


def test_coach_rows_are_deleted_by_qt_not_python(qapp):
    from analytics.classify import build_candidates
    from test_classify import make_result
    from ui.coach_panel import CoachPanel

    panel = CoachPanel()
    board = chess.Board()
    result = make_result(board, [("e2e4", 55), ("d2d4", 54), ("b1c3", 51), ("g1h3", 46)])
    panel.set_candidates(build_candidates(board, result, 80), board.turn, 80)
    old = list(panel.rows)
    assert old
    panel.set_candidates(build_candidates(board, result, 80), board.turn, 80)
    for row in old:                                  # still parented until Qt deletes it
        assert row.parent() is not None and not row.isVisible()
