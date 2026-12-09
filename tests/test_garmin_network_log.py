"""Forum PM 09.12.2026 (kilka, Docker): one Garmin read timeout put garminconnect's whole traceback into the log,
ahead of the bridge's own line about it. A request that failed on the way or at the server is one line with the
reason now; --verbose keeps the traceback, and anything that isn't a network failure keeps it too."""
import logging
from types import SimpleNamespace

import pytest
import requests
from garminconnect import Garmin, GarminConnectConnectionError

from garmin_intervals_bridge.garmin import GARMIN_REQUEST_LOG, network_reason

PATH = "/usersummary-service/usersummary/daily/someone"
READ = "HTTPSConnectionPool(host='connectapi.garmin.com', port=443): Read timed out. (read timeout=15)"


def failing(exc):
    """The real library, its transport replaced by one that raises."""
    api = Garmin(retry_attempts=0)

    def connectapi(path, **kwargs):
        raise exc
    api.client = SimpleNamespace(connectapi=connectapi)
    return api


def library_records(caplog):
    return [r for r in caplog.records if r.name == GARMIN_REQUEST_LOG]


def test_a_read_timeout_is_one_line_with_the_reason(caplog):
    caplog.set_level(logging.INFO)
    with pytest.raises(GarminConnectConnectionError):
        failing(requests.exceptions.ReadTimeout(READ)).connectapi(PATH)
    [record] = library_records(caplog)
    assert record.levelno == logging.WARNING and record.exc_info is None
    assert "no answer from connectapi.garmin.com within 15 s (read timeout)" in record.getMessage()
    assert "--verbose" in record.getMessage()
    assert "Traceback" not in caplog.text and len(caplog.text.strip().splitlines()) == 1


def test_verbose_keeps_the_whole_traceback(caplog):
    caplog.set_level(logging.DEBUG)
    with pytest.raises(GarminConnectConnectionError):
        failing(requests.exceptions.ReadTimeout(READ)).connectapi(PATH)
    [record] = [r for r in library_records(caplog) if r.exc_info]
    assert record.levelno == logging.ERROR
    assert "Traceback" in caplog.text and "ReadTimeout" in caplog.text


def test_anything_else_keeps_its_traceback(caplog):
    caplog.set_level(logging.INFO)
    with pytest.raises(GarminConnectConnectionError):
        failing(ValueError("an answer the library could not read")).connectapi(PATH)
    [record] = library_records(caplog)
    assert record.levelno == logging.ERROR and record.exc_info
    assert "Traceback" in caplog.text


def http_error(status):
    response = requests.Response()
    response.status_code = status
    response.url = "https://connectapi.garmin.com/x?calendarDate=2026-12-09"
    return requests.exceptions.HTTPError(f"{status} Server Error: Oops for url: {response.url}", response=response)


@pytest.mark.parametrize("exc, reason", [
    (requests.exceptions.ReadTimeout(READ), "no answer from connectapi.garmin.com within 15 s (read timeout)"),
    (requests.exceptions.ConnectTimeout(
        "HTTPSConnectionPool(host='connectapi.garmin.com', port=443): Max retries exceeded with url: "
        "/x?calendarDate=2026-12-09 (Caused by ConnectTimeoutError(<conn>, 'Connection to connectapi.garmin.com "
        "timed out. (connect timeout=15)'))"), "no connection to connectapi.garmin.com within 15 s (connect timeout)"),
    (requests.exceptions.ConnectionError(
        "HTTPSConnectionPool(host='connectapi.garmin.com', port=443): Max retries exceeded with url: "
        "/x?calendarDate=2026-12-09 (Caused by NameResolutionError(\"<conn>: Failed to resolve "
        "'connectapi.garmin.com' ([Errno -3] Temporary failure in name resolution)\"))"),
     "connectapi.garmin.com could not be looked up (DNS)"),
    (requests.exceptions.ConnectionError(
        "HTTPSConnectionPool(host='connectapi.garmin.com', port=443): Max retries exceeded with url: /x "
        "(Caused by NewConnectionError('<conn>: Failed to establish a new connection: [Errno 111] Connection "
        "refused'))"), "connectapi.garmin.com refused the connection"),
    (requests.exceptions.ConnectionError(
        "('Connection aborted.', RemoteDisconnected('Remote end closed connection without response'))"),
     "Garmin dropped the connection"),
    (requests.exceptions.SSLError(
        "HTTPSConnectionPool(host='connectapi.garmin.com', port=443): Max retries exceeded with url: /x "
        "(Caused by SSLError(SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify "
        "failed: self-signed certificate in certificate chain')))"),
     "TLS error with connectapi.garmin.com (CERTIFICATE_VERIFY_FAILED)"),
    (http_error(503), "connectapi.garmin.com answered HTTP 503"),
    (http_error(404), None),                                   # an answer, not a failure on the way
    (ValueError("Expecting value: line 1 column 1"), None),
])
def test_the_reason_in_a_few_words(exc, reason):
    assert network_reason(exc) == reason


def test_the_reason_never_carries_the_url():
    exc = requests.exceptions.ConnectionError(
        "HTTPSConnectionPool(host='connectapi.garmin.com', port=443): Max retries exceeded with url: "
        "/x?calendarDate=2026-12-09 (Caused by ProtocolError('weird'))")
    assert network_reason(exc) == "connection to connectapi.garmin.com failed (ConnectionError)"


def test_a_wrapped_failure_reads_through_to_its_cause():
    try:
        try:
            raise requests.exceptions.ReadTimeout(READ)
        except requests.exceptions.ReadTimeout as inner:
            raise GarminConnectConnectionError(f"Connection error: {inner}") from inner
    except GarminConnectConnectionError as outer:
        assert network_reason(outer) == "no answer from connectapi.garmin.com within 15 s (read timeout)"
