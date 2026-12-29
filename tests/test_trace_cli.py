"""The terminal view and JSON use the same recorded MCP events."""

import json
from pathlib import Path

from lgx_route_agent import cli
from lgx_route_agent.types import SearchEvent, Trace


def sample() -> Trace:
    path = Path(__file__).parents[1] / "examples/parks.json"
    return Trace.model_validate_json(path.read_bytes())


def test_trace_preserves_order_and_data():
    trace = sample()
    raw = trace.model_dump_json()
    lines = cli.trace_lines(trace)
    assert len(lines) == 5
    assert "公园 → 柳堤公园、滨江公园" in lines[0]
    assert "willow → 柳堤公园" in lines[1]
    assert "最短路线 → 755 米 · 0 级台阶" in lines[3]
    assert "避开台阶 → 755 米 · 0 级台阶" in lines[4]
    assert "step-free → 755 m · 0 steps" in cli.trace_lines(trace, english=True)[-1]
    assert trace.model_dump_json() == raw


def test_trace_marks_unreachable_and_never_injects_extra_lines():
    trace = sample()
    event = trace.events[0]
    assert isinstance(event, SearchEvent)
    event.arguments.query = "a\nb\x1b"
    event.result.places *= 3
    trace.events[-1].result.found = False
    lines = cli.trace_lines(trace)
    assert "不可达" in lines[-1] and "0 米" not in lines[-1]
    assert "(+3)" in lines[0] and "\n" not in lines[0] and "\x1b" not in lines[0]


def test_trace_does_not_pollute_pipes(monkeypatch, capsys, tmp_path):
    async def fake_run(args):
        return sample()

    monkeypatch.setattr(cli, "execute", fake_run)
    target = tmp_path / "walk.json"
    for flag in ("--json", "--map-link"):
        argv = ["route", "park to museum", "--lang", "en", "--trace", flag]
        if flag == "--json":
            argv += ["--output", str(target)]
        monkeypatch.setattr("sys.argv", argv)
        assert cli.main() == 0
        stream = capsys.readouterr()
        assert stream.err.count("search_places") == 3
        assert stream.err.count("plan_route") == 2
        if flag == "--json":
            assert stream.out == target.read_text(encoding="utf-8")
            assert len(json.loads(stream.out)["events"]) == 5
        else:
            assert stream.out.strip().startswith("https://")
            assert len(stream.out.splitlines()) == 1
