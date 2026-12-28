import asyncio
import json
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from lgx_route_agent.agent import Agent, describe, parse_trip
from lgx_route_agent.model import plan_with_model
from lgx_route_agent.transport import PlanningError
from lgx_route_agent.types import Intent, Trace


def demo():
    return json.loads(
        (Path(__file__).parents[1] / "examples" / "station.json").read_text(encoding="utf-8")
    )


class Replay:
    def __init__(self):
        self.events = demo()["events"]

    async def call(self, name, args):
        event = self.events.pop(0)
        assert event["name"] == name
        assert event["arguments"] == args
        return event["result"]


def test_agent():
    tool = Replay()
    intent = parse_trip("从南站到美术馆，避开台阶")
    result = asyncio.run(Agent(tool).compare(intent, []))
    assert result.selected.meters == 1440
    assert "多走 300 米" in describe(result)
    assert result.model_dump(by_alias=True, exclude_none=True) == demo()
    assert not tool.events


@pytest.mark.parametrize(
    "text", ["", "走路", "南站到美术馆，闭馆了", "南站到美术馆，途经甲，经过乙"]
)
def test_reject_unsupported(text):
    with pytest.raises(PlanningError):
        parse_trip(text)


def test_waypoint():
    intent = parse_trip("南站 → 美术馆，途经花园，避开楼梯")
    assert intent == Intent(origin="南站", destination="美术馆", via="花园", step_free=True)


@pytest.mark.parametrize(
    "change",
    [
        lambda x: x["routes"]["stepFree"].update(stairs=2),
        lambda x: x["request"].update(closed=["south"]),
        lambda x: x["events"].pop(0),
        lambda x: x["events"].reverse(),
        lambda x: x["events"][1]["result"].update(network="different"),
        lambda x: x["events"][-1]["arguments"].update(stepFree=False),
        lambda x: x["routes"]["shortest"].update(found=False),
        lambda x: x["routes"]["shortest"].update(meters=-1),
        lambda x: x["routes"]["shortest"].update(meters="1140"),
        lambda x: x["routes"]["stepFree"]["stops"].pop(),
        lambda x: x.update(schemaVersion=2),
    ],
)
def test_reject_bad_traces(change):
    data = demo()
    change(data)
    with pytest.raises(ValidationError):
        Trace.model_validate(data)


@pytest.mark.parametrize(
    "key,value",
    [
        ("stairs", 1),
        ("network", "wrong"),
        ("stops", ["wrong", "garden", "park", "books", "museum"]),
    ],
)
def test_reject_tool_violation(key, value):
    tool = Replay()
    tool.events[-1]["result"][key] = value
    with pytest.raises(ValueError):
        asyncio.run(Agent(tool).compare(parse_trip("南站到美术馆，避开台阶"), []))


def reply(name, args):
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {
                                "id": "call1",
                                "type": "function",
                                "function": {"name": name, "arguments": json.dumps(args)},
                            }
                        ]
                    }
                }
            ]
        },
    )


def simulate(monkeypatch, handler):
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9000/v1")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await plan_with_model(
                Agent(Replay()), "从南站到美术馆，避开台阶", "example", [], False, client
            )

    return asyncio.run(run())


def test_tool_loop_preserves_explicit_constraint(monkeypatch):
    def handler(request):
        body = json.loads(request.content)
        assert "authorization" not in request.headers
        if body["messages"][-1]["role"] == "user":
            return reply("search_places", {"query": "南站"})
        assert json.loads(body["messages"][-1]["content"])[0]["id"] == "station"
        return reply(
            "compare_walks", {"origin": "station", "destination": "美术馆", "stepFree": False}
        )

    assert simulate(monkeypatch, handler).selected.stairs == 0


def test_unknown_tool(monkeypatch):
    with pytest.raises(PlanningError, match="未开放"):
        simulate(monkeypatch, lambda _: reply("unregistered", {}))


def test_repeated_lookup_stops(monkeypatch):
    with pytest.raises(PlanningError, match="调用上限"):
        simulate(monkeypatch, lambda _: reply("search_places", {"query": "南站"}))


def test_english_intent():
    intent = parse_trip("From south station to art museum, via bookshop, step-free")
    assert intent == Intent(
        origin="south station", destination="art museum", via="bookshop", step_free=True
    )


def test_ambiguous_location_stops_the_model(monkeypatch):
    class Ambiguous(Replay):
        async def call(self, name, args):
            return {
                "network": "qichuan-v1",
                "places": [
                    {"id": "park", "name": "滨江公园", "x": 604, "y": 501},
                    {"id": "willow", "name": "柳堤公园", "x": 365, "y": 135},
                ],
            }

    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9000/v1")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: reply("search_places", {"query": "公园"}))
        ) as client:
            return await plan_with_model(
                Agent(Ambiguous()), "从公园到南站", "example", [], False, client
            )

    with pytest.raises(PlanningError, match="多个地点"):
        asyncio.run(run())


def test_invalid_model_arguments_fail_closed(monkeypatch):
    with pytest.raises(ValidationError):
        simulate(
            monkeypatch,
            lambda _: reply(
                "compare_walks", {"origin": "南站", "destination": "美术馆", "stepFree": "no"}
            ),
        )
