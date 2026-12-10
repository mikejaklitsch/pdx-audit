"""Worker and diff3 paths the main tests do not reach: a function that raises in
the worker, a worker that cannot start or breaks, a node's repr, and a compare
with no current vanilla text."""
import pytest

from pdxaudit import diff3, worker


def test_an_exception_in_the_worker_comes_back_with_its_traceback():
    with pytest.raises(worker.WorkerError, match="JSONDecodeError"):
        worker.call("test-errors", "json:loads", "{not json")


def test_a_worker_that_cannot_start_runs_the_function_here(monkeypatch):
    def refuse(*a, **k):
        raise OSError("no processes left")
    monkeypatch.setattr(worker.subprocess, "Popen", refuse)
    assert worker._Lane().call("json:loads", ("[1]",)) == [1]


def test_a_worker_that_breaks_is_stopped_and_the_function_runs_here():
    class Broken:
        killed = False
        stdin = stdout = None

        def poll(self):
            return None

        def kill(self):
            Broken.killed = True
    lane = worker._Lane()
    lane.proc = Broken()
    lane.proc.stdin = type("W", (), {"write": lambda self, b: (_ for _ in ()).throw(BrokenPipeError()),
                                     "flush": lambda self: None})()
    assert lane.call("json:loads", ("[2]",)) == [2]
    assert Broken.killed and lane.proc is None


def test_a_node_names_its_kind_label_and_value():
    [node] = diff3.nodes("a = 1")
    assert repr(node) == "Node(stmt 'a' ('=', '1'))"


def test_compare_needs_vanillas_current_text():
    with pytest.raises(ValueError, match="vanilla's current text is required"):
        diff3.compare("a = 1", ["a = 1", None])
