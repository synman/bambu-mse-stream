"""The logging this relay owes, proven on its real code. Fitted from a shared testing kit.

Beside it stand `log_reader.py` and `log_checks.py`, whole copies of the kit's files: change them there.

No printer and no network: the camera is a stand-in, and the relay's reader runs one round at a time.
The relay writes to stderr only, so the kit's rotation blocks are left out.

A red here is fixed in the product. An exemption names its reason on the same line, and
`test_every_allowance_is_still_true` turns red when the exemption stops being true.
"""

from __future__ import annotations

import ast
import functools
import io
import logging
import os
import queue
import socket
import socketserver
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from unittest import mock
from urllib.parse import quote

import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

import log_checks  # noqa: E402
import log_reader  # noqa: E402
import server  # noqa: E402
# >>> bounded
# <<< bounded

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = "bambu_mse_stream"
LEVEL_SETTING = "BAMBU_MSE_STREAM_LOG_LEVEL"
SWITCH_SETTING = "BAMBU_MSE_STREAM_LOG_SWITCH"
# The decorators that mark an entry point, such as "tool".
ENTRY_DECORATORS = frozenset()
# The one decorator that logs every call, so a wrapped function owes no line of its own.
LOGGED_DECORATORS = frozenset()
# Libraries a switch line may move, as the product's own Switch(..., libraries=...) lists them.
LISTED_LIBRARIES: tuple[str, ...] = ()
# The calls that register an entry, such as "add_tool".
REGISTRARS: frozenset[str] = frozenset()
# The call that installs the logging wrapper, such as "add_middleware", and a name among its arguments.
# The argument, or the installing function, is one of LOGGING_WRAPPERS or the install covers nothing.
INSTALL = ""
INSTALL_ARGUMENT = ""
# The functions or classes that write the line of each call they wrap.
LOGGING_WRAPPERS: frozenset[str] = frozenset()
# The project's own helpers that write a line for their caller, such as "log_event" or "logs.start".
LINE_WRITERS: frozenset[str] = frozenset()
# The project's own helpers, functions or classes, that cap a log file, such as "BoundedFile".
BOUNDING_HELPERS: frozenset[str] = frozenset()
# "helper target" for a helper that is not handed its file, such as "bound LOG_PATH": the target as
# the code writes it, a module name, `self.x` or a call of the module's own.
CAPPED_BY_CALL: frozenset[str] = frozenset()

# Each allowance table is keyed "path:line name" or "path name", where name is the function, so that
# a key outlives a moved line. A finding with no name is keyed "path:line" or "path function".
# A bare "path" covers a whole file in NO_LOGGER_NEEDED, PRINTS_TO_STDOUT and SETUPS only.
# Files that may hold no logger. path: reason.
NO_LOGGER_NEEDED: dict[str, str] = {}
# Writes to stdout. path, or "path function": reason. A CLI's own output and a stdio transport's
# protocol write are the usual ones.
PRINTS_TO_STDOUT: dict[str, str] = {}
# Loggers cut off from the process's handlers, such as one with its own handler.
PROPAGATE_OFF: dict[str, str] = {}
# Entry points with no line. " #2" after the name for the second of that name in a file.
UNLOGGED_ENTRIES: dict[str, str] = {
    "server.py do_GET": "each answer goes through log_request: test_every_route_writes_a_line",
}
# Handlers that swallow an error with no line. " #2" for the second in one function.
SILENT_BY_DESIGN: dict[str, str] = {
    "server.py _on_box": "a slow viewer drops a fragment, per fragment and viewer: a line would flood",
    "server.py _drop_clients": "the full queue gives up one item, so that the end marker fits",
    "server.py _drop_clients #2": "another thread took the item first, and nothing is lost",
}
# Functions that leave the process with no line. " #2" for the second of that name.
QUIET_OUTSIDE_CALLS: dict[str, str] = {}
# The places that set logging up, when the project has more than one program: the program each sets up.
SETUPS: dict[str, str] = {}
# Files appended to with no helper, and files opened in a write mode that a stream or a child process
# holds, keyed "path target", the target as the code writes it. The reason says what bounds the file,
# such as the shipped rotation config, or that the file is not a log. An entry also takes such an open
# out of the "no log file" block, never a handler or a logging setup.
APPENDS_ALLOWED: dict[str, str] = {}
# A file the rotation of a shared log leaves beside it on purpose and never writes to, such as a lock
# file. exact name: reason. The shared-file check fails when one holds a byte or is never made.
BESIDE_THE_LOG: dict[str, str] = {}

