"""Install player hand knowledge, automatic payment preferences and London Fast search."""

import argparse
import hashlib
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
if __package__:
    from . import knowledge
else:
    import knowledge

BASE = knowledge.LONDON
BRIDGE = "agent_bridge_v1.rs"
BINARY = "bin/agent_bridge_v1.rs"
STAGE = "regret_census_v1/stage4a.rs"
WORLD = "regret_census_v1/stage4a/world.rs"
SESSION = "rl_session.rs"
PINS = {
    BRIDGE: "60d6dc35949c81c021c3d25618ceb9579f63392b8914dacac6cda44887c5aafc",
    BINARY: "6ce04c11097863907704a72b8869e07f83c23af3e3bd538e8835c84707fcc944",
    STAGE: "ab3b2648e397a8bdad5208bb689eb3734299d71bf03d9f182853bf1e06f1732e",
    WORLD: "759e15be865841c2108c5dfaa5765c835853555fc3696d20d0a9931b5bc30946",
    SESSION: "4583a4ee69c4b65eb15c06de1d0494f2832c35c3d25a264471003f3842ccaca8",
}
NEW = {
    "agent_bridge_v1/fast_bridge.rs": "bridge.rs",
    "regret_census_v1/stage4a/fast.rs": "fast.rs",
}


