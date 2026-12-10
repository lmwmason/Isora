import os
import sys
import time

import pytest

from isora import Session
from isora.environment import AuthorizationRequired
from isora.exceptions import RemoteError, SerializationError, WorkerCrashed, WorkerTimeout
from isora.proxy import RemoteObject, release
from isora.resolver import IndexConfig
from isora.runtime import Worker

from ..fixtures.wheels import build_wheel

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def index(tmp_path_factory):
    w = tmp_path_factory.mktemp("rw")
    body = (
        "class Box:\n    def __init__(self, v): self.v = v\n    def get(self): return self.v\n"
        "    def __enter__(self): self.v += 1; return self\n    def __exit__(self, *a): self.v = -1; return False\n"
        "    def __iter__(self): return iter(range(self.v))\n"
        "def boom(): raise KeyError('missing')\n"
        "class Custom(Exception): pass\n"
        "def custom(): raise Custom('nope')\n"
        "def echo(x): return x\n"
    )
    build_wheel(w, "base-lib", "1.0", body=body + "NAME = 'one'\n")
    build_wheel(w, "base-lib", "2.0", body=body + "NAME = 'two'\n")
    build_wheel(w, "old-app", "1.0", ["base-lib<2"], module="old_app")
    build_wheel(w, "new-app", "1.0", ["base-lib>=2"], module="new_app")
    return IndexConfig(find_links=(str(w),), no_index=True)


@pytest.fixture
def session(index, tmp_path):
    with Session(authorize_install=True, index=index, cache_dir=tmp_path / "c") as s:
        yield s


def test_authorization_is_required_to_create(index, tmp_path):
    with pytest.raises(AuthorizationRequired, match="authorize_install"):
        Session(index=index, cache_dir=tmp_path / "c").load("base-lib==1.0", module="base_lib")


def test_incompatible_versions_in_one_application(session):
    one = session.load("base-lib==1.0", module="base_lib")
    two = session.load("base-lib==2.0", module="base_lib")
    assert (one.__version__, two.__version__) == ("1.0", "2.0")
    assert (one.NAME, two.NAME) == ("one", "two")
    assert one.echo({"a": [1, (2, 3)], "b": b"xy", 4: None}) == {
        "a": [1, (2, 3)],
        "b": b"xy",
        4: None,
    }
    pids = {w.pid for w in session.workers().values()}
    assert len(pids) == 2 and os.getpid() not in pids


def test_prepare_partitions_and_routes_requirements(session):
    plan = session.prepare(["old-app", "new-app"])
    assert len(plan.environments) == 2
    old = session.load("old-app")
    new = session.load("new-app")
    assert old.__name__ == "old_app" and new.__name__ == "new_app"


def test_handles_methods_context_iteration_and_release(session):
    m = session.load("base-lib==2.0", module="base_lib")
    box = m.Box(3)
    assert isinstance(box, RemoteObject) and box.get() == 3
    with box as inner:
        assert inner.v == 4
    assert box.v == -1
    box.v = 3
    assert list(box) == [0, 1, 2] and len(m.echo([1, 2])) == 2
    release(box)
    w = next(iter(session.workers().values()))
    w.request("ping")  # flushes queued releases
    with pytest.raises(ReferenceError):
        w.request("getattr", obj=RemoteObject(w, 99999, "x"), name="v")


def test_exceptions_propagate(session):
    m = session.load("base-lib==1.0", module="base_lib")
    with pytest.raises(KeyError, match="missing") as ei:
        m.boom()
    assert "Traceback" in str(ei.value.__cause__)
    with pytest.raises(RemoteError, match="Custom") as ei2:
        m.custom()
    assert ei2.value.remote_type.endswith("Custom") and "custom" in ei2.value.remote_traceback


def test_unsupported_values_are_rejected_not_pickled(session):
    m = session.load("base-lib==1.0", module="base_lib")
    with pytest.raises(SerializationError):
        m.echo(lambda: 1)
    with pytest.raises(SerializationError):
        m.echo({1, 2})
    other = session.load("base-lib==2.0", module="base_lib")
    with pytest.raises(SerializationError, match="different worker"):
        m.echo(other.Box(1))


