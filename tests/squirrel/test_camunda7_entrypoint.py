import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

import squirrel
from fastbpmn import FastBPMN
from fastbpmn.aetpi.servers.camunda7.server import Camunda7Server
from squirrel.app import app as cli
from squirrel.flavours.camunda7.settings import Camunda7SquirrelSettings


@pytest.fixture()
def servers(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[Camunda7Server]:
    """Collects the servers that would have been started."""
    started: list[Camunda7Server] = []
    monkeypatch.setattr(Camunda7Server, "run", lambda self: started.append(self))
    # settings are read from the environment and from .env in the current directory
    monkeypatch.chdir(tmp_path)
    for variable in (
        "NAME",
        "WORKERS",
        "SHUFFLE_PENDING",
        "SQUIRREL_WORKERS",
        "CAMUNDA_SHUFFLE_PENDING",
    ):
        monkeypatch.delenv(variable, raising=False)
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


def test_run_uses_default_workers_and_shuffle(servers: list[Camunda7Server]):
    squirrel.run(FastBPMN())

    assert servers[0].parallelism == 10
    assert servers[0].shuffle_pending is True


def test_run_uses_workers_and_shuffle_from_environment(
    servers: list[Camunda7Server], monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("WORKERS", "3")
    monkeypatch.setenv("SHUFFLE_PENDING", "false")

    squirrel.run(FastBPMN())

    assert servers[0].parallelism == 3
    assert servers[0].shuffle_pending is False


def test_run_prefers_workers_and_shuffle_arguments(
    servers: list[Camunda7Server], monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("WORKERS", "3")
    monkeypatch.setenv("SHUFFLE_PENDING", "false")

    squirrel.run(FastBPMN(), flavour="camunda7", workers=10, shuffle_pending=True)

    assert servers[0].parallelism == 10
    assert servers[0].shuffle_pending is True


def test_run_prefers_explicit_settings_equal_to_defaults(
    servers: list[Camunda7Server], monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("WORKERS", "3")
    monkeypatch.setenv("SHUFFLE_PENDING", "false")

    squirrel.run(
        FastBPMN(), settings=Camunda7SquirrelSettings(workers=10, shuffle_pending=True)
    )

    assert servers[0].parallelism == 10
    assert servers[0].shuffle_pending is True


@pytest.mark.parametrize(
    ("args", "env", "workers", "shuffle"),
    [
        ([], {}, 10, True),
        ([], {"WORKERS": "3", "SHUFFLE_PENDING": "false"}, 3, False),
        ([], {"WORKERS": "3", "SQUIRREL_WORKERS": "4"}, 4, True),
        (
            ["--workers", "5", "--shuffle-pending"],
            {"WORKERS": "3", "SHUFFLE_PENDING": "false"},
            5,
            True,
        ),
        (["--no-shuffle-pending"], {}, 10, False),
    ],
)
def test_cli_workers_and_shuffle(
    servers: list[Camunda7Server],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    args: list[str],
    env: dict[str, str],
    workers: int,
    shuffle: bool,
):
    (tmp_path / "cli_minion.py").write_text(
        "from fastbpmn import FastBPMN\n\nminion = FastBPMN()\n"
    )
    monkeypatch.syspath_prepend(tmp_path)

    result = CliRunner().invoke(
        cli, ["camunda7", *args, "cli_minion:minion"], env=env, catch_exceptions=False
    )

    assert result.exit_code == 0, result.output
    assert servers[0].parallelism == workers
    assert servers[0].shuffle_pending is shuffle


@pytest.mark.parametrize(
    ("env", "kwargs", "expected"),
    [
        ({}, {}, 1.0),
        ({"CAMUNDA_POLL_INTERVAL": "2"}, {}, 2.0),
        ({"CAMUNDA_POLL_INTERVAL": "2"}, {"camunda_poll_interval": 0.5}, 0.5),
    ],
)
def test_run_poll_interval(
    servers: list[Camunda7Server],
    monkeypatch: pytest.MonkeyPatch,
    env: dict[str, str],
    kwargs: dict[str, float],
    expected: float,
):
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    squirrel.run(FastBPMN(), flavour="camunda7", **kwargs)

    assert servers[0].producer.poll_interval == expected


def test_run_takes_poll_interval_from_settings(
    servers: list[Camunda7Server], monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("CAMUNDA_POLL_INTERVAL", "2")

    squirrel.run(FastBPMN(), settings=Camunda7SquirrelSettings())

    assert servers[0].producer.poll_interval == 2.0
