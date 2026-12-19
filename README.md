# CyberChef API MCP Server

This model context protocol (MCP) server interfaces with the [CyberChef Server](https://github.com/gchq/CyberChef-server) API. Allowing you to use any LLM/MCP client of your choosing to utilise the tools and resources within CyberChef.

🧰 Available Tools and Resources
---
- `search_operations`: __tool__ - find CyberChef operations by name or description, or list the categories
- `get_operation_details`: __tool__ - get an operation's description and each argument's name, type, default and options, so recipes can be built without guessing
- `bake_recipe`: __tool__ - bake (execute) a recipe (a list of operations) in order to derive an outcome from the input data, with arguments given by name or by position
- `batch_bake_recipe`: __tool__ - bake (execute) a recipe (a list of operations) in order to derive an outcome from a batch of input data
- `perform_magic_operation`: __tool__ - perform CyberChef's magic operation which is designed to automatically detect how your data is encoded and which operations can be used to decode it
- `get_cyberchef_operations_categories`: __resource__ - gets the Cyber Chef categories for additional context / selection of the correct operations
- `get_cyberchef_operation_by_category`: __resource__ - gets list of Cyber Chef operations for a selected category

Recipe arguments can be given by name, e.g. `{"op": "To Hex", "args": {"Delimiter": "Colon"}}`, and arguments that take a format as well as a value, such as keys, are given as `{"option": "UTF8", "string": "my key"}`. Binary output is returned base64 encoded, and long output is truncated with a note on how to see the rest.

🍳 CyberChef API
---
The server needs a running [CyberChef Server](https://github.com/gchq/CyberChef-server) API. To run one locally, pinned to the version this server is tested against

```bash
docker build -f docker/cyberchef-server.Dockerfile -t cyberchef-server docker
docker run --rm -d -p 3000:3000 cyberchef-server
```

📝 Usage
---
Start the server using the default stdio transport and specifying an environment variable pointing to a CyberChef API, straight from GitHub with [uv](https://docs.astral.sh/uv/)

```bash
CYBERCHEF_API_URL="http://localhost:3000" uvx --from git+https://github.com/slouchd/cyberchef-api-mcp-server cyberchef-api-mcp-server
```

Or from a clone of this repository

```bash
CYBERCHEF_API_URL="http://localhost:3000" uv run cyberchef-api-mcp-server
```

To serve MCP over HTTP instead, at `http://127.0.0.1:8000/mcp`, add `--transport streamable-http` (and `--host`/`--port` to change where). The HTTP endpoint has no authentication, so only expose it where you trust everyone who can reach it.

⚙️ Configuration
---
| Environment variable | Default | Description |
| --- | --- | --- |
| `CYBERCHEF_API_URL` | `http://localhost:3000` | Base URL of the CyberChef API, a path prefix is fine |
| `CYBERCHEF_API_TIMEOUT` | `60` | Seconds to wait for the CyberChef API, intensive magic operations can take a while |
| `CYBERCHEF_MAX_OUTPUT_CHARS` | `20000` | Longest output to return, longer output is truncated so it does not flood the model's context |
| `CYBERCHEF_BATCH_CONCURRENCY` | `4` | Most batch items baked at once |

📚 Client Configuration
---
Claude Code

```bash
claude mcp add cyberchef -e CYBERCHEF_API_URL=http://localhost:3000 -- uvx --from git+https://github.com/slouchd/cyberchef-api-mcp-server cyberchef-api-mcp-server
```

Claude Desktop, and other clients that use the same `mcpServers` configuration

```json
{
  "mcpServers": {
    "CyberChef API MCP Server": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/slouchd/cyberchef-api-mcp-server",
        "cyberchef-api-mcp-server"
      ],
      "env": {
        "CYBERCHEF_API_URL": "http://localhost:3000"
      }
    }
  }
}
```

To run a clone instead, use `"command": "uv"` with `"args": ["--directory", "/absolute/path/to/cyberchef-api-mcp-server", "run", "cyberchef-api-mcp-server"]`.

🐳 Docker
---
Build the image, then have your client run it over stdio. Inside a container `localhost` is the container itself, so point it at a CyberChef API on your machine with `host.docker.internal`

```bash
docker build -t cyberchef-api-mcp-server .
docker run -i --rm -e CYBERCHEF_API_URL=http://host.docker.internal:3000 cyberchef-api-mcp-server
```

Or run the server over HTTP alongside its own CyberChef API, at `http://localhost:8000/mcp`

```bash
docker compose up -d
claude mcp add --transport http cyberchef http://localhost:8000/mcp
```

🧑‍💻Usage (Development)
---
Start the server and test it with the [MCP inspector](https://github.com/modelcontextprotocol/inspector)

```bash
npx @modelcontextprotocol/inspector uv run cyberchef-api-mcp-server
```

🧪 Testing
---
Unit tests need no network or CyberChef API

```bash
uv run pytest
```

Integration tests run against a live CyberChef API, started as shown under CyberChef API above, which pins the CyberChef-server commit and CyberChef version that CI uses

```bash
uv run pytest -m integration
```

🔄 Updating the operations snapshot
---
Operation details come from a snapshot of CyberChef's operations, which leaves out the operations the CyberChef API cannot run. CI's weekly run fails its CyberChef release check when a newer CyberChef is released. To update the snapshot, regenerate it and set `CYBERCHEF_VERSION` in `docker/cyberchef-server.Dockerfile` to the same version (a unit test checks they match), then run the integration tests, which bake every operation against a live API

```bash
uv run python scripts/update_operations.py <cyberchef-version>
```

⚠️ Known CyberChef Server issues
---
These are in CyberChef Server or CyberChef itself, the server works around them
- The `/batch/bake` endpoint fails for every input, and an input whose operation throws crashes the CyberChef Server process, so `batch_bake_recipe` bakes each input through `/bake`
- `Argon2` and `Argon2 compare` crash the CyberChef Server process, so they are refused
- The API looks operations up by their class names, so a few only work by those names (handled for you), and asking for `PEM to JWK` runs `JWK to PEM`, so it is refused
- Errors that are not CyberChef's own validation errors come back as a bare `500 Internal Server Error`, usually because the input does not suit an operation

🔍 Demo
---
Using the MCP server in this example use case, the following prerequisites apply: 
- You must have Claude desktop installed
- Have a running CyberChef API instance or one you are able to use

Here is a basic prompt being solved using the MCP server tools:
<img width="1511" src="https://github.com/user-attachments/assets/657f52b3-43eb-4c3b-94f1-289fc12817b2" />

🙇 References
---
- [CyberChef](https://github.com/gchq/CyberChef)
- [CyberChef Server](https://github.com/gchq/CyberChef-server)
- [Model Context Protocol](https://github.com/modelcontextprotocol)
- [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)

🪪 License
---
MIT License
