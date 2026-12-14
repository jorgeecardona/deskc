---
title: "Add a help tool to the MCP so an agent can read the docs"
status: done
area: core
filed: 2026-12-13
scope: S
verify: test
---

An agent that uses deskc through the MCP cannot learn what deskc can do. The tool list has no help
tool, and the server `instructions` text does not mention spaces or `deskc.toml`.

## Observed (2026-12-13)

Jorge asked for notebook support in deskc. It already exists since 0.1.71
(`include = "*.ipynb"` in a space of `deskc.toml`). Neither the agent nor Jorge knew, because the only
place that says so is `README.md` and `CHANGELOG.md`, and an agent that works through the MCP does
not read those.

## Done

A tool `help(topic: str | None = None)` in `src/deskc/mcp_server.py`.

- With no topic, it returns the list of topics, one line each.
- With a topic, it returns the text of that topic.
- With an unknown topic, it returns an error that lists the valid topics.

The topics include at least: documents, options, spaces (notebooks, PDF files, tables), math,
react, tables, slides, feedback.

The text comes from `README.md` and `docs/`, not from a second copy. Split the file by heading, so a
change to the docs changes the tool and the two cannot drift.

Verified by a test that calls the tool through the MCP `tools/call` path, and checks that:

1. The list of topics is not empty.
2. The `spaces` topic mentions `*.ipynb`.
3. An unknown topic returns an error that lists the valid topics.
4. Every topic named in the list returns text.

## Open questions

- The `README.md` ships in the PyPI package as the package description, but the file itself may not
  be inside the installed wheel. Check that the tool can read the docs after `pip install deskc`.
  If it cannot, include the docs in the wheel.
- Add one line to the server `instructions` that tells the agent to call `help` first.

## Deliberately NOT doing

- No search over the docs. A topic list is enough for the size of the docs.
- No second copy of the docs as a Python string.

## Result (2026-12-14)

Done: `src/deskc/help.py` and the `help` tool in `src/deskc/mcp_server.py`. Tests are in
`tests/test_help.py` (they call the tool over the MCP `tools/call` path).

- The only copy of the docs is `README.md` (`docs/index.md` pulls it in). A topic is a heading of
  the README and its sections below. `TOPICS` in `help.py` maps a topic name to a heading, and a
  test fails if a heading is renamed in the README.
- The Math paragraph was a bullet under Documents. It is now the section `### Math`, so it has a
  topic of its own.
- Open question 1: the wheel did not carry the README. `pyproject.toml` now force-includes it as
  `deskc/README.md`. Checked: a wheel built here, installed in a new virtualenv, lists the topics
  and `spaces` mentions `*.ipynb`. In a repository checkout the tool reads `README.md` at the root.
- Open question 2: the server `instructions` start with a line that tells the agent to call `help`
  first and names `spaces`.
