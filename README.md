# lgx-route-agent

「从公园到美术馆，避开台阶。」栖川有两座公园，这个 Python Agent 会先问你从哪一座出发，再通过 MCP 算路。选柳堤公园走 **755 米**，选滨江公园走 **680 米**。

**[看五次工具调用](https://github-qixi.github.io/lgx-route-studio/#trace)** · [自己选公园](https://github-qixi.github.io/lgx-route-studio/#ask) · [安装与评测](docs/guide.md) · [English](README.en.md)

## 从一次确认到两条路线

默认在本地用规则解析，无需模型密钥。准备 Python 3.11+、[uv](https://docs.astral.sh/uv/) 和 Go 1.26+，在仓库根目录执行。确保 Go 的可执行目录在 PATH 中。

```sh
go install github.com/GitHub-qixi/lgx-route-mcp@v0.3.0
uv sync --frozen
uv run lgx-route-agent "公园到美术馆，避开台阶" --choose willow --trace
```

```text
 1  search_places  公园 → 柳堤公园、滨江公园
 2  search_places  willow → 柳堤公园
 3  search_places  美术馆 → 美术馆
 4  plan_route     最短路线 → 755 米 · 0 级台阶
 5  plan_route     避开台阶 → 755 米 · 0 级台阶
```

将 `--choose willow` 换成 `-i` 可交互选择。Windows 用户也可以[免编译运行](docs/guide.md#跑一次)。示例路网为虚构数据。

## 复查一次决策

- **看调用。** `--trace` 将过程写到标准错误流。`--json` 仍可单独重定向，[原始记录](examples/parks.json)包含每次请求和返回值。
- **看约束。** [校验代码](src/lgx_route_agent/types.py)检查起终点、途经点、封路和台阶。要求无台阶却无法到达时，退出码为 `2`。
- **看模型选错地点时会怎样。** 仅 `--model` 启用[可选模型](docs/guide.md#可选模型模式)。模型提出的路线会在本地核对。启用后问题和匹配地名会发给所选服务，可能产生费用。

[24 个路线案例](evals/walks.json)覆盖重名、绕行、断路和零距离。[7 个模型循环案例](evals/model_loop.py)使用固定模型回复和真实 Go 工具，检验程序如何处理错误提议。

## 许可

原创代码使用 [Apache-2.0](LICENSE)。客户端基于[官方 MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)，示例输出来自同系列的 [lgx-route-mcp](https://github.com/GitHub-qixi/lgx-route-mcp)。
