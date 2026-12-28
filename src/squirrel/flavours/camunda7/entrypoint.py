import re
import uuid
from typing import Annotated, Any

import typer
from pydantic import HttpUrl, TypeAdapter

from squirrel.arguments import SquirrelApp, SquirrelName, SquirrelWorkers
from fastbpmn.aetpi.servers.camunda7 import Camunda7Server
from fastbpmn.aetpi.servers.camunda7.settings import Camunda7Settings

http_url_adapter = TypeAdapter(HttpUrl)


def regex(value: str) -> re.Pattern:
    return re.compile(value)


def httpurl(value: str) -> HttpUrl:
    return http_url_adapter.validate_python(value)


ShufflePending = Annotated[
    bool | None,
    typer.Option(
        is_flag=True,
        help="Whether to shuffle pending tasks or not (default: SHUFFLE_PENDING or true)",
        envvar="CAMUNDA_SHUFFLE_PENDING",
    ),
]
Tenants = Annotated[
    list[str] | None,
    typer.Option(
        "--tenant",
        help="Specify the tenant(s) you be responsible for (can be repeated multiple times)",
        envvar="CAMUNDA_TENANTS",
    ),
]
BusinessKeyAlike = Annotated[
    re.Pattern | None,
    typer.Option(
        help="[DEPRECATED] A regular expression pattern to match with business keys (only tasks matching get handled)",
        parser=regex,
    ),
]
CamundaUrl = Annotated[
    HttpUrl | None,
    typer.Option(
        "--camunda-url",
        envvar="CAMUNDA_URL",
        parser=httpurl,
    ),
]


def coalesce(value: Any | None, default: Any | None = None) -> Any:
    return value if value is not None else default


def default_name(app: Any) -> str:
    """
    Build a name for a worker that has none configured.

    Worker ids are derived from the name only. The random suffix ensures that several
    instances of an application don't share them, otherwise the process engine would
    allow them to lock the same task.
    """
    prefix = getattr(app, "name", None) or "squirrel"
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


camunda7_app = typer.Typer()


@camunda7_app.command()
def camunda7(
    aetpi_application: SquirrelApp,
    name: SquirrelName = None,
    workers: SquirrelWorkers = None,
    # camunda7 flavour specific arguments
    camunda_url: CamundaUrl = None,
    tenants: Tenants = None,
    business_key_alike: BusinessKeyAlike = None,
    shuffle_pending: ShufflePending = None,
    camunda_username: str | None = None,
    camunda_password: str | None = None,
    camunda_timeout: float | None = None,
    camunda_poll_interval: float | None = None,
):
    """
    Start squirrel using camunda7 flavour.
    """
    settings = Camunda7Settings()

    Camunda7Server(
        aetpi_application,
        name=name or settings.name or default_name(aetpi_application),
        parallelism=coalesce(workers, settings.workers),
        shuffle_pending=coalesce(shuffle_pending, settings.shuffle_pending),
        tenant_ids=coalesce(tenants, settings.tenants),
        business_key_alike=coalesce(business_key_alike, settings.business_key_alike),
        camunda_url=coalesce(camunda_url, settings.camunda_url),
        camunda_username=coalesce(camunda_username, settings.camunda_username),
        camunda_password=coalesce(camunda_password, settings.camunda_password),
        camunda_timeout=coalesce(camunda_timeout, settings.camunda_timeout),
        camunda_poll_interval=coalesce(
            camunda_poll_interval, settings.camunda_poll_interval
        ),
    ).run()
