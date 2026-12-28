import asyncio
import io
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from lgx_route_agent import cli
from lgx_route_agent.agent import describe, map_link, parse_trip
from lgx_route_agent.transport import PlanningError
from lgx_route_agent.types import SearchEvent, Trace


def example(name="station"):
    path = Path(__file__).parents[1] / "examples" / f"{name}.json"
    return Trace.model_validate_json(path.read_bytes())


def test_report_uses_aliases_without_editing_the_trace():
    trace = example()
    raw = trace.model_dump_json()
    assert describe(trace, english=True) == (
        "South Station → Art Museum. 1,440 m, 0 steps. Avoiding 36 steps adds 300 m."
    )
    assert describe(trace).startswith("南站 → 美术馆")
    assert trace.model_dump_json() == raw


def test_choice_in_link_is_an_id_and_never_the_query():
    trace = example("parks")
    link = urlsplit(map_link(trace, english=True))
    assert link.scheme == "https" and link.netloc == "github-qixi.github.io"
    assert link.path == "/lgx-route-studio/" and link.query == "lang=en"
    assert link.fragment == "from=willow&to=museum&mode=free"
    assert "公园" not in link.geturl()
    assert not urlsplit(map_link(trace)).query


def test_repeated_closures_and_optional_stop_are_preserved():
    trace = example()
    trace.request.via = "garden"
    trace.request.closed = ["willow-bridge", "stone-bridge"]
    trace.request.step_free = False
    params = parse_qs(urlsplit(map_link(trace)).fragment)
    assert params == {
        "from": ["station"],
        "to": ["museum"],
        "mode": ["short"],
        "via": ["garden"],
        "closed": ["stone-bridge", "willow-bridge"],
    }


def test_custom_network_does_not_get_aliased_or_linked():
    intent = parse_trip("The Park to park", qichuan=False)
    assert (intent.origin, intent.destination) == ("The Park", "park")
    trace = example()
    trace.network = "campus"
    with pytest.raises(PlanningError, match="栖川"):
        map_link(trace)
    args = cli.parser().parse_args(["park to garden", "--network=campus.json", "--map-link"])
    with pytest.raises(PlanningError, match="自定义"):
        asyncio.run(cli.execute(args))


def test_english_park_choice_is_asked_on_stderr(monkeypatch, capsys):
    event = example("parks").events[0]
    assert isinstance(event, SearchEvent)
    monkeypatch.setattr("sys.stdin", io.StringIO("willow\n"))
    assert (
        cli.prompt_place("起点「公园」", tuple(event.result.places), english=True) == "willow"
    )
    output = capsys.readouterr()
    assert not output.out
    assert (
        "Willow Park" in output.err
        and "River Park" in output.err
        and "your start" in output.err
    )


def test_json_and_link_are_separate_stream_formats():
    with pytest.raises(SystemExit):
        cli.parser().parse_args(["南站到书店", "--map-link", "--json"])


def test_json_fields_do_not_localize():
    trace = example()
    assert (
        json.loads(trace.model_dump_json(by_alias=True))["events"][0]["result"]["places"][0][
            "name"
        ]
        == "南站"
    )