FILES = log_reader.python_files(ROOT)
# The switch's own handler, wherever the product keeps its copy.
SILENT_BY_DESIGN.update(
    {f"{f} handleError": "its line could not be written, so its report is all there is"
     for f in FILES if f.endswith("log_switch.py")}
)


def _tree(name: str) -> ast.Module:
    return log_reader._tree(ROOT, name)


def _keys(item: str) -> tuple[str, str, str]:
    """The finding, its place and its "path name": the spellings an allowance may use, the whole file left out."""
    where, _, function = item.partition(" ")
    path, _, line = where.rpartition(":")
    if not line.isdigit():  # a whole file, such as a module with no logger: keyed by its path
        return item, where, where
    if not function:
        holders = [f for f in log_reader._functions(_tree(path)) if f.lineno <= int(line) <= f.end_lineno]
        function = max(holders, key=lambda f: f.lineno).name if holders else "<module>"
    return item, where, f"{path} {function}"


def _spellings(found: list[str], counted: bool) -> list[tuple[str, set[str]]]:
    """Each finding with its keys. With `counted`, the second finding of one name in a file is
    "path name #2", so one allowance never covers both."""
    out, seen = [], {}
    for item in found:
        item_, where, name = _keys(item)
        seen[name] = seen.get(name, 0) + 1
        if counted and seen[name] > 1:
            name = f"{name} #{seen[name]}"
        out.append((item, {item_, where, name}))
    return out


def _beyond(found: list[str], allowed: dict[str, str], counted: bool = False, whole_file: bool = False) -> list[str]:
    """The findings no key of `allowed` names. Only with `whole_file` does a bare path cover its file."""
    return [
        item
        for item, keys in _spellings(found, counted)
        if not (keys | ({item.split(":")[0]} if whole_file else set())) & set(allowed)
    ]


def _stale(allowed: dict[str, str], *found: list[str], whole_file: bool = False, counted: bool = False) -> list[str]:
    """The keys of `allowed` that name none of the findings. Each list is counted on its own."""
    keys = {key for one in found for _, spelled in _spellings(one, counted) for key in spelled}
    if whole_file:
        keys |= {item.split(":")[0] for one in found for item in one}
    return sorted(set(allowed) - keys)


def _install_is_named() -> bool:
    return log_reader.install_names_wrapper(ROOT, FILES, INSTALL, INSTALL_ARGUMENT, LOGGING_WRAPPERS)


def _covered() -> list[str]:
    """The entries the wrapper installed by a call logs for."""
    if not INSTALL or not _install_is_named():
        return []
    return log_reader.covered_by_install(ROOT, FILES, ENTRY_DECORATORS, INSTALL, INSTALL_ARGUMENT)


def _unlogged_decorated() -> list[str]:
    found = log_reader.unlogged_entries(ROOT, FILES, ENTRY_DECORATORS, LOGGED_DECORATORS, line_writers=LINE_WRITERS)
    return [item for item in found if item not in _covered()]


def _unlogged_registered() -> list[str]:
    return log_reader.unlogged_registered(ROOT, FILES, REGISTRARS, LOGGING_WRAPPERS, line_writers=LINE_WRITERS)


def _unlogged_entries() -> list[list[str]]:
    """Every entry with no line, one list for each form, as its own test reads it."""
    return [
        _unlogged_decorated(),
        log_reader.unlogged_mains(ROOT, FILES, line_writers=LINE_WRITERS),
        _unlogged_registered(),
        log_reader.unlogged_http_handlers(ROOT, FILES, LOGGED_DECORATORS, line_writers=LINE_WRITERS),
    ]


def _outside_calls() -> list[str]:
    return log_reader.unlogged_outside_calls(ROOT, FILES, LOGGED_DECORATORS, line_writers=LINE_WRITERS)


def _quiet_named() -> list[str]:
    """The named line writers, wrappers and logged decorators that write no line, or are not in the project.

    A line writer writes on every call that succeeds. A wrapper or a logged decorator writes on every
    call of what it wraps, not only while it wraps. Every definition of a name must do so.
    """
    return log_reader.quiet_named(ROOT, FILES, LINE_WRITERS, LOGGING_WRAPPERS | LOGGED_DECORATORS)


def _sinks(allowed: frozenset[str]) -> list[str]:
    return log_reader.unbounded_sinks(ROOT, FILES, bounded_by=BOUNDING_HELPERS, allowed=allowed,
                                      capped_by_call=CAPPED_BY_CALL)  # fmt: skip


