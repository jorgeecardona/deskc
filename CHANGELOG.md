# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.9]

- A restarted board keeps its port. It used to move to the next port when the old one was still
  in TIME_WAIT.

## [0.1.8]

- A board that is older than the installed deskc is restarted by the agent's next tool call, so an
  update reaches a board that kept running. A newer board is left alone.

## [0.1.7]

- The page shows where the agent is: a cursor with its last action on the card it worked on, an
  outline on that card, and a chip in the header. A page that opens later sees it too.
- New agent tool `point_at`: the agent shows which card it is looking at before it changes it.
- New contents list on the left: designs with their options, and documents. Click one to jump
  to it. The Contents button hides it.

## [0.1.6]

- The board is its own background process. It keeps running when an agent exits, and the agent's
  tools start it again if it stopped.
- One port per project folder, the same every time. State and logs are in
  `~/.local/state/deskc/`.
- New `deskc open` (start the board and open it) and `deskc stop`. `list_artifacts` returns the
  board address.

## [0.1.5]

- Install no longer pulls the `mcp` package and its web stack (starlette, uvicorn, httpx,
  pydantic and about 40 more). The MCP server is now plain Python. deskc needs only `pyyaml` and
  `markdown`.

## [0.1.4]

- A card with no saved position now goes to the nearest free spot, so a new document or option
  never lands on top of another card.

## [0.1.3]

- `deskc install` adds deskc to `.mcp.json` and keeps the other servers.

## [0.1.2]

- `deskc serve` and `deskc mcp` log to stderr: where the board is, pages that join and leave, file
  changes, choices, moves, failed requests, and each agent tool call.

## [0.1.1]

- `deskc mcp` also starts the board (one command). `--port` and `--no-board` change it.
- README: install the MCP server with `claude mcp add --scope project deskc -- uvx deskc mcp`.

## [0.1.0]

- Initial release.
