# lgx-route-agent

“Park to Museum, step-free.” Which park? The Python agent asks before routing. Willow Park is a 755 m walk from the museum. River Park is 680 m away. The sample city is fictional.

**[Replay five MCP calls](https://github-qixi.github.io/lgx-route-studio/?lang=en#trace)** · [Pick a park](https://github-qixi.github.io/lgx-route-studio/?lang=en#ask) · [Trace JSON](examples/parks.json) · [中文](README.md)

## Follow the tool calls

In a clone of this repository, use Python 3.11+, [uv](https://docs.astral.sh/uv/) and Go 1.26+. Put the Go binary directory on PATH. After setup, the default parser runs offline without a model key.

```sh
go install github.com/GitHub-qixi/lgx-route-mcp@v0.3.0
uv sync --frozen
uv run lgx-route-agent "Park to Museum, step-free" --choose willow --lang en --trace
```

The trace lists three lookups and two route queries. It goes to stderr so `--json` or `--map-link` still writes only the requested result to stdout. The recorded query may include Chinese search terms even in English mode.

<details>
<summary>Run on Windows without compiling Go</summary>

With Python 3.11+ and [uv](https://docs.astral.sh/uv/), you can try the published agent without cloning this repository. On Windows x64, extract the [Go server zip](https://github.com/GitHub-qixi/lgx-route-mcp/releases/tag/v0.3.0) and run the following commands in that folder. The result is a [755 m walk](https://github-qixi.github.io/lgx-route-studio/?lang=en#from=willow&to=museum&mode=free).

```powershell
$env:LGX_ROUTE_MCP = (Resolve-Path .\lgx-route-mcp.exe).Path
$wheel = 'https://github.com/GitHub-qixi/lgx-route-agent/releases/download/v0.4.0/lgx_route_agent-0.4.0-py3-none-any.whl'
uvx --from $wheel lgx-route-agent "Park to Museum, step-free" --choose willow --lang en --map-link
```

</details>

If the Go binary directory isn't on PATH, pass `--server` with the executable path or set `LGX_ROUTE_MCP`. The CLI supports a limited English and Chinese query grammar. Use `--lang en` for English reports, interactive prompts and map links. Help and most diagnostic messages are in Chinese. JSON output uses canonical IDs and numeric fields.

The CLI exits with `0` for a route, `2` if the selected policy is impossible, and `1` for planning or tool errors. Open **Trace** in the map, then **Import trace** to inspect a trace. Review place names and tool arguments before sharing it.

## Clarifying a place

In a free-text question, `park`, `the park` and `公园` match two parks on opposite banks. The agent stops before planning unless the caller confirms a candidate. The interactive flag `-i` prompts on stderr. To replay a confirmed choice, supply `--choose` once for each ambiguous field, in origin, destination and waypoint order.

```sh
uv run lgx-route-agent "Park to Art Museum, step-free" --lang en -i
uv run lgx-route-agent "Park to Art Museum, step-free" --lang en --choose willow --json
```

To print [the resolved walk](https://github-qixi.github.io/lgx-route-studio/?lang=en#from=willow&to=museum&mode=free) without opening a browser, replace `--json` with `--map-link`. The URL contains IDs, closures, mode and an optional language flag. Opening it recalculates the walk. To inspect the exact calls, import the JSON trace. Custom networks cannot generate public map links. A structured `--from park` still means River Park.

Both clarification options are exclusive to offline mode. Each answer must match a candidate ID and a second lookup. See the [five-event trace](examples/parks.json).

## Model mode and evaluation

Only `--model YOUR_MODEL` enables the [bounded tool loop](src/lgx_route_agent/model.py). Provide `OPENAI_API_KEY` and optionally a trusted `OPENAI_BASE_URL`. The provider receives your question and matching place names. The client caps the loop at six turns and eight tool requests. Explicit flags keep step and closure constraints outside model control.

Before dispatch, the agent validates each batch of tool calls. When the offline grammar recognizes the trip, the agent checks the proposed places against the original question over MCP. It stops on ambiguous names, changed endpoints or an added or missing stop. Free-form text outside the grammar still relies on model interpretation.

Run `uv run pytest -q` for offline tests. Run `uv run python evals/run.py` for the [regression suite](evals/walks.json) against a real Go MCP server. `uv run python evals/model_loop.py` checks seven more cases with scripted model replies and live MCP tools. All three commands work without a key. The scripted cases test the agent’s handling of proposed calls. They do not measure any model’s accuracy.

Original code uses [Apache-2.0](LICENSE). See [NOTICE](NOTICE) for dependencies and data provenance.