# >>> static
# --- static: read from disk ---------------------------------------------------------------------


def test_the_reader_saw_the_project():
    """A scan that read nothing passes everything."""
    assert FILES, "no product file was read"
    assert any(log_reader._functions(_tree(f)) for f in FILES), "no function was read in any product file"


def test_the_product_logs_at_all():
    assert any(log_reader.log_calls(_tree(f), LINE_WRITERS) for f in FILES), "no log call in the project"


def test_every_module_has_a_logger():
    found = log_reader.modules_without_logger(ROOT, FILES, line_writers=LINE_WRITERS)
    assert _beyond(found, NO_LOGGER_NEEDED, whole_file=True) == []


def test_no_log_call_builds_its_message_early():
    """An f-string, `%`, `+` or `.format` in a log call is paid even when the level is off."""
    assert log_reader.eager_log_calls(ROOT, FILES) == []


def test_nothing_prints_to_stdout():
    assert _beyond(log_reader.prints(ROOT, FILES), PRINTS_TO_STDOUT, whole_file=True) == []


def test_nothing_turns_logging_off():
    assert log_reader.disable_calls(ROOT, FILES) == []
    assert _beyond(log_reader.propagate_off(ROOT, FILES), PROPAGATE_OFF) == []


# >>> entry: programs
# A program entry: an `if __name__ == "__main__":` guard.
def test_every_program_writes_a_line():
    assert log_reader.main_programs(ROOT, FILES), "no __main__ guard was found"
    found = log_reader.unlogged_mains(ROOT, FILES, line_writers=LINE_WRITERS)
    assert _beyond(found, UNLOGGED_ENTRIES, counted=True) == []


# <<< entry: programs


# >>> entry: http
# A server class with `do_GET` and like methods.
def test_every_http_handler_writes_a_line():
    assert log_reader.http_handlers(ROOT, FILES), "no HTTP handler method was found"
    found = log_reader.unlogged_http_handlers(ROOT, FILES, LOGGED_DECORATORS, line_writers=LINE_WRITERS)
    assert _beyond(found, UNLOGGED_ENTRIES, counted=True) == []


# <<< entry: http


@pytest.mark.parametrize("path, status", [
    ("/", 200), ("/printers", 200), ("/stats", 200), ("/snapshot.jpg", 503), ("/nowhere", 404), ("/stats?printer=x", 404),
])  # fmt: skip
def test_every_route_writes_a_line(logging_set_up, path, status):
    with log_checks.rendered(PACKAGE, "%(message)s", logging.DEBUG) as lines:
        logging.getLogger(PACKAGE).setLevel(logging.DEBUG)
        assert _get(path).startswith(f"HTTP/1.0 {status}".encode())
    assert [line for line in lines.getvalue().splitlines() if str(status) in line], "the request left no line"


def test_each_named_line_writer_and_wrapper_writes_a_line():
    assert _quiet_named() == []


def test_no_error_is_swallowed_without_a_line():
    found = log_reader.unlogged_handlers(ROOT, FILES, line_writers=LINE_WRITERS)
    assert _beyond(found, SILENT_BY_DESIGN, counted=True) == []


def test_every_call_out_of_the_process_writes_a_line():
    assert _beyond(_outside_calls(), QUIET_OUTSIDE_CALLS, counted=True) == []


def test_logging_is_set_up_once_in_each_program():
    """One setup needs no allowance. With more, SETUPS names the program of each, one setup apiece."""
    found = log_reader.program_setups(ROOT, FILES)
    assert len(set(SETUPS.values())) == len(SETUPS), "SETUPS names one setup per program: two name the same one"
    if len(found) > 1:
        assert _beyond(found, SETUPS, whole_file=True) == [], "name in SETUPS the program each setup belongs to"
    for key in SETUPS:
        assert len([item for item in found if key in (*_keys(item), item.split(":")[0])]) <= 1, (key, found)


def test_no_log_file_grows_without_a_bound():
    assert _sinks(frozenset(APPENDS_ALLOWED)) == []


# >>> settings
def test_the_level_and_switch_settings_are_named_in_code():
    named = log_reader.level_settings(ROOT, FILES)
    missing = [s for s in (LEVEL_SETTING, SWITCH_SETTING) if not log_reader.names_setting(named, s)]
    assert missing == [], named


def test_the_level_and_switch_settings_are_named_in_the_readme():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert LEVEL_SETTING in readme and SWITCH_SETTING in readme, "the README must say how to flip the level"


