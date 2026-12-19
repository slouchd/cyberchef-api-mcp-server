# Changelog

## Unreleased

### Fixed
- A number given for an argument chosen from a list, e.g. SHA2's `{"Size": 256}`, silently gave wrong output because
  CyberChef compares those options as strings (SHA2 ran SHA-256 with SHA-512's 160 rounds). Numbers now become the
  matching option, and a number that matches no option is refused with the valid options.

## 0.2.0

### Added
- `search_operations` and `get_operation_details` tools, backed by a vendored snapshot of CyberChef's operations
  (`scripts/update_operations.py`) with each argument's type, default, options and formats.
- Recipe arguments by name, matched ignoring case and spacing, by camelCase or by a unique prefix.
- Close-name suggestions when CyberChef cannot find an operation.
- `perform_magic_operation` returns a summary of the top results (`max_results`) instead of the raw response, which
  could run to hundreds of kilobytes.
- Output is capped at `CYBERCHEF_MAX_OUTPUT_CHARS`, HTML output is returned as text.
- `--transport streamable-http` with `--host` and `--port`, a `compose.yaml` that runs it with its own CyberChef API.
- `CYBERCHEF_API_TIMEOUT`, `CYBERCHEF_MAX_OUTPUT_CHARS` and `CYBERCHEF_BATCH_CONCURRENCY` settings.
- CI: lint, unit tests, and integration tests against a pinned and the latest CyberChef, including baking every
  operation in the snapshot. A weekly check fails when a newer CyberChef is released, and Dependabot keeps GitHub
  Actions and Python dependencies up to date.

### Changed
- Requires the MCP Python SDK 2.x (`FastMCP` became `MCPServer`). The old unbounded `mcp>=1.6.0` let unlocked installs
  pull 2.x, where the server failed to start.
- Tools are async and share one HTTP client. Batch items are baked concurrently.
- Operation lists come from the snapshot rather than fetching `Categories.json` from CyberChef's GitHub master on every
  request.
- The Docker image runs as a non-root user and takes command line arguments.

### Fixed
- Magic's intensive mode, extensive language support and crib were ignored, CyberChef did not recognise their names.
- CyberChef's error messages reach the model instead of a bare HTTP status, and connection failures and timeouts are
  tool errors.
- Binary output no longer raises `UnicodeDecodeError` or comes back empty, it is returned base64 encoded.
- `batch_bake_recipe` works, CyberChef Server's batch endpoint fails every item and can crash the server.
- Operations whose API names differ from their shown names (e.g. `Pseudo-Random Prime Generator`) work, and operations
  the API cannot run, or that crash it, are refused with a reason.
- Empty input is refused with guidance instead of an unexplained error.
- The server reports its version to clients, it was empty.
