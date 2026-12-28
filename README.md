# lgx-route-agent

一个用 Python 写的步行路线 Agent。它先查清地名，再通过 MCP 分别计算最短路线与无台阶路线，核对约束后给出结果。默认模式离线运行，也可以显式启用模型工具调用。

[在线查看示例](https://github-qixi.github.io/lgx-route-studio/) · [示例调用记录](examples/station.json) · [Go 工具服务](https://github.com/GitHub-qixi/lgx-route-mcp) · [English](README.en.md)

> 从南站到美术馆，避开台阶
>
> 南站 → 美术馆，1,440 米，0 级台阶。避开 36 级台阶需多走 300 米。

演示城市栖川及路段数据均为虚构，只用于测试工具调用。无台阶仅表示路网中标记的台阶数为零。

## 跑一次

准备好 Python 3.11+ 和 [uv](https://docs.astral.sh/uv/)。在 Windows x64 上，解压 [Go 服务便携包](https://github.com/GitHub-qixi/lgx-route-mcp/releases/tag/v0.2.1) 后，在该目录打开 PowerShell。下面的命令会输出一条[从柳堤公园到美术馆的路线](https://github-qixi.github.io/lgx-route-studio/#from=willow&to=museum&mode=free)，全程 755 米。

```powershell
$env:LGX_ROUTE_MCP = (Resolve-Path .\lgx-route-mcp.exe).Path
$wheel = 'https://github.com/GitHub-qixi/lgx-route-agent/releases/download/v0.3.0/lgx_route_agent-0.3.0-py3-none-any.whl'
uvx --from $wheel lgx-route-agent "公园到美术馆，避开台阶" --choose willow --map-link
```

也可用 Go 1.26+ 从源码安装。克隆本仓库后，在根目录执行以下命令。

```sh
go install github.com/GitHub-qixi/lgx-route-mcp@v0.2.1
uv sync --frozen
uv run lgx-route-agent "从南站到美术馆，避开台阶" --output walk.json
```

如果 Go 的安装目录不在 PATH 中，用 `--server` 或环境变量 `LGX_ROUTE_MCP` 指定程序路径。打开[栖川步行地图](https://github-qixi.github.io/lgx-route-studio/)，在「调用记录」中导入 `walk.json`，可以逐步查看每次实际调用的参数与结果。

```sh
uv run lgx-route-agent "南站到美术馆，途经图书馆，避开台阶"
uv run lgx-route-agent --from station --to museum --step-free --closed sun-bridge
uv run lgx-route-agent --from station --to deck --step-free --json
```

第三个例子没有无台阶路线，进程返回 `2`。程序不会用含台阶的路线替代用户要求。正常找到路线返回 `0`，输入错误或调用失败返回 `1`。

## 把这次规划带到地图上

```sh
uv run lgx-route-agent "Park to Museum, step-free" --choose willow --lang en --map-link
```

输出[一条英文地图链接](https://github-qixi.github.io/lgx-route-studio/?lang=en#from=willow&to=museum&mode=free)。`--map-link` 只打印已确认的地点 ID、路线偏好、封路条件和可选的语言标记，不发送请求给地图站点。打开链接时网页会重新算路。要核对原始调用，请用 `--output` 保存并导入 JSON。

`--lang en` 会切换报告、交互选项和地图链接的语言，原始记录保持不变。自定义路网不生成公共地图链接。

## 同样是「公园」，从哪一岸出发？

从柳堤公园到美术馆是 755 米，从滨江公园出发只需 680 米。单独输入“公园”会匹配两处。默认模式停下并列出候选，`-i` 允许在终端按序号或地点 ID 确认。

```sh
uv run lgx-route-agent "从公园到美术馆，避开台阶" -i
uv run lgx-route-agent "从公园到美术馆，避开台阶" --choose willow --json
uv run lgx-route-agent "公园到公园，避开台阶" --choose willow --choose park
```

英文自由输入中的 `park` 和 `the park` 也会追问。结构化参数 `--from park` 直接指定滨江公园。自定义路网使用自己的地名，不套用栖川的公园规则。

脚本用 `--choose` 传入已确认的选择。只为有歧义的地名传值，顺序是起点、终点、途经点。[示例记录](examples/parks.json)保留初次查找和再次核对所选 ID 的结果。选择列表以外的地点会报错。交互提示写到标准错误流，方便单独处理 JSON。这两种确认方式用于离线模式。

## 规划过程

| 阶段 | 具体行为 |
| --- | --- |
| 解析 | 默认接受「从 A 到 B，途经 C，避开台阶」等有限句式。更复杂的输入可用结构化参数或可选模型模式。 |
| 查找 | `search_places` 把名称和别名解析为 ID。输入“公园”会提示选择柳堤公园或滨江公园。 |
| 计算 | `plan_route` 在相同起点、终点、途经点和封闭路段下执行两次，只改变 `stepFree`。 |
| 校验 | 校验网络版本、端点、途经点、禁用路段、台阶和距离关系。最终数字直接读取工具结果。 |
| 回放 | `--json` 将 JSON 写到标准输出，`--output` 只写入新文件。记录包含地名和调用参数，分享前请检查。 |

[类型和校验规则](src/lgx_route_agent/types.py) · [规划流程](src/lgx_route_agent/agent.py) · [MCP 连接](src/lgx_route_agent/transport.py)

## 可选模型模式

仅传入 `--model` 时才请求兼容 Chat Completions 且支持工具调用的服务。设置 `OPENAI_API_KEY`，如有需要用 `OPENAI_BASE_URL` 指定你信任的服务根地址（含版本路径）。本机 HTTP 服务可不提供密钥。启用后，服务会收到问题和匹配的地名，可能产生费用。

```sh
uv run lgx-route-agent "我推着婴儿车，想从火车站去市美术馆" --model YOUR_MODEL --step-free
```

[模型循环](src/lgx_route_agent/model.py)只开放查找和路线比较，最多 6 轮、8 个模型工具请求。明确的 `--step-free` 和 `--closed` 约束由本地代码保留。每轮会先验证整批参数，避免先执行部分请求才发现后续工具无效。对能用本地句式解析的请求，Agent 会重新查找原文地名，核对模型提交的起点、终点和途经点。出现重名、擅自换点或增删途经点时，停止规划。超出本地句式的自由表达仍依赖模型理解，请核对返回的地点。

## 回归测试

```sh
uv run pytest -q
uv run ruff check .
uv run mypy
uv run python evals/run.py
uv run python evals/model_loop.py
```

单元测试以[实际记录](examples/station.json)和模拟模型响应验证工具循环，无需密钥。[24 个回归案例](evals/walks.json)复用一条真实 MCP 连接，检查中英文输入、别名、绕行、返程、零距离、断路、多次确认和错误处理。

[模型工具循环的 7 个案例](evals/model_loop.py)用固定响应模拟模型，查地点和算路都通过真实 Go 服务完成。比如模型直接把 `Park` 猜成滨江公园，程序只发出一次地点查找，随后要求确认，算路调用数为零。这些案例验证程序的处理逻辑，无法衡量某款模型的理解准确率。

## 许可

原创代码使用 [Apache-2.0](LICENSE)。客户端基于[官方 MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)，示例输出来自同系列的 [lgx-route-mcp](https://github.com/GitHub-qixi/lgx-route-mcp)。
