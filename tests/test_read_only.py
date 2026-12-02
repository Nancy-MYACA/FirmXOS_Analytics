"""The dashboard must never write to GHL — enforced in the client itself."""

import pytest

from models.ghl.client import ReadOnlyGhlClient, ReadOnlyViolation


@pytest.mark.parametrize("method,path", [
    ("POST", "/contacts/"),
    ("PUT", "/contacts/abc"),
    ("DELETE", "/contacts/abc"),
    ("PATCH", "/opportunities/xyz"),
    ("POST", "/opportunities/"),
    ("POST", "/contacts/abc/tags"),
])
def test_writing_requests_are_blocked(method, path):
    with pytest.raises(ReadOnlyViolation):
        ReadOnlyGhlClient.assert_read_only(method, path)


@pytest.mark.parametrize("method,path", [("GET", "/users/"), ("POST", "/contacts/search")])
def test_reads_are_allowed(method, path):
    ReadOnlyGhlClient.assert_read_only(method, path)


def test_blocked_before_any_network_call(monkeypatch):
    client = ReadOnlyGhlClient("key", "https://example.invalid", "2021-07-28")
    monkeypatch.setattr(client, "_session", lambda: pytest.fail("no request may be sent"))
    with pytest.raises(ReadOnlyViolation):
        client._request("DELETE", "/contacts/abc")


class _Resp:
    def __init__(self, body, status=200):
        self.status_code, self._body, self.headers, self.content = status, body, {}, b"x"

    def json(self):
        if self._body is None:
            raise ValueError("Unterminated string")   # what a cut-off download looks like
        return self._body


class _Session:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), 0

    def request(self, *args, **kwargs):
        self.calls += 1
        return self.responses.pop(0)


def test_cut_off_200_is_retried(monkeypatch):
    client = ReadOnlyGhlClient("key", "https://example.invalid", "2021-07-28", max_retry_seconds=30)
    session = _Session([_Resp(None), _Resp({"contacts": [], "total": 0})])
    monkeypatch.setattr(client, "_session", lambda: session)
    monkeypatch.setattr(ReadOnlyGhlClient, "_sleep", staticmethod(lambda attempt, retry_after: None))
    assert client.search("/contacts/search", {}) == {"contacts": [], "total": 0}
    assert session.calls == 2


def test_api_key_not_in_repr():
    assert "secret-key" not in repr(ReadOnlyGhlClient("secret-key", "https://x", "v"))


def test_public_surface_has_no_write_methods():
    public = {n for n in dir(ReadOnlyGhlClient) if not n.startswith("_")}
    assert public == {"get", "search", "assert_read_only", "READ_ONLY_POST_PATHS"}