# <<< settings


def test_every_allowance_is_still_true():
    modules = log_reader.modules_without_logger(ROOT, FILES, line_writers=LINE_WRITERS)
    handlers = log_reader.unlogged_handlers(ROOT, FILES, line_writers=LINE_WRITERS)
    assert _stale(NO_LOGGER_NEEDED, modules, whole_file=True) == []
    assert _stale(PRINTS_TO_STDOUT, log_reader.prints(ROOT, FILES), whole_file=True) == []
    assert _stale(PROPAGATE_OFF, log_reader.propagate_off(ROOT, FILES)) == []
    assert _stale(UNLOGGED_ENTRIES, *_unlogged_entries(), counted=True) == []
    assert _stale(SILENT_BY_DESIGN, handlers, counted=True) == []
    assert _stale(QUIET_OUTSIDE_CALLS, _outside_calls(), counted=True) == []
    assert _stale(SETUPS, log_reader.program_setups(ROOT, FILES), whole_file=True) == []
    allowed = frozenset(APPENDS_ALLOWED)
    assert [key for key in sorted(allowed) if _sinks(allowed - {key}) == _sinks(allowed)] == []
    reasons = [*NO_LOGGER_NEEDED.values(), *PRINTS_TO_STDOUT.values(), *PROPAGATE_OFF.values()]
    reasons += [*UNLOGGED_ENTRIES.values(), *SILENT_BY_DESIGN.values(), *QUIET_OUTSIDE_CALLS.values()]
    reasons += [*SETUPS.values(), *APPENDS_ALLOWED.values(), *BESIDE_THE_LOG.values()]
    assert all(reasons), "each allowance names its reason"


# <<< static


# >>> content
# --- content: one real operation, no switch -------------------------------------------------------


@pytest.fixture
def logging_set_up(tmp_path, monkeypatch):
    """The project's own setup on a fresh root logger, so lines are read as its handlers render them."""
    with log_checks.fresh_root(), _started(tmp_path / "switch", monkeypatch) as running:
        yield running


def test_no_secret_or_message_text_reaches_a_line_at_debug(logging_set_up):
    log_checks.no_canary(_operation, PACKAGE)


def test_no_single_argument_reaches_a_line_at_debug(logging_set_up):
    run, names, others = _arguments()
    log_checks.no_argument_reaches_a_line(run, names, PACKAGE, others=others)


def test_no_secret_reaches_stderr_when_a_line_cannot_be_written(logging_set_up):
    log_checks.no_canary_on_sink_failure(_operation, logger_name=PACKAGE)


def test_an_input_cannot_forge_a_log_line(logging_set_up):
    log_checks.one_record_per_input(lambda text: _operation((text,) * 4), PACKAGE)


def test_a_full_disk_does_not_fail_the_operation(logging_set_up):
    log_checks.survives_broken_sink(_quiet_operation, PACKAGE)


@pytest.mark.parametrize("what", ["a camera that does not answer", "a snapshot that fails", "a request that crashes"])
def test_a_real_fault_writes_a_warning_at_the_set_level(logging_set_up, what):
    run, says = _faults(logging_set_up)[what]
    log_checks.fault_writes_a_warning(run, PACKAGE, says=says, what=what)


def _quiet_operation():
    _operation(("a", "b", "c", "d"))


# <<< content


# >>> switch
# --- switch: the level flip on the real switch ----------------------------------------------------


@pytest.fixture
def switch(tmp_path, monkeypatch):
    """The project's own switch, pointed at a file in tmp_path. Returns (re-read call, file, advance, clock)."""
    path = tmp_path / "switch"
    monkeypatch.setenv(SWITCH_SETTING, str(path))
    with log_checks.fresh_root(), _started(path, monkeypatch):
        check, advance, clock = _fit_switch(monkeypatch)
        yield check, path, advance, clock


# >>> switch: running process
# The level flip, form one. A program that lives under a second leaves this out.
def test_debug_flips_on_and_off_with_no_restart(switch):
    check, path, _advance, _clock = switch
    log_checks.flips_without_restart(check, path, PACKAGE, poke=_flip_operation)


def _flip_operation():
    _operation(("a", "b", "c", "d"))


def test_one_request_is_enough_to_follow_the_switch(switch):
    """A relay whose camera never drops reads the file on its requests alone."""
    _check, path, _advance, _clock = switch
    path.write_text("DEBUG\n")
    _get("/stats")
    assert logging.getLogger(PACKAGE).level == logging.DEBUG


