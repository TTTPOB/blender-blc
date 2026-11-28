# blender-blc agent guide

`blc` is a pure CLI client for the socket of Blender's official Blender Lab MCP
add-on. Read `docs/adr/` before changing behaviour.

## Public repository

Never commit hostnames, user names, machine-specific paths, or other details of
a real deployment. Use `127.0.0.1`, instance names such as `gui` and `bg`, and
synthetic data in code, tests, skill files, docs, and commit messages.

## Decisions

- Record significant design decisions as ADRs in `docs/adr/`, named
  `YYYY-MM-DD-<slug>.md` with the title `# ADR YYYY-MM-DD：<decision>`, and add
  them to `docs/adr/README.md`. Write the ADR before the code it governs.
- Keep accepted ADRs as written. To change a decision, add a new ADR and mark
  the old one `状态：已被 [ADR ...](<file>) 取代。`.

## Development

```sh
uv sync
uv run pytest
uv build
```

- Runtime code uses the Python standard library only (`dependencies = []`).
- Tests use temp dirs and the loopback fake server in `tests/fake_blender.py`.
  Checks against a real Blender stay outside the test suite and the repository.
- Tests verify behaviour, not constants or literals. Mutation-check each new
  test once (break the implementation, see it fail, restore).
- Keep engineering proportional to realistic risk: no guards for impossible
  states, broad `try/except`, silent fallbacks, or defences against theoretical
  races or same-user processes. Don't validate replies from blc's own snippets.
- Commit atomic batches with short English conventional-commit messages. Don't
  push, create releases, or publish without being asked.
- Probe scripts and scratch output go to git-ignored `.scratch/` and are
  deleted when done.
- Library modules raise `blc.errors` exceptions; only `blc.output` prints.
- Blender-side code lives as text under `blc/snippets/` and is sent with
  `execute`; the client never imports `bpy`.
- The bundled skill in `blc/skills/blc/` ships in the wheel. Update it with any
  change to command behaviour or output.
