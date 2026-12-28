import json

import httpx2
import pytest
from pytest_httpx import HTTPXMock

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