def test_a_running_process_flips_from_outside(tmp_path):
    path = tmp_path / "switch"
    start, poke = _child(path)
    log_checks.flips_in_a_child(start, poke, path)


# <<< switch: running process


def test_no_switch_value_silences_a_warning_or_an_error(switch):
    check, path, _advance, _clock = switch
    log_checks.never_silences_errors(check, path, PACKAGE)


def test_a_bare_switch_line_stays_in_the_package(switch):
    check, path, _advance, _clock = switch
    log_checks.bare_debug_stays_in_the_package(check, path, PACKAGE)


def test_a_switch_line_cannot_move_a_library_the_product_did_not_list(switch):
    check, path, _advance, _clock = switch
    log_checks.refuses_an_unlisted_logger(check, path, PACKAGE, LISTED_LIBRARIES)


def test_a_raised_level_reverts_by_itself(switch):
    check, path, advance, clock = switch
    log_checks.reverts_by_itself(check, path, advance, PACKAGE, clock=clock)


# <<< switch


# >>> bounded
# --- bounded: no log grows for ever ---------------------------------------------------------------
# One inner block for each way a log is bounded. Delete the ones this product does not have, their
# constants and fit functions included.
#
# A product with no log file of its own, such as a library or a stdio server whose client holds its
# stderr, deletes the other inner blocks and KEEPS "bounded: no log file". Its README then holds
# this sentence: This program writes no log file of its own.
# A product that has a log file deletes the "bounded: no log file" block.


# >>> bounded: no log file
def test_the_product_opens_no_log_file():
    found = log_reader.log_files(ROOT, FILES, frozenset(APPENDS_ALLOWED))
    assert found == [], (
        "allow a file that is not a log in APPENDS_ALLOWED with its reason, else delete this block and keep "
        f"the bounded blocks for {found}"
    )


# <<< bounded: no log file


# <<< bounded


# --- fitted to the relay ----------------------------------------------------------------------------

REAL_READER = server.Relay._reader


class _Stop(BaseException):
    """Ends the reader's endless loop at its pause."""


class _Peer:
    """The socket of one HTTP client that has sent its whole request."""

    def __init__(self, sent: bytes):
        self.sent, self.got = sent, b""

    def makefile(self, *args, **kwargs):
        return io.BytesIO(self.sent)

    def sendall(self, data):
        self.got += bytes(data)

    def shutdown(self, how):
        pass

    def close(self):
        pass


@functools.cache
def _still() -> bytes:
    """One small real JPEG, made by the relay's own encoder."""
    frame = server.av.VideoFrame(64, 48, "yuv420p")
    for plane in frame.planes:
        plane.update(bytes(plane.buffer_size))
    return server._frame_to_jpeg(frame)


class _started:
    """The relay's real main(), up to the moment it would serve for ever. No camera reader runs."""

    def __init__(self, switch_file, monkeypatch):
        settings = {"BAMBU_HOSTNAME": "printer.invalid", "BAMBU_ACCESS_CODE": "made-up", "BAMBU_CAMERA": "jpeg",
                    SWITCH_SETTING: str(switch_file)}  # fmt: skip
        for name in ("BAMBU_PRINTERS", "BAMBU_NAME", LEVEL_SETTING):
            monkeypatch.delenv(name, raising=False)
        for name, value in settings.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr(sys, "argv", ["server.py", "--bind", "localhost", "--port", "0"])
        monkeypatch.setattr(server.Relay, "_reader", lambda self: None)
        monkeypatch.setattr(server, "switch", None)
        monkeypatch.setattr(server.Handler, "relays", {})
        self.held = []
        monkeypatch.setattr(socketserver.BaseServer, "serve_forever", lambda web, *_: self.held.append(web))

    def __enter__(self):
        server.main()
        return self.held[0]

    def __exit__(self, *_):
        self.held[0].server_close()


def _ask(sent: str) -> bytes:
    """One request through the real handler, on this thread."""
    peer = _Peer(sent.encode())
    server.Handler(peer, ("localhost", 0), None)
    return peer.got


def _get(path: str, agent: str = "plain") -> bytes:
    agent = agent.replace("\r", " ").replace("\n", " ")
    return _ask(f"GET {path} HTTP/1.0\r\nUser-Agent: {agent}\r\n\r\n")


def _one_round(relay):
    with mock.patch.object(server.time, "sleep", side_effect=_Stop):
        try:
            REAL_READER(relay)
        except _Stop:
            pass


