import logging

from docuauto.logging_setup import REDACTED, RedactingFilter


def _record(msg):
    return logging.LogRecord("t", logging.INFO, __file__, 1, msg, (), None)


def test_secret_values_are_masked():
    f = RedactingFilter({"API_KEY": "supersecret123", "HARMLESS": "supersecret123x", "SHORT_TOKEN": "abc"})
    rec = _record("calling with supersecret123 now")
    f.filter(rec)
    assert "supersecret123" not in rec.getMessage()
    assert REDACTED in rec.getMessage()


def test_non_secret_names_and_short_values_untouched():
    f = RedactingFilter({"COLOR": "bluebluebluе", "SHORT_TOKEN": "abc"})
    rec = _record("abc and bluebluebluе")
    f.filter(rec)
    assert rec.getMessage() == "abc and bluebluebluе"
