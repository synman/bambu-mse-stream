"""A camera that stays off is reported at WARNING once per interval, not every 2 s."""
import logging
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server  # noqa: E402


def _relay():
    with mock.patch.object(server.threading, "Thread"):
        return server.Relay("plain", "plain", "plain", "jpeg")


def _levels(caplog):
    return [r.levelno for r in caplog.records if "reader error" in r.getMessage()]


def test_a_repeated_reader_error_warns_once_then_drops_to_debug(caplog):
    relay = _relay()
    with caplog.at_level(logging.DEBUG, logger=server.PACKAGE):
        for _ in range(5):
            relay._log_reader_error("ConnectionRefusedError")
    assert _levels(caplog) == [logging.WARNING] + [logging.DEBUG] * 4


def test_a_new_kind_of_reader_error_warns_at_once(caplog):
    relay = _relay()
    with caplog.at_level(logging.DEBUG, logger=server.PACKAGE):
        relay._log_reader_error("ConnectionRefusedError")
        relay._log_reader_error("TimeoutError")
    assert _levels(caplog) == [logging.WARNING, logging.WARNING]


def test_a_reader_error_that_goes_on_warns_again_after_the_interval_with_its_count(caplog):
    relay = _relay()
    clock = [1000.0]
    with mock.patch.object(server.time, "monotonic", lambda: clock[0]), \
            caplog.at_level(logging.DEBUG, logger=server.PACKAGE):
        for _ in range(3):
            relay._log_reader_error("ConnectionRefusedError")
        clock[0] += server.REPEAT_WARN_S
        relay._log_reader_error("ConnectionRefusedError")
    assert _levels(caplog) == [logging.WARNING, logging.DEBUG, logging.DEBUG, logging.WARNING]
    assert "2 more since the last report" in caplog.records[-1].getMessage()


def test_two_kinds_of_reader_error_taking_turns_do_not_bring_the_flood_back(caplog):
    relay = _relay()
    with caplog.at_level(logging.DEBUG, logger=server.PACKAGE):
        for _ in range(4):
            relay._log_reader_error("TimeoutError")
            relay._log_reader_error("OSError")
    assert _levels(caplog) == [logging.WARNING] * 2 + [logging.DEBUG] * 6
