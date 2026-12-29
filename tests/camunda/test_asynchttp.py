import json

import httpx2
import pytest
from pytest_httpx import HTTPXMock
from structlog.testing import capture_logs

from fastbpmn.camunda import asynchttp
from fastbpmn.camunda.asynchttp import AsyncCamundaHTTP

BASE_URL = "http://localhost:8080/engine-rest"


@pytest.fixture()
def client() -> AsyncCamundaHTTP:
    return AsyncCamundaHTTP(BASE_URL, username="demo", password="secret")


async def test_get_sends_basic_auth(client: AsyncCamundaHTTP, httpx_mock: HTTPXMock):
    httpx_mock.add_response(url=f"{BASE_URL}/engine?a=1", json=[{"name": "default"}])

    assert await client.get("/engine", params={"a": 1}) == [{"name": "default"}]

    request = httpx_mock.get_request()
    assert request is not None
    assert request.headers["authorization"] == "Basic ZGVtbzpzZWNyZXQ="
    assert request.headers["accept"] == "application/json"


def test_sget_sends_basic_auth(client: AsyncCamundaHTTP, httpx_mock: HTTPXMock):
    httpx_mock.add_response(url=f"{BASE_URL}/engine", json=[])

    assert client.sget("/engine") == []

    request = httpx_mock.get_request()
    assert request is not None
    assert request.headers["authorization"] == "Basic ZGVtbzpzZWNyZXQ="


async def test_no_auth_without_credentials(httpx_mock: HTTPXMock):
    httpx_mock.add_response(json=[])

    await AsyncCamundaHTTP(BASE_URL).get("/engine")

    request = httpx_mock.get_request()
    assert request is not None
    assert "authorization" not in request.headers


async def test_get_raw_binary(client: AsyncCamundaHTTP, httpx_mock: HTTPXMock):
    httpx_mock.add_response(content=b"\x00file")

    assert await client.get_raw("/file", binary=True) == b"\x00file"


@pytest.mark.filterwarnings("error::DeprecationWarning")
@pytest.mark.parametrize(
    ("method", "http_method"),
    [("post", "POST"), ("post_raw", "POST"), ("put", "PUT")],
)
async def test_sends_json_body(
    client: AsyncCamundaHTTP, httpx_mock: HTTPXMock, method: str, http_method: str
):
    httpx_mock.add_response(method=http_method, json={"ok": True})

    result = await getattr(client, method)("/message", {"name": "Grüße"})

    assert result == {"ok": True}
    request = httpx_mock.get_request()
    assert request is not None
    assert request.headers["content-type"] == "application/json"
    assert json.loads(request.content) == {"name": "Grüße"}


@pytest.mark.parametrize("method", ["post", "post_raw"])
async def test_post_without_body_and_content(
    client: AsyncCamundaHTTP, httpx_mock: HTTPXMock, method: str
):
    httpx_mock.add_response(status_code=204)

    assert await getattr(client, method)("/message", None) is None

    request = httpx_mock.get_request()
    assert request is not None
    assert request.content == b""


async def test_raw_methods_raise_httpx2_errors(
    client: AsyncCamundaHTTP, httpx_mock: HTTPXMock
):
    httpx_mock.add_response(status_code=404)
    with pytest.raises(httpx2.HTTPStatusError):
        await client.get_raw("/missing")

    httpx_mock.add_exception(httpx2.ReadTimeout("timeout"))
    with pytest.raises(httpx2.TimeoutException):
        await client.post_raw("/slow", {})


async def test_get_timeout_exits(client: AsyncCamundaHTTP, httpx_mock: HTTPXMock):
    httpx_mock.add_exception(httpx2.ReadTimeout("timeout"))

    with pytest.raises(SystemExit, match="Timeout"):
        await client.get("/slow")


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({}, "Basic ZGVtbzpwQHNz"),  # demo:p@ss, taken from the URL
        ({"username": "demo", "password": "secret"}, "Basic ZGVtbzpzZWNyZXQ="),
    ],
)
async def test_url_credentials_are_not_logged(
    httpx_mock: HTTPXMock,
    caplog: pytest.LogCaptureFixture,
    kwargs: dict,
    expected: str,
):
    client = AsyncCamundaHTTP("http://demo:p%40ss@localhost:8080/engine-rest", **kwargs)
    httpx_mock.add_response(url=f"{BASE_URL}/engine", json=[])
    httpx_mock.add_response(url=f"{BASE_URL}/missing", status_code=404)

    with caplog.at_level("INFO", logger="httpx2"):
        await client.get("/engine")
        with pytest.raises(httpx2.HTTPStatusError) as error:
            await client.get_raw("/missing")

    assert [r.headers["authorization"] for r in httpx_mock.get_requests()] == [
        expected,
        expected,
    ]
    assert f"{BASE_URL}/engine" in caplog.text
    for text in (caplog.text, str(error.value)):
        assert "demo" not in text
        assert "p%40ss" not in text


@pytest.fixture()
def no_retry_delay(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(asynchttp, "UNAUTHORIZED_RETRY_DELAYS", (0.0, 0.0))


@pytest.mark.parametrize("method", ["get_raw", "post_raw"])
async def test_unauthorized_request_is_sent_again(
    client: AsyncCamundaHTTP,
    httpx_mock: HTTPXMock,
    no_retry_delay: None,
    method: str,
):
    httpx_mock.add_response(status_code=401)
    httpx_mock.add_response(json={"ok": True})

    args = ("/task", None) if method == "post_raw" else ("/task",)

    assert await getattr(client, method)(*args) == {"ok": True}
    assert len(httpx_mock.get_requests()) == 2


async def test_unauthorized_request_gives_up(
    client: AsyncCamundaHTTP, httpx_mock: HTTPXMock, no_retry_delay: None
):
    for _ in range(3):
        httpx_mock.add_response(status_code=401)

    with pytest.raises(httpx2.HTTPStatusError):
        await client.post_raw("/task", {})

    assert len(httpx_mock.get_requests()) == 3


@pytest.mark.parametrize(
    "response",
    [{"status_code": 401}, {"status_code": 503}],
)
async def test_post_raises_instead_of_exiting(
    client: AsyncCamundaHTTP, httpx_mock: HTTPXMock, response: dict
):
    httpx_mock.add_response(**response)

    with pytest.raises(httpx2.HTTPStatusError):
        await client.post("/external-task", {})


@pytest.mark.parametrize("password, warned", [("p%40ss", True), ("p@ss%", False)])
def test_warns_about_encoded_password(password: str, warned: bool):
    with capture_logs() as logs:
        AsyncCamundaHTTP(BASE_URL, username="demo", password=password)

    assert any("%XX" in entry["event"] for entry in logs) is warned
    assert password not in str(logs)