def _drive(name="plain", host="plain", code="plain", path="plain", query="plain", agent="plain", broken="plain",
           error="plain"):  # fmt: skip
    """A relay's day: a still, its viewers, two lost cameras and a client that speaks no HTTP."""
    still, wide = server.Relay(name, host, code, "jpeg"), server.Relay(name, host, code, "rtsps")
    with mock.patch.object(server.Handler, "relays", {name: still}):
        with mock.patch.object(server, "_jpeg_frames", return_value=[_still()]):
            still._run_jpeg()
        assert _get("/snapshot.jpg", agent).startswith(b"HTTP/1.0 200"), "the still was not served"
        with mock.patch.object(server.queue.Queue, "get", side_effect=queue.Empty):
            assert b"moof" in _get("/stream.mp4", agent), "the stream held no fragment"
        for page in ("/", "/printers", "/stats", "/" + quote(path), "/stats?printer=" + quote(query)):
            _get(page, agent)
        _ask(broken + "\r\n")
        with mock.patch.object(server, "_jpeg_frames", side_effect=OSError(error)):
            _one_round(still)
        with mock.patch.object(server.av, "open", side_effect=lambda url, **_: _refuse(url)):
            _one_round(wide)


def _refuse(url):
    raise OSError(f"made-up: cannot open {url}")


def _operation(inputs):
    first, second, third, fourth = inputs
    _drive(name=first, host=second, code=third, path=fourth, query=first, agent=second, broken=third, error=fourth)


def _arguments():
    return _drive, ("name", "host", "code", "path", "query", "agent", "broken", "error"), {}


def _crash(web):
    """A request whose answer raises, handled as the server's own thread does it."""
    with mock.patch.object(server.Relay, "rates", side_effect=RuntimeError("made-up")):
        web.process_request_thread(_Peer(b"GET /stats HTTP/1.0\r\n\r\n"), ("localhost", 0))


def _lost_camera():
    relay = server.Relay("plain", "plain", "plain", "jpeg")
    with mock.patch.object(server, "_jpeg_frames", side_effect=ConnectionRefusedError("made-up")):
        _one_round(relay)


def _bad_snapshot():
    with mock.patch.object(server.Relay, "snapshot", side_effect=ValueError("made-up")):
        assert _get("/snapshot.jpg").startswith(b"HTTP/1.0 503")


def _faults(web):
    return {
        "a camera that does not answer": (_lost_camera, "ConnectionRefusedError"),
        "a snapshot that fails": (_bad_snapshot, "ValueError"),
        "a request that crashes": (lambda: _crash(web), "RuntimeError"),
    }


def _fit_switch(monkeypatch):
    now = [time.time()]
    monkeypatch.setattr(server.switch, "clock", lambda: now[0])
    monkeypatch.setattr(server.switch, "interval", 0)
    monkeypatch.setattr(server.switch, "_next", 0.0)
    return server.switch.check, lambda seconds: now.__setitem__(0, now[0] + seconds), lambda: now[0]


def _child(switch_file: Path):
    """The real program. Nothing answers at its camera, so it writes a WARNING every two seconds.

    The relay reports a repeated camera error at WARNING once per `REPEAT_WARN_S`. The check needs a
    line per request, so the child runs with that interval at 0, which is every failure at WARNING.
    """
    with socket.create_server(("localhost", 0)) as free:
        port = free.getsockname()[1]
    env = log_checks.Env({k: v for k, v in os.environ.items() if not k.startswith("BAMBU_")})
    env |= {"BAMBU_HOSTNAME": "localhost", "BAMBU_ACCESS_CODE": "made-up", "BAMBU_CAMERA": "jpeg",
            SWITCH_SETTING: str(switch_file), "PYTHONDONTWRITEBYTECODE": "1"}  # fmt: skip

    def start():
        return subprocess.Popen(
            [sys.executable, "-c", "import server; server.REPEAT_WARN_S = 0; server.main()",
             "--bind", "localhost", "--port", str(port)],
            cwd=ROOT, env=env, stdin=subprocess.PIPE, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True,
            start_new_session=True,
        )  # fmt: skip

    def poke():
        end = time.monotonic() + 20
        while True:
            try:
                urllib.request.urlopen(f"http://localhost:{port}/stats", timeout=5).close()
                return
            except OSError:
                assert time.monotonic() < end, "the relay did not answer"
                time.sleep(0.05)

    return start, poke