def test_timeout_kills_worker_and_session_recovers(session):
    m = session.load("base-lib==1.0", module="base_lib")
    w = next(iter(session.workers().values()))
    t = w.request("import", module="time")
    t0 = time.time()
    with pytest.raises(WorkerTimeout):
        w.request("call", obj=t.sleep, args=(30,), timeout=1)
    assert time.time() - t0 < 10 and not w.alive
    again = session.load("base-lib==1.0", module="base_lib")
    assert again.NAME == "one" and m is not None


def test_crash_detection_and_cleanup(session):
    session.load("base-lib==1.0", module="base_lib")
    w = next(iter(session.workers().values()))
    os_mod = w.request("import", module="os")
    with pytest.raises(WorkerCrashed) as ei:
        w.request("call", obj=os_mod._exit, args=(7,))
    assert ei.value.returncode == 7 and not w.alive
    with pytest.raises(WorkerCrashed):
        w.request("ping")
    pid = w.pid
    session.close()
    assert not _alive(pid)


def _alive(pid):
    if sys.platform == "win32":  # os.kill(pid, 0) is not a probe on Windows
        import subprocess

        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True
        )
        return str(pid) in out.stdout
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def test_close_terminates_all_workers(index, tmp_path):
    s = Session(authorize_install=True, index=index, cache_dir=tmp_path / "c2")
    s.load("base-lib==1.0", module="base_lib")
    s.load("base-lib==2.0", module="base_lib")
    pids = [w.pid for w in s.workers().values()]
    s.close()
    time.sleep(0.2)
    assert not any(_alive(p) for p in pids)


def test_concurrent_requests_from_threads(session):
    import threading

    m = session.load("base-lib==2.0", module="base_lib")
    out, errs = [], []

    def work(i):
        try:
            out.append(m.echo(i * 2))
        except Exception as exc:
            errs.append(exc)

    ts = [threading.Thread(target=work, args=(i,)) for i in range(20)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs and sorted(out) == [i * 2 for i in range(20)]


def test_worker_output_never_corrupts_protocol(session):
    w = Worker(sys.executable, "p", forward_output=False).start()
    try:
        b = w.request("import", module="builtins")
        b.print("hello from worker")
        assert b.len([1, 2, 3]) == 3
        deadline = time.time() + 5  # stderr is drained by a reader thread: wait for it
        while "hello from worker" not in w.stderr_tail() and time.time() < deadline:
            time.sleep(0.05)
        assert "hello from worker" in w.stderr_tail()
    finally:
        w.close()


np = pytest.importorskip("numpy")


def test_numpy_arrays_by_value_and_shared_memory():
    big = np.arange(300_000, dtype="<f8").reshape(1000, 300)
    w = Worker(sys.executable, "np", forward_output=False, shm_threshold=1 << 16).start()
    try:
        npm = w.request("import", module="numpy")
        out = npm.add(big, 1.0)
        assert isinstance(out, np.ndarray) and (out == big + 1).all() and out.flags.writeable
        small = npm.arange(5)
        assert small.tolist() == [0, 1, 2, 3, 4]
        with pytest.raises(SerializationError):
            npm.asarray(np.array([object()]))
        s = npm.float64(2.5)  # numpy scalars cross as Python scalars
        assert s == 2.5
        shm_names = set(w.codec.segments)
        from multiprocessing import shared_memory

        for name in shm_names:
            with pytest.raises(FileNotFoundError):
                shared_memory.SharedMemory(name=name)  # consumed (unlinked) by the receiver
    finally:
        w.close()


def test_undelivered_shared_memory_is_cleaned_up():
    from isora.memory import shm
    from isora.transport import Codec

    if not shm.supported():
        pytest.skip("shared memory hand-off unsupported here")
    c = Codec(shm_threshold=1024)
    c.encode({"a": np.zeros(10_000)})
    (name,) = c.segments
    c.release_segments()
    from multiprocessing import shared_memory

    with pytest.raises(FileNotFoundError):
        shared_memory.SharedMemory(name=name)
