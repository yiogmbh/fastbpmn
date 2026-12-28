import re
from pathlib import Path

import pytest

import squirrel
from fastbpmn import FastBPMN
from fastbpmn.aetpi.servers.camunda7.server import Camunda7Server


@pytest.fixture()
def servers(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[Camunda7Server]:
    """Collects the servers that would have been started."""
    started: list[Camunda7Server] = []
    monkeypatch.setattr(Camunda7Server, "run", lambda self: started.append(self))
    # settings are read from the environment and from .env in the current directory
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NAME", raising=False)
    monkeypatch.setenv("CAMUNDA_URL", "http://localhost:8080/engine-rest")
    return started


def test_run_without_name_uses_app_name(servers: list[Camunda7Server]):
    squirrel.run(FastBPMN(name="Bob"))

    assert re.fullmatch(r"Bob-[0-9a-f]{8}", servers[0].name)


def test_run_without_name_is_unique_per_instance(servers: list[Camunda7Server]):
    app = FastBPMN(name="Bob")

    squirrel.run(app)
    squirrel.run(app)

    assert servers[0].name != servers[1].name


def test_run_without_any_name(servers: list[Camunda7Server]):
    async def app(scope, receive, send): ...

    squirrel.run(app)

    assert re.fullmatch(r"squirrel-[0-9a-f]{8}", servers[0].name)


def test_run_with_empty_name(
    servers: list[Camunda7Server], monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("NAME", "")

    squirrel.run(FastBPMN(name="Bob"))

    assert servers[0].name.startswith("Bob-")


def test_run_uses_name_from_environment(
    servers: list[Camunda7Server], monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("NAME", "from-env")

    squirrel.run(FastBPMN(name="Bob"))

    assert servers[0].name == "from-env"


def test_run_prefers_name_argument(
    servers: list[Camunda7Server], monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("NAME", "from-env")

    squirrel.run(FastBPMN(name="Bob"), flavour="camunda7", name="argument")

    assert servers[0].name == "argument"
