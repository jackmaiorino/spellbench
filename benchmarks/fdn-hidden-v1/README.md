# Foundations draft with hidden decklists

This is a prepared definition. No launch or ratings are included. The
six establishment matchups use the same four pilots and sixteen public
Foundations decks as [the mirror panel](../fdn-panel-v1/README.md). Each
matchup covers 240 off-mirror and 16 mirror pairings. Each ordered pairing
gets one pair with seats swapped and independent game secrets. That makes
512 games per matchup and 3,072 scheduled games in total.

The host supplies only the pilot's decklist. Both search agents know the
public pool. They sample uniformly from decks consistent with the first
observed deck size and the cards seen by their seat throughout the game.
The [sampler design](../../docs/design/2026-12-03-fdn-hidden-decklists.md)
describes the limits of this approximation. In particular, if no deck fits,
the sampler reports that condition and falls back to the public card-name
domain. Uniform and heuristic use no deck information.

This panel has its own rating scale. The validity thresholds and clocks
come from the mirror panel. Intervals resample seat-swapped pairs. Overall
bot ratings include mirrors. The deck against deck tables use off-mirror
games only. There are no per-deck bot ratings.

## Reproduce the inputs

Use the public frontend, kit and build tools at Spellbench commit
`85b9de364841e4b9b63e4e65d8985b9b24f6a768`. Use a Windows CPython
3.13.14 executable with SHA-256
`623f669041a962346e6a377408193e628bfc409d12e5851042a727685980813e`
and the reviewed FDN engine manifest
`3b54f3f66cbb135b55dcc19cac5d310447ca78017d1309db05a4d530030c9d93`.
The board commands identify the Java executable, database and confined
image. The public model files come from the pinned release manifest.

The following commands use a fresh directory for the public source inputs
and another for the combined build. Set `ENGINE` to the reviewed engine
directory and put JDK 23.0.1 first on the path.

```bash
python python/tools/xmage_model_ci_inputs.py --root "$INPUTS"
python python/tools/xmage_model_build.py --engine "$ENGINE" --out "$MODEL" \
  --inputs "$INPUTS" --search-inputs "$INPUTS" --magezero-inputs "$INPUTS" \
  --magezero-search-inputs "$INPUTS" --draftzero-gnn-inputs "$INPUTS" \
  --current-overlay --portable-manifest
python python/tools/xmage_kit_deck_pool.py \
  --benchmark benchmarks/fdn-hidden-v1/benchmark.json --out "$POOL"
```

The runtime requires the **combined** build, including its compiled
overlay. A CI build made with `--compile-only` cannot serve games. The
portable manifest records source-relative names and the dependency hash.
Use `--search-math` to supply the verified Commons Math jar.

| Input | Observed SHA-256 |
| --- | --- |
| Combined `BUILD.json` | `e8a5000e6ca82720e14f17e8c6cec2b9d1329ff9dce41f182022ecc73908bb5d` |
| `deck-pool.json` | `fd7e0372ccf65934c11a92f5df8a5a73f9389b5290e6a8705620cac0ab150576` |
| Canonical pool in the bot identities | `b603ae70c4d1e06ad628992ac92258f5e7591cd7dd8260b7ad8e4d5394d243de` |

The pool file includes deck IDs and a schema. Both bots verify the rows
and hash the ordered list of names and decklists. MAD skill 5 advertises
`0.3.0+cff5b52f0dbd`. The graph network advertises
`draftzero-gnn-pimc-v1-1e44392a336f90edd2599e95`.

Follow the [panel's storage and path conventions](../fdn-panel-v1/README.md).
Set both `XMAGE_MODEL_BUILD` and `XMAGE_GNN_MODEL_BUILD` to the combined
build, `XMAGE_DECK_POOL` to the verified pool file, and `XMAGE_SEARCH_MATH`
to the pinned jar. Resolve the frontend and launcher placeholders from the
commit above. With values in the ignored `benchmarks/local.json` and
no environment overrides, run
`spellbench bench prepare benchmarks/fdn-hidden-v1 --check` under the pinned
interpreter. Check the runtime's `--print-identity` separately.

Before a launch decision, qualify the confined image, test an off-mirror
game with the live validator and measure startup and throughput through
the launch guard. The runner warms the entire public name domain. Storage
and worker limits in the definition are planning bounds. A commitment and
a rated run require separate authorization.
