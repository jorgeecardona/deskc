---
title: Oxc instead of Sucrase to compile react blocks
status: done
area: core
owner: null
filed: 2026-12-20
scope: M
verify: inspect
---

Closed as wontfix: Sucrase is smaller and starts 4 times faster, and Oxc would need a loader rewrite.

Verdict: not yet. Keep Sucrase 3.35.1. This note records the measurements so nobody repeats them.

## Measured

| | Sucrase | Oxc (wasm) |
| --- | --- | --- |
| Size, raw | 208 KB | about 4.2 MB, plus 255 KB of glue |
| Size, gzip | not measured | 1.38 MB |
| Compile of a chart block | under 3 ms | 2 to 3 times faster, also under 3 ms |
| Start of the page | 8 to 11 ms | 44 to 49 ms |

- Sucrase fails on almost nothing a chart block uses. The only case found is `xlink:href`, and the
  block error now says to write `href`.
- Oxc gives ES modules, not `require` code. The loader in `src/deskc/react.py` would need a rewrite
  (scope M).
- Oxc needs an alpha pin of `emnapi`.
- Firefox and WebKit were not tested.
- `esbuild-wasm` is out: 13.98 MB.

## Reopen when

- A real block fails on Sucrase and the fix is not a change in the block.
- Sucrase is archived.

## Before any adoption

1. Test under `sandbox="allow-scripts"` (the page runs in a sandboxed frame).
2. Test in Firefox and WebKit.