def plan(root: Path, *, from_git: bool = False) -> dict[Path, str]:
    """Check every target before the first write, including CRLF checkouts."""
    src = root / "mtg-kernel" / "src"
    files = {}
    for name, pin in PINS.items():
        text = (subprocess.check_output(["git", "-C", str(root), "show", f"{BASE}:mtg-kernel/src/{name}"],
                                        encoding="utf-8") if from_git else (src / name).read_text(encoding="utf-8"))
        if hashlib.sha256(text.encode()).hexdigest() != pin:
            raise ValueError(f"Unexpected London source at {name}. Use a clean checkout of {BASE}.")
        files[name] = text
    for target, source in NEW.items():
        if not from_git and (src / target).exists():
            raise ValueError(f"Refusing to replace {target}")
        files[target] = (HERE / source).read_text(encoding="utf-8")

    def replace(name, old, new):
        if files[name].count(old) != 1:
            raise ValueError(f"Expected one insertion point in {name} for {old!r}")
        files[name] = files[name].replace(old, new)

    replace(STAGE, "mod identity;", "pub(crate) mod fast;\nmod identity;")
    replace(BRIDGE, "pub struct SpellbenchBridgeServerV1 {", """pub struct SpellbenchBridgeServerV1 {
    fast: Option<Box<crate::regret_census_v1::stage4a::fast::Fast>>,""")
    replace(BRIDGE, "            london_human: false,", """            london_human: false,
            fast: None,""")
    replace(BRIDGE, "impl Default for SpellbenchBridgeServerV1 {", """mod fast_bridge;

impl Default for SpellbenchBridgeServerV1 {""")
    replace(BRIDGE, "    /// Human play only: the advisor's planned line, played on a clone of", """    PrivateFast {
        #[serde(rename = "protocol")]
        _protocol: String,
        request_id: String,
        game_id: String,
        expected_step: u64,
        #[serde(default)]
        search_budget_ms: Option<u32>,
    },
    /// Human play only: the advisor's planned line, played on a clone of""")
    replace(BRIDGE, "            | SpellbenchRequestV1::PrivateLine { request_id, .. }", """            | SpellbenchRequestV1::PrivateFast { request_id, .. }
            | SpellbenchRequestV1::PrivateLine { request_id, .. }""")
    replace(BRIDGE, "            SpellbenchRequestV1::PrivateLine {", """            SpellbenchRequestV1::PrivateFast {
                request_id,
                game_id,
                expected_step,
                search_budget_ms,
                ..
            } => self.handle_private_fast(request_id, game_id, *expected_step, *search_budget_ms),
            SpellbenchRequestV1::PrivateLine {""")
    replace(BRIDGE, "        // Spec Section 2: at most one active game per process, and game ids", """        if let Some(fast) = self.fast.as_ref() {
            let bot = fast.focal.index();
            if self.game.is_some()
                || !trainer_seats[bot]
                || action_windows[bot] != SeatPriorityWindowsV1::ActionWindowsV1
                || !auto_graveyard_order
            {
                return error_response_value_v1(
                    Some(request_id),
                    "malformed_request",
                    "Fast needs a fresh process, trainer bot, action windows and graveyard rule",
                );
            }
        }
        // Spec Section 2: at most one active game per process, and game ids""")
    replace(BRIDGE, "        let counts = (\n            session.policy_step_count(),", """        if self.fast.is_some() && graveyard_order != Some("settled") {
            return error_response_value_v1(
                Some(request_id),
                "unsupported_deck",
                "Fast needs the resolution-boundary rule",
            );
        }
        let counts = (
            session.policy_step_count(),""")
    # Use a larger stack for nested engine transitions on Windows.
    replace(BINARY, "fn main() {", """fn main() {
    let worker = std::thread::Builder::new()
        .stack_size(32 * 1024 * 1024)
        .spawn(run_bridge)
        .expect("cannot start bridge thread");
    if worker.join().is_err() {
        std::process::exit(1);
    }
}

fn run_bridge() {""")
    replace(BINARY, "    let mut buffer: Vec<u8> = Vec::new();", """    if let Some(config) = std::env::var_os("BASILISK_FAST_V1") {
        if let Err(message) = server.enable_basilisk_fast(&config.to_string_lossy()) {
            eprintln!("{message}");
            std::process::exit(2);
        }
    }
    let mut buffer: Vec<u8> = Vec::new();""")
    # The mode change is applied only to an already sampled world. The bot's
    # current native decision and the live human seat stay untouched.
    files[SESSION] += """
impl FastActorSessionV1 {
    pub(crate) fn fast_continuation_v1(&mut self) -> Result<(), String> {
        use crate::priority_action_windows_v1::SeatPriorityWindowsV1;
        self.surface.set_engine_window_seats_v1([false; 2])?;
        self.surface
            .set_action_window_seats_v1([SeatPriorityWindowsV1::ActionWindowsV1; 2])?;
        self.state.engine.spellbench_neutral_v1.choices = false;
        self.state.engine.spellbench_neutral_v1.trainer_choice_seats = [false; 2];
        Ok(())
    }
}
"""
    # Keep the existing prior unchanged for other consumers. Fast also
    # preserves historical public sources whose identity survives zone changes.
    replace(WORLD, """    let opp = actor.opponent();
    // Contract-pinned objects keep their definition and count as observed.""", """    let pins = contract_pinned(state);
    apply_prior_with_pins(state, actor, prior, seed, pins)
}

pub(super) fn apply_fast_prior(
    state: &mut GameState,
    actor: PlayerId,
    prior: &DeckPrior,
    seed: u64,
) -> Result<usize, String> {
    let mut pinned = contract_pinned(state);
    // Only objects in unknown hand or library slots can be relabeled.
    // A ceased source has no such slot. Preserve a public trigger source
    // awaiting its target even if it has moved to a hidden zone.
    for trigger in &state.engine.pending_triggers {
        if trigger.controller == actor
            && crate::trigger::pending_trigger_hidden_source_v1(state, trigger)
        {
            pinned.extend(trigger.source_contract.as_ref().map(|c| c.source));
        }
    }
    // Avenging Hunter is the only source of the Initiative in this pool.
    if let Some(c) = state.engine.initiative_source.filter(|c| {
        state.initiative.is_some()
            && c.zone == Zone::Battlefield
            && CARD_DEFS
                .get(c.card_def as usize)
                .is_some_and(|d| d.name == "Avenging Hunter")
    }) {
        pinned.insert(c.source);
    }
    apply_prior_with_pins(state, actor, prior, seed, pinned)
}

fn apply_prior_with_pins(
    state: &mut GameState,
    actor: PlayerId,
    prior: &DeckPrior,
    seed: u64,
    pinned: HashSet<ObjectId>,
) -> Result<usize, String> {
    let opp = actor.opponent();
    // Contract-pinned objects keep their definition and count as observed.""")
    replace(WORLD, "    let pinned = contract_pinned(state);\n", "")
    return {src / name: text for name, text in files.items()}


PAYMENT = "preserve_duals_v1"
PAYMENT_MODULE = "mana/player_payment.rs"


