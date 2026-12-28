"""A valid route can still be the wrong answer. Test that before calling plan_route."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from lgx_route_agent.agent import Agent
from lgx_route_agent.model import plan_with_model
from lgx_route_agent.transport import PlanningError

FIXTURES = Path(__file__).parents[1] / "examples"


class PlacesOnly:
    """Replay actual places but make any premature planning request fail the test."""

    def __init__(self):
        self.calls = []
        self.places = {}
        for filename in ("station.json", "parks.json"):
            trace = json.loads((FIXTURES / filename).read_text(encoding="utf-8"))
            for event in trace["events"]:
                for p in event["result"].get("places", []):
                    self.places[p["id"]] = p

    async def call(self, name, args):
        assert name == "search_places", "the agent planned an unconfirmed trip"
        query = args["query"]
        self.calls.append(query)
        places = [
            p
            for p in self.places.values()
            if query in [p["name"], p["id"], *p.get("aliases", [])]
            or (query == "公园" and query in p["name"])
        ]
        return {"network": "qichuan-v1", "places": places}


def call(tool="compare_walks", identifier="c1", **args):
    return {
        "id": identifier,
        "type": "function",
        "function": {"name": tool, "arguments": json.dumps(args)},
    }


def run(monkeypatch, tools, calls, question="从南站到美术馆", reason="tool_calls"):
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:9000/v1")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    def model(request):
        assert "authorization" not in request.headers
        return httpx.Response(
            200, json={"choices": [{"finish_reason": reason, "message": {"tool_calls": calls}}]}
        )

    async def execute():
        async with httpx.AsyncClient(transport=httpx.MockTransport(model)) as client:
            return await plan_with_model(Agent(tools), question, "fixture", [], False, client)

    return asyncio.run(execute())


@pytest.mark.parametrize(
    "text,proposal,reason",
    [
        ("Park to Museum, step-free", {"origin": "park", "destination": "museum"}, "多个地点"),
        ("从公园到美术馆", {"origin": "willow", "destination": "museum"}, "多个地点"),
        ("南站到美术馆", {"origin": "museum", "destination": "station"}, "起点"),
        ("南站到美术馆", {"origin": "station", "destination": "willow"}, "终点"),
        ("南站到美术馆，途经图书馆", {"origin": "station", "destination": "museum"}, "遗漏"),
        (
            "南站到美术馆",
            {"origin": "station", "destination": "museum", "via": "willow"},
            "加入",
        ),
        ("不存在到美术馆", {"origin": "station", "destination": "museum"}, "无法核对"),
    ],
)
def test_reject_wrong_trip_before_planning(monkeypatch, text, proposal, reason):
    with pytest.raises(PlanningError, match=reason):
        run(monkeypatch, PlacesOnly(), [call(**proposal)], text)


@pytest.mark.parametrize(
    "calls,reason",
    [
        ([call("search_places", query="南站"), call("search_places", query="美术馆")], "重复"),
        ([call("search_places", query="南站"), call("other", "c2")], "未开放"),
        (
            [
                call(origin="station", destination="museum"),
                call("search_places", "c2", query="南站"),
            ],
            "最后",
        ),
        ([call("search_places", f"c{i}", query="南站") for i in range(9)], "上限"),
        ([], "未生成"),
    ],
)
def test_invalid_batch_dispatches_nothing(monkeypatch, calls, reason):
    tools = PlacesOnly()
    with pytest.raises(PlanningError, match=reason):
        run(monkeypatch, tools, calls)
    assert not tools.calls


@pytest.mark.parametrize("reason", ["length", "content_filter"])
def test_truncated_batch_dispatches_nothing(monkeypatch, reason):
    tools = PlacesOnly()
    with pytest.raises(PlanningError, match="不完整"):
        run(monkeypatch, tools, [call("search_places", query="南站")], reason=reason)
    assert not tools.calls


def test_validate_all_arguments_before_first_lookup(monkeypatch):
    tools = PlacesOnly()
    with pytest.raises(ValidationError):
        run(
            monkeypatch,
            tools,
            [call("search_places", query="南站"), call("search_places", "c2", query=None)],
        )
    assert not tools.calls
