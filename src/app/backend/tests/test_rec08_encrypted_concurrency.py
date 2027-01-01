"""REC-08: the encrypted workspace under concurrent requests.

Two symptoms, one cause.

F-PERF-001 recorded that six concurrent reads of a running SCANER began to
fail, that the failures were client-side connection resets, and that the
server logged HTTP 200 for every request -- so the root cause was left open
and the Dashboard was given a batching bound rather than a cure. Separately,
the Product Owner found an HTTP 500 banner on the Cases workspace, which
fires four requests in one ``Promise.all``.

The cause is the pool, and it is in the **encrypted** path only. SQLCipher
needs a ``creator``, and the engine was built on a ``sqlite://`` URL to supply
one. SQLAlchemy reads that URL as memory-style and chooses
``SingletonThreadPool``, whose default size is five: it holds one connection
per thread and closes the excess. FastAPI runs these synchronous endpoints on
a thread pool far larger than five.

Measured, against a running encrypted workspace, changing only this one line
(``audit/SCANER-REC-08/scripts/measure_concurrency.py``):

===============  ==========================  ===================
concurrency      SingletonThreadPool         QueuePool
===============  ==========================  ===================
6                0/36                        0/36
8                23/48 reset by peer         0/48
12               72/72, server stopped       0/72
16               96/96, server stopped       0/96
===============  ==========================  ===================

At twelve and sixteen the old pool does not merely fail requests: the
connections are refused outright, which is the server having stopped
accepting them. That is F-PERF-001's "the server logged 200 for every
request, and the client saw resets", seen from the other side.

The plaintext path gets a file URL and therefore ``QueuePool`` already, which
is why 502 backend tests never saw any of it: the suite runs unencrypted.
These tests run encrypted, because that is the configuration an operator has.

The Cases 500 is *consistent* with this and is not proven to be it: it was
observed once, in a submitted screenshot, and did not reproduce in eleven
subsequent attempts. What can be said is that the workspace that fires the
most concurrent requests showed the failure, and that the fault those
requests could hit is now fixed and measured.
"""
import base64
import contextlib
import os
import secrets
import shutil
import tempfile
import threading

import pytest
from sqlalchemy import text


@contextlib.contextmanager
def workspace(**env):
    """Build an engine under a temporary configuration, and put it back.

    ``settings`` is a single mutable object that every module imported by
    name, and ``reload()`` rewrites it in place. Changing the environment for
    a test is therefore not enough: the object has to be reloaded afterwards
    too, and under the *restored* environment. The first version of this file
    used monkeypatch, whose undo runs after the fixture's teardown, so
    ``settings`` kept pointing at a deleted temporary workspace and
    twenty-five later tests failed -- the suite's own version of the defect
    these tests are about.
    """
    from scaner.core import config
    from scaner.db import session as session_module

    data_dir = tempfile.mkdtemp(prefix="scaner-rec08-pool-")
    before = dict(os.environ)
    engine = None
    try:
        os.environ["SCANER_DATA_DIR"] = data_dir
        for key, value in env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        config.settings.reload()
        engine = session_module.make_engine()
        yield engine
    finally:
        if engine is not None:
            engine.dispose()
        os.environ.clear()
        os.environ.update(before)
        config.settings.reload()
        session_module.reset_engine()
        shutil.rmtree(data_dir, ignore_errors=True)


@pytest.fixture()
def encrypted_engine():
    """An engine built the way a real workspace builds one: with a key."""
    pytest.importorskip("sqlcipher3")
    with workspace(
            SCANER_DB_KEY=base64.b64encode(secrets.token_bytes(32)).decode(),
            SCANER_MASTER_KEY_B64=base64.b64encode(
                secrets.token_bytes(32)).decode(),
            SCANER_ALLOW_PLAINTEXT_SYNTHETIC=None) as engine:
        yield engine


def test_the_encrypted_engine_does_not_use_a_five_connection_thread_pool(
        encrypted_engine):
    """The pool is named, not inherited from the shape of the URL."""
    name = type(encrypted_engine.pool).__name__
    assert name != "SingletonThreadPool", (
        "the encrypted engine fell back to SingletonThreadPool, whose default "
        "size is five; the sixth concurrent request closes a connection the "
        "fifth is using")
    assert name == "QueuePool"
    assert encrypted_engine.pool.size() >= 10


def test_sixteen_concurrent_readers_all_succeed(encrypted_engine):
    """The measurement F-PERF-001 is about, at the layer that failed.

    Sixteen threads, comfortably past the five SingletonThreadPool allows,
    each opening a connection and reading.

    Note what this test does *not* do: the old pool passes it. The failure
    needs a server under load, not an engine in a test process, which is why
    the evidence for the cause is the before-and-after measurement in the
    module docstring and why that probe is kept as a script. This test pins
    the configuration; the probe pins the behaviour.
    """
    with encrypted_engine.connect() as conn:
        conn.execute(text("CREATE TABLE probe (id INTEGER PRIMARY KEY, v TEXT)"))
        conn.execute(text("INSERT INTO probe (v) VALUES ('synthetic')"))
        conn.commit()

    errors: list[str] = []
    done = threading.Barrier(16, timeout=60)

    def read():
        try:
            done.wait()
            for _ in range(6):
                with encrypted_engine.connect() as conn:
                    rows = conn.execute(text("SELECT v FROM probe")).all()
                    assert rows and rows[0][0] == "synthetic"
        except Exception as exc:                              # noqa: BLE001
            errors.append(f"{type(exc).__name__}: {exc}")

    threads = [threading.Thread(target=read) for _ in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=90)

    assert not errors, f"{len(errors)} of 16 readers failed: {errors[:3]}"


def test_a_writer_and_readers_do_not_deadlock(encrypted_engine):
    """busy_timeout, which WAL does not make unnecessary.

    One writer holds its lock while readers arrive. Without a busy timeout a
    reader that meets the lock fails the operator's request outright; with
    one it waits.
    """
    with encrypted_engine.connect() as conn:
        conn.execute(text("CREATE TABLE ledger (id INTEGER PRIMARY KEY, v TEXT)"))
        conn.commit()
        timeout = conn.execute(text("PRAGMA busy_timeout")).scalar()
    assert timeout and int(timeout) >= 5000, (
        f"busy_timeout is {timeout}: a reader that meets a write lock fails "
        "rather than waiting")

    errors: list[str] = []

    def write(n):
        try:
            with encrypted_engine.connect() as conn:
                for i in range(20):
                    conn.execute(text("INSERT INTO ledger (v) VALUES (:v)"),
                                 {"v": f"{n}-{i}"})
                    conn.commit()
        except Exception as exc:                              # noqa: BLE001
            errors.append(f"{type(exc).__name__}: {exc}")

    threads = [threading.Thread(target=write, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=90)

    assert not errors, f"writers failed: {errors[:3]}"
    with encrypted_engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM ledger")).scalar() == 160


def test_the_plaintext_path_is_unaffected():
    """The synthetic configuration the suite runs in keeps its own pool."""
    with workspace(SCANER_ALLOW_PLAINTEXT_SYNTHETIC="1",
                   SCANER_DB_KEY=None) as engine:
        assert type(engine.pool).__name__ == "QueuePool"
        with engine.connect() as conn:
            assert int(conn.execute(text("PRAGMA busy_timeout")).scalar()) \
                >= 5000
