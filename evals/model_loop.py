"""Scripted Chat Completions replies + a real MCP subprocess. No model or key needed."""

import asyncio
import json
import os
from unittest.mock import patch

import httpx

from lgx_route_agent.agent import Agent
from lgx_route_agent.model import plan_with_model
from lgx_route_agent.transport import PlanningError, Tools, connect


def lookup(name: str):
    return "search_places", {"query": name}


def compare(origin: str, destination: str):
    return "compare_walks", {"origin": origin, "destination": destination, "stepFree": False}


def reply(batch):
    calls = [
        {
            "id": f"item-{idx}",
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
        }
        for idx, (name, args) in enumerate(batch)
    ]
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "finish_reason": "tool_calls",
                    "message": {"role": "assistant", "tool_calls": calls},
                }
            ]
        },
    )


class Observed:
    def __init__(self, tools: Tools):
        self.tools = tools
        self.calls = []

    async def call(self, name, args):
        self.calls.append((name, args))
        return await self.tools.call(name, args)


async def run_case(
    tools: Tools, question, turns, *, closed=(), force=False, meters=None, error=None, plans=2
):
    pending = list(turns)
    observed = Observed(tools)

    def respond(request: httpx.Request):
        assert request.url == "http://127.0.0.1:9000/v1/chat/completions"
        assert "authorization" not in request.headers
        body = json.loads(request.content)
        assert body["messages"][1] == {"role": "user", "content": question}
        assert [t["function"]["name"] for t in body["tools"]] == [
            "search_places",
            "compare_walks",
        ]
        if len(pending) != len(turns):
            results = [item for item in body["messages"] if item["role"] == "tool"]
            assert len(results) == 2
            assert [result["tool_call_id"] for result in results] == ["item-0", "item-1"]
            assert [json.loads(result["content"])[0]["id"] for result in results] == [
                "station",
                "museum",
            ]
        return reply(pending.pop(0))

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(respond), trust_env=False
    ) as client:
        try:
            trace = await plan_with_model(
                Agent(observed), question, "fixture", list(closed), force, client
            )
        except PlanningError as exc:
            if error is None or error not in str(exc):
                raise
            outcome = str(exc)
        else:
            assert error is None
            assert trace.request.step_free
            assert trace.request.closed == sorted(closed)
            assert (trace.selected.meters if trace.selected.found else None) == meters
            assert not trace.selected.stairs
            assert [event.name for event in trace.events] == [
                name for name, _ in observed.calls
            ]
            outcome = str(meters) + " m" if meters is not None else "unreachable"
    assert not pending
    route_calls = [args for name, args in observed.calls if name == "plan_route"]
    assert len(route_calls) == plans
    if plans:
        assert [args["stepFree"] for args in route_calls] == [False, True]
        assert all(args["closed"] == sorted(closed) for args in route_calls)
    print("PASS", question, "→", outcome, "· MCP calls", len(observed.calls))


async def main():
    # The transport above intercepts every model request, including malformed cases.
    async with connect(os.getenv("LGX_ROUTE_MCP", "lgx-route-mcp")) as tools:
        with patch.dict(
            os.environ, {"OPENAI_BASE_URL": "http://127.0.0.1:9000/v1", "OPENAI_API_KEY": ""}
        ):
            await run_case(
                tools,
                "从南站到美术馆，避开台阶",
                [
                    [lookup("南站"), lookup("美术馆")],
                    [compare("station", "museum")],
                ],
                closed=["sun-bridge"],
                meters=1465,
            )
            await run_case(
                tools,
                "我推着婴儿车，想从火车站去市美术馆",
                [
                    [lookup("火车站"), lookup("市美术馆")],
                    [compare("station", "museum")],
                ],
                meters=1440,
            )
            await run_case(tools, "南站到观景台", [[compare("station", "deck")]], force=True)
            await run_case(
                tools,
                "Park to Museum",
                [[compare("park", "museum")]],
                error="多个地点",
                plans=0,
            )
            await run_case(
                tools, "南站到美术馆", [[compare("station", "garden")]], error="终点", plans=0
            )
            await run_case(
                tools,
                "南站到美术馆，途经图书馆",
                [[compare("station", "museum")]],
                error="遗漏",
                plans=0,
            )
            await run_case(
                tools,
                "南站到美术馆",
                [[lookup("南站"), ("unlisted", {})]],
                error="未开放",
                plans=0,
            )
    print("7/7 · scripted model replies, real MCP tools")


if __name__ == "__main__":
    asyncio.run(main())
