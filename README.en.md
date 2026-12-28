# lgx-route-agent

A Python agent that resolves place names over MCP, compares two route policies and checks the results before reporting distances. The default parser works offline. The optional model loop is explicit.

[View the map](https://github-qixi.github.io/lgx-route-studio/) · [Example trace](examples/station.json) · [中文](README.md)

## Quick start

Install Go 1.26+, Python 3.11+ and [uv](https://docs.astral.sh/uv/). Run these commands from a clone of this repository.

```sh
go install github.com/GitHub-qixi/lgx-route-mcp@v0.2.0
uv sync --frozen
uv run lgx-route-agent "From south station to art museum, step-free" --output walk.json
uv run lgx-route-agent --from station --to museum --closed sun-bridge --step-free --json
```

If the Go binary directory isn't on PATH, pass `--server` with the executable path or set `LGX_ROUTE_MCP`. The CLI supports a limited English and Chinese query grammar. Text reports use Chinese. JSON output uses canonical IDs and numeric fields.

The example city is fictional. The usual route crosses 36 steps. Avoiding stairs changes the distance from 1,140 m to 1,440 m. Closing the southern bridge adds another 25 m. These are test cases, not real navigation instructions.

The CLI exits with `0` for a route, `2` if the selected policy is impossible, and `1` for planning or tool errors. Open **调用记录** in the map, then **导入记录** to inspect a trace. Review place names and tool arguments before sharing it.

## Clarifying a place

The Chinese query `公园` matches two parks on opposite banks. The agent stops before planning unless the caller confirms a candidate. The interactive flag `-i` prompts on stderr. To replay a confirmed choice, supply `--choose` once for each ambiguous field, in origin, destination and waypoint order.

```sh
uv run lgx-route-agent "公园 to art museum, step-free" -i
uv run lgx-route-agent "公园 to art museum, step-free" --choose willow --json
```

Both options are exclusive to offline mode. Each answer must match a candidate ID and a second lookup. See the [five-event trace](examples/parks.json).

## Model mode and evaluation

Only `--model YOUR_MODEL` enables the [bounded tool loop](src/lgx_route_agent/model.py). Provide `OPENAI_API_KEY` and optionally a trusted `OPENAI_BASE_URL`. The provider receives your question and matching place names. The client caps the loop at six turns and eight tool requests. Explicit flags keep step and closure constraints outside model control.

Run `uv run pytest -q` for offline tests. Run `uv run python evals/run.py` for the [regression suite](evals/walks.json) against a real Go MCP server. Neither requires a model.

Original code uses [Apache-2.0](LICENSE). See [NOTICE](NOTICE) for dependencies and data provenance.
