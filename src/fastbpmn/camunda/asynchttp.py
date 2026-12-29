import asyncio
import json
import re
from typing import Any, Optional, Union

import httpx2
from pydantic import HttpUrl
from structlog import getLogger

from .json import CamundaJSONEncoder

ACCEPT_HEADER = {"accept": "application/json"}
CONTENT_TYPE_HEADER = {"content-type": "application/json"}
FOLLOW_REDIRECTS = True
# Seconds to wait before a request answered with 401 is sent again. Camunda 7 locks
# a user for a few seconds after a failed login and rejects even valid credentials
# meanwhile, so the first delay has to be longer than that lock (3s by default).
UNAUTHORIZED_RETRY_DELAYS = (4.0, 8.0)

logger = getLogger(__name__)


def prepare_http_data(data: Optional[Union[str, dict, Any]]) -> Optional[str]:
    """
    Prepare the given data element to be used in a http request.
    :param data:
    :return:
    """
    if data is None:
        return None

    if isinstance(data, str):
        # Might be a json already
        return data

    return json.dumps(data, cls=CamundaJSONEncoder)


class AsyncCamundaHTTP:
    """
    Perform http requests
    """

    def __init__(
        self,
        base_url: httpx2.URL
        | HttpUrl
        | str,  # ToDo[fd]: let settings export as httpx2.URL
        username: Optional[str] = None,
        password: Optional[str] = None,
        timeout: float | None = None,
    ):
        """
        Initialize Class
        """
        if not timeout:
            timeout = 30.0

        if not base_url:
            raise ValueError("base_url cannot be None")

        try:
            # if base_url is HttpURL we use unicode_string to transform
            base_url = base_url.unicode_string()
        except AttributeError:
            # on failure, we assume it's already a string
            pass

        # force trailing slash
        # base_url += '' if base_url.endswith('/') else '/'

        auth = httpx2.BasicAuth(username, password) if username and password else None

        # httpx2 logs every request URL (and puts it into error messages), so
        # credentials must not stay part of the URL
        url = httpx2.URL(str(base_url))
        if url.userinfo:
            auth = auth or httpx2.BasicAuth(url.username, url.password)
            base_url = url.copy_with(userinfo=b"")

        if password and re.search(r"%[0-9A-Fa-f]{2}", password):
            logger.warning(
                "camunda_password contains '%XX' sequences and is used exactly as "
                "written. If it was copied from a URL, decode it first."
            )

        self.username = username or url.username or None
        self.host = url.host

        self.http_client = httpx2.AsyncClient(
            base_url=base_url,
            headers=ACCEPT_HEADER,
            auth=auth,
            follow_redirects=FOLLOW_REDIRECTS,
            timeout=timeout,
        )
        self.shttp_client = httpx2.Client(
            base_url=base_url,
            headers=ACCEPT_HEADER,
            auth=auth,
            follow_redirects=FOLLOW_REDIRECTS,
            timeout=timeout,
        )

    def __del__(self):
        """
        Delete session object
        """
        try:
            del self.http_client
        except AttributeError:
            pass

    async def _send(self, method: str, resource: str, **kwargs: Any) -> httpx2.Response:
        """
        Send a request and send it again if it was answered with 401. Such a request
        was not executed by the engine, so repeating it is safe for any method.
        """
        for delay in UNAUTHORIZED_RETRY_DELAYS:
            res = await self.http_client.request(method, resource, **kwargs)
            if res.status_code != 401:
                return res

            logger.warning(
                "Camunda at %s rejected the credentials of user %s (wrong password or "
                "user temporarily locked), retrying %s %s in %ss",
                self.host,
                self.username,
                method,
                resource,
                delay,
            )
            await asyncio.sleep(delay)

        return await self.http_client.request(method, resource, **kwargs)

    async def get(
        self, resource: str, params: dict = None, binary: bool = False
    ) -> Optional[dict]:
        """
        Perform GET request and return result as dict

        :param resource: path to Camunda API endpoint
        :param params: optional query parameters
        :param binary: for file download (I assume)
        """

        try:
            res = await self.http_client.get(resource, params=params)
            res.raise_for_status()
        except httpx2.TimeoutException as exc:
            # Maybe set up for a retry, or continue in a retry loop
            raise SystemExit("Timeout") from exc
        except httpx2.TooManyRedirects as exc:
            # Tell the user their URL was bad and try a different one
            raise SystemExit("Too Many Redirects") from exc
        except httpx2.HTTPError as exc:
            logger.error(exc)
            raise SystemExit(exc) from exc

        try:
            j = res.content if binary else res.json()
        except ValueError:
            logger.error("%s %s", res.status_code, res.text)
            raise
        return j

    def sget(
        self, resource: str, params: dict = None, binary: bool = False
    ) -> Optional[dict]:
        """
        Perform GET request and return result as dict

        :param resource: path to Camunda API endpoint
        :param params: optional query parameters
        :param binary: for file download (I assume)
        """

        try:
            res = self.shttp_client.get(resource, params=params)
            res.raise_for_status()
        except httpx2.TimeoutException as exc:
            # Maybe set up for a retry, or continue in a retry loop
            raise SystemExit("Timeout") from exc
        except httpx2.TooManyRedirects as exc:
            # Tell the user their URL was bad and try a different one
            raise SystemExit("Too Many Redirects") from exc
        except httpx2.HTTPError as exc:
            logger.error(exc)
            raise SystemExit(exc) from exc

        try:
            j = res.content if binary else res.json()
        except ValueError:
            logger.error("%s %s", res.status_code, res.text)
            raise
        return j

    async def get_raw(
        self, resource: str, params: dict = None, binary: bool = False
    ) -> Optional[dict] | bytes:
        """
        Perform GET request and return result as dict

        :param resource: path to Camunda API endpoint
        :param params: optional query parameters
        :param binary: for file download (I assume)
        """

        try:
            res = await self._send("GET", resource, params=params)
            res.raise_for_status()
        except httpx2.TimeoutException as exc:
            raise exc
        except httpx2.TooManyRedirects as exc:
            raise exc
        except httpx2.HTTPStatusError as exc:
            raise exc
        except httpx2.HTTPError as exc:
            raise exc

        try:
            j = res.content if binary else res.json()
        except ValueError:
            logger.error("%s %s", res.status_code, res.text)
            raise
        return j

    async def post_raw(
        self, resource: str, data: Optional[Union[dict, str]]
    ) -> Optional[dict]:
        """
        Perform POST request and return result

        :param resource: path to Camunda API endpoint
        :param data:
        """

        data_json = prepare_http_data(data)

        try:
            res = await self._send(
                "POST", resource, content=data_json, headers=CONTENT_TYPE_HEADER
            )
            res.raise_for_status()
        except httpx2.TimeoutException as exc:
            raise exc
        except httpx2.TooManyRedirects as exc:
            raise exc
        except httpx2.HTTPStatusError as exc:
            raise exc
        except httpx2.HTTPError as exc:
            raise exc

        if res.status_code == 204:
            return None
        if res.status_code != 200:
            logger.warning(res)

        try:
            j = res.json()
        except ValueError:
            logger.error("%s %s", res.status_code, res.text)
            # Todo: should we really return None here?
            return None
        return j

    async def post(
        self, resource: str, data: Optional[Union[dict, str]]
    ) -> Optional[dict] | list:
        """
        Perform POST request and return result. Raises httpx2.HTTPError on failure.

        :param resource: path to Camunda API endpoint
        :param data:
        """

        data_json = prepare_http_data(data)

        res = await self.http_client.post(
            resource, content=data_json, headers=CONTENT_TYPE_HEADER
        )
        res.raise_for_status()

        if res.status_code == 204:
            return None
        if res.status_code != 200:
            logger.warning(res)

        try:
            j = res.json()
        except ValueError:
            logger.error("%s %s", res.status_code, res.text)
            # Todo: should we really return None here?
            return None
        return j

    async def put(self, resource: str, data=Optional[dict]) -> Optional[dict]:
        """
        Perform PUT request and return result as dict

        :param resource: path to Camunda API endpoint
        :param data:
        :return: Result as dict, None on failure
        """

        j = json.dumps(data, cls=CamundaJSONEncoder) if data else None

        try:
            res = await self.http_client.put(
                resource, content=j, headers=CONTENT_TYPE_HEADER
            )
            res.raise_for_status()
        except httpx2.TimeoutException as exc:
            # Maybe set up for a retry, or continue in a retry loop
            raise SystemExit("Timeout") from exc
        except httpx2.TooManyRedirects as exc:
            # Tell the user their URL was bad and try a different one
            raise SystemExit("Too Many Redirects") from exc
        except httpx2.HTTPStatusError as exc:
            # Todo: here we should catch Camunda PE HTTP responses and indicate as a Taskfailure.
            #   in the meantime, just show the log
            logger.error(exc.response.status_code)
            logger.error(exc.response.text)
            raise SystemExit(exc) from exc
        except httpx2.HTTPError as exc:
            # Todo: here we should catch Camunda PE HTTP responses and indicate as a Taskfailure.
            #   in the meantime, just show the log
            logger.error(exc)
            raise SystemExit(exc) from exc

        logger.debug("PUT %s %s", res.status_code, resource)
        try:
            j = res.json()
        except ValueError:
            logger.error("%s %s", res.status_code, res.text)
            return None
        return j

    async def delete(self, resource: str):
        """
        Perform DELETE request

        :param resource: path to Camunda API endpoint
        """

        try:
            res = await self.http_client.delete(resource)
            res.raise_for_status()
        except httpx2.TimeoutException as exc:
            # Maybe set up for a retry, or continue in a retry loop
            raise SystemExit("Timeout") from exc
        except httpx2.TooManyRedirects as exc:
            # Tell the user their URL was bad and try a different one
            raise SystemExit("Too Many Redirects") from exc
        except httpx2.HTTPStatusError as exc:
            # Todo: here we should catch Camunda PE HTTP responses and indicate as a Taskfailure.
            #   in the meantime, just show the log
            logger.error(exc.response.status_code)
            logger.error(exc.response.text)
            # raise SystemExit(exc) from exc
        except httpx2.HTTPError as exc:
            # Todo: here we should catch Camunda PE HTTP responses and indicate as a Taskfailure.
            #   in the meantime, just show the log
            logger.error(exc)
        else:
            return res
