import asyncio
import io
import json
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from lgx_route_agent import cli
from lgx_route_agent.agent import Agent, parse_trip
from lgx_route_agent.transport import PlanningError


class ParkTools:
    def __init__(self):
        self.trace = json.loads(
            (Path(__file__).parents[1] / "examples" / "parks.json").read_text(encoding="utf-8")
        )
        self.remaining = self.trace["events"].copy()

    async def call(self, name, args):
        event = self.remaining.pop(0)
        assert (name, args) == (event["name"], event["arguments"])
        return event["result"]


def test_no_unattended_guess():
    tools = ParkTools()
    with pytest.raises(PlanningError, match="柳堤公园.*滨江公园"):
        asyncio.run(Agent(tools).compare(parse_trip("公园到美术馆"), []))
    assert len(tools.remaining) == 4


def test_reject_unoffered_choice_before_planning():
    tools = ParkTools()
    with pytest.raises(PlanningError, match="不在起点"):
        agent = Agent(tools, lambda *_: "museum")
        asyncio.run(agent.compare(parse_trip("公园到美术馆"), []))
    assert len(tools.remaining) == 4


def test_confirms_selected_id_on_same_map():
    tools = ParkTools()
    tools.remaining[1]["result"]["places"][0]["name"] = "另一个公园"
    with pytest.raises(PlanningError, match="已变化"):
        agent = Agent(tools, lambda *_: "willow")
        asyncio.run(agent.compare(parse_trip("公园到美术馆"), []))
    assert len(tools.remaining) == 3


@pytest.fixture()
def offline(monkeypatch):
    tools = ParkTools()

    @asynccontextmanager
    async def connect(*_):
        yield tools

    monkeypatch.setattr(cli, "connect", connect)
    return tools


@pytest.mark.parametrize(
    "args,answer",
    [(["-i"], "3\n1\n"), (["--interactive"], "willow\n"), (["--choose", "willow"], "")],
)
def test_choices_keep_stdout_machine_readable(offline, monkeypatch, capsys, args, answer):
    monkeypatch.setattr("sys.stdin", io.StringIO(answer))
    opts = cli.parser().parse_args(["公园到美术馆，避开台阶", "--json", *args])
    trace = asyncio.run(cli.execute(opts))
    assert trace.model_dump(by_alias=True, exclude_none=True) == offline.trace
    assert not offline.remaining
    streams = capsys.readouterr()
    assert streams.out == ""
    assert ("柳堤公园" in streams.err) == bool(answer)


@pytest.mark.parametrize("answer", ["", "\n", "999\n3\n-1\n"])
def test_cancel_before_planning(offline, monkeypatch, answer):
    monkeypatch.setattr("sys.stdin", io.StringIO(answer))
    opts = cli.parser().parse_args(["公园到美术馆", "-i"])
    with pytest.raises(PlanningError, match="取消|停止"):
        asyncio.run(cli.execute(opts))
    assert len(offline.remaining) == 4


def test_surplus_guess_rejected(offline):
    opts = cli.parser().parse_args(["公园到美术馆", "--choose=willow", "--choose=park"])
    with pytest.raises(PlanningError, match="多余"):
        asyncio.run(cli.execute(opts))


def test_model_and_offline_flags_are_distinct(offline):
    opts = cli.parser().parse_args(["公园到美术馆", "-i", "--model=any"])
    with pytest.raises(PlanningError, match="离线模式"):
        asyncio.run(cli.execute(opts))
    assert len(offline.remaining) == 5