def payment_plan(root: Path, base: str) -> dict[Path, str]:
    """Install the same post-solve preference in both pinned player engines."""
    src = root / "mtg-kernel/src"
    mana = subprocess.check_output(["git", "-C", str(root), "show", f"{base}:mtg-kernel/src/mana.rs"],
                                   encoding="utf-8")
    if hashlib.sha256(mana.encode()).hexdigest() != "8fe6e488b06d81b4a2243527583060aa8bc8ce6be9dd77ad19d868ed42d3c373":
        raise ValueError("Unexpected player payment source")
    # Work with each caller's actual filtered source list. Convoke and
    # improvise have separate costs and aliases and keep their original plans.
    for name, args in (
        ("can_pay_spell", "state, &sources, cost.pips"),
        ("can_pay_owned_from_sources", "state, sources, pips"),
        ("plan_spell_mana_total_with_restrictions_with_grant_v72", "state, &sources, pips"),
        ("can_pay_excluding_sources", "state, &sources, cost.pips"),
        ("plan_activation_mana_v1", "&projected, &sources, cost.pips"),
    ):
        marker = f"fn {name}("
        target = "    separate_restricted_spending("
        start = mana.index(marker)
        end = mana.index("\n}", start)
        if mana.count(marker) != 1 or mana.count(target, start, end) != 1:
            raise ValueError(f"Unexpected payment planning path in {name}")
        call = f"    player_payment::prefer_single_color({args}, &mut plan);\n"
        if name.endswith("_with_grant_v72"):
            call = "    if grant.is_none() {\n    " + call + "    }\n"
        pos = mana.index(target, start, end)
        mana = mana[:pos] + call + mana[pos:]
    return {src / "mana.rs": mana + "\nmod player_payment;\n",
            src / PAYMENT_MODULE: (HERE / "payment.rs").read_text(encoding="utf-8")}


def player_plan(root: Path) -> dict[Path, str]:
    base = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    files = knowledge.plan(root, base)
    if base == BASE:
        src = root / "mtg-kernel/src"
        overlay = plan(root, from_git=True)
        session = src / SESSION
        original = subprocess.check_output(["git", "-C", str(root), "show", f"{BASE}:mtg-kernel/src/{SESSION}"],
                                           encoding="utf-8")
        if not overlay[session].startswith(original) or files.keys() & overlay.keys() != {session}:
            raise ValueError("Unexpected overlap between player patches")
        files[session] += overlay.pop(session)[len(original):]
        files.update(overlay)
        # Reuse the upstream same-name fixture with real paid activations in both seats.
        tests = src / "flat_policy_v4.rs"
        before = "    fn issue567_ninja_row_count("
        if files[tests].count(before) != 1:
            raise ValueError("Missing name-level hand test fixture")
        files[tests] = files[tests].replace(before, """    #[test]
    fn fast_skips_either_hidden_copy_of_the_same_public_ability() {
        use crate::regret_census_v1::stage4a::fast::opponent_hand_ability;
        for actor in [PlayerId::P0, PlayerId::P1] {
            for [stacked, resolved] in issue567_ninjutsu_worlds(
                actor,
                crate::state::GameState::enable_hand_knowledge_by_name_v2,
                false,
            ) {
                assert!(opponent_hand_ability(&stacked, actor.opponent()));
                assert!(!opponent_hand_ability(&resolved, actor.opponent()));
            }
        }
    }

""" + before)
    payment = payment_plan(root, base)
    if payment.keys() & files.keys():
        raise ValueError("Unexpected overlap with player payment overlay")
    files.update(payment)
    return files


def verify(root: Path) -> None:
    """Verify the installed overlay against the same pinned recipe used for the build."""
    expected = player_plan(root)
    status = subprocess.check_output(["git", "-C", str(root), "status", "--porcelain", "-uall"], text=True)
    if ({line[3:] for line in status.splitlines()} != {p.relative_to(root).as_posix() for p in expected}
            or any(p.read_text(encoding="utf-8") != text for p, text in expected.items())):
        raise ValueError("Engine differs from the portable player overlay")


def install(root: Path) -> None:
    def git(*args):
        return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()

    if git("status", "--porcelain", "--untracked-files=normal"):
        raise ValueError("Use a clean checkout of a pinned player engine")
    expected = player_plan(root)
    for name in (*NEW, PAYMENT_MODULE):
        path = root / "mtg-kernel/src" / name
        if path in expected and path.exists():
            raise ValueError(f"Refusing to replace {path}")
    for path, text in expected.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel_root", type=Path)
    try:
        install(parser.parse_args().kernel_root.resolve())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
