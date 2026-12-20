//! Search for the London human bridge. The live policy sees its own
//! decision, and every speculative move starts on an information-set sample.
use super::play::{self, acting, decision, Counters, End, Meter, PlayErr};
use super::seeds::{Purpose, RootSeeds};
use super::value_leaf::{units, UNIT};
use super::world::{apply_fast_prior, DeckPrior};
use crate::expanded_deck_training_v1::load_expanded_inference_v1;
use crate::ids::PlayerId;
use crate::rl::ActionSemanticV1 as Action;
use crate::rl_session::{FastActorSessionV1 as Session, V4SearchSampleMode, V4SearchStateErrorV1};
use crate::sideboard_play_policy_v1::{FrozenPlayPolicyV1 as Policy, FRESH_FEATURE_IDENTITY_V7};
use crate::spellbench_scorer_v1::{
    SpellbenchScorerConfigV1, SCORER_CONFIG_SCHEMA_V1, SELECTION_SAMPLED_WIDE_V1,
};
use serde::{Deserialize, Serialize};
use std::io::Read;
use std::path::PathBuf;
use std::time::{Duration, Instant};

mod branching;

const B4: &str = "6895ab424606628c16783f0971ffdac890f6f45cb33c75ef9adca8b6b159a465";
const WIN: i32 = 1000;
const CAP: u64 = 16_000;
const CHECKS: u64 = 4;

// Fixed work in untimed games. A match can also end a comparison early
// without changing which move the live policy originally sampled.
#[derive(Clone, Copy)]
struct Search {
    proposal: u32,
    check: u32,
    cap: u64,
}

const FAST: Search = Search {
    proposal: 8,
    check: 16,
    cap: CAP,
};
const DEEP: Search = Search {
    proposal: 16,
    check: 32,
    cap: CAP * 2,
};

fn check_time(deadline: Option<Instant>) -> Result<(), PlayErr> {
    if deadline.is_some_and(|end| Instant::now() >= end) {
        return Err(PlayErr::Truncated);
    }
    Ok(())
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Config {
    seat: String,
    scorer_config: PathBuf,
    model_state_sha256: String,
    seed: u64,
    #[serde(default)]
    deep: bool,
    #[serde(default)]
    branching: bool,
}

#[derive(Clone, Default, Serialize)]
pub(crate) struct Stats {
    questions: u64,
    worlds: u64,
    transitions: u64,
    switches: u64,
    refusals: u64,
    nonnatural: u64,
}

pub(crate) struct Fast {
    pub(crate) focal: PlayerId,
    pub(crate) digest: String,
    pub(crate) stats: Stats,
    stream: String,
    eligible: u64,
    live: Policy,
    us: Policy,
    them: Policy,
    prior: DeckPrior,
    search: Search,
    branching: bool,
    prior_weight: u64,
    deadline: Option<Instant>,
    meter: Meter,
    cached: Option<(u64, Result<u32, ()>)>,
}

impl Fast {
    pub(crate) fn load(json: &str) -> Result<Self, &'static str> {
        // The sampler has optional engine diagnostics that write unredacted
        // state. A human game must never enable either one.
        if std::env::var_os("MTG_V4_SEARCH_FAILURE_STATE").is_some()
            || std::env::var_os("MTG_V4_SEARCH_BOUNDARY_FAILURE_STATE").is_some()
        {
            return Err("Fast requires search state dumps to be disabled");
        }
        let c: Config = serde_json::from_str(json).map_err(|_| "invalid Fast configuration")?;
        if c.branching && (c.deep || c.model_state_sha256 != B4) {
            return Err("Branching requires Basilisk 4 and a single search mode");
        }
        let focal = match c.seat.as_str() {
            "p0" => PlayerId(0),
            "p1" => PlayerId(1),
            _ => return Err("invalid Fast seat"),
        };
        let mut bytes = Vec::new();
        let limit = 1024 * 1024;
        std::fs::File::open(c.scorer_config)
            .and_then(|file| file.take(limit + 1).read_to_end(&mut bytes))
            .map_err(|_| "cannot read Fast scorer configuration")?;
        if bytes.len() as u64 > limit {
            return Err("Fast scorer configuration too large");
        }
        let config: SpellbenchScorerConfigV1 =
            serde_json::from_slice(&bytes).map_err(|_| "invalid Fast scorer configuration")?;
        if config.schema != SCORER_CONFIG_SCHEMA_V1 || config.selection != SELECTION_SAMPLED_WIDE_V1
        {
            return Err("Fast needs a sampled-wide-v1 scorer");
        }
        let (mut live, identity) =
            load_expanded_inference_v1(&config.source).map_err(|_| "cannot load Fast policy")?;
        if identity.state_sha256 != c.model_state_sha256
            || live.feature_identity_v1() != FRESH_FEATURE_IDENTITY_V7
            || live.runtime_sampler_identity_v1()
                != crate::fast_sampler::WIDE_CATEGORICAL_SAMPLER_VERSION_V1
        {
            return Err("Fast policy identity mismatch");
        }
        let stream = format!("human/{:016x}/{}", c.seed, focal.0);
        let seeds = RootSeeds {
            model: "basilisk-fast-v1".into(),
            root: stream.clone(),
        };
        live.reset_sampling_v1(seeds.policy("live", 0, "actor"));
        let fork = || {
            live.fork_for_search_v1()
                .map_err(|_| "cannot fork Fast policy")
        };
        let search = if c.deep { DEEP } else { FAST };
        Ok(Self {
            focal,
            digest: identity.state_sha256,
            stats: Stats::default(),
            stream,
            eligible: 0,
            us: fork()?,
            them: fork()?,
            live,
            prior: DeckPrior::new(&(0..9).collect::<Vec<_>>()),
            search,
            branching: c.branching,
            prior_weight: 0,
            deadline: None,
            // Branching is bounded by the live clock and its per-decision
            // deadline. Fast and Deep also have a fixed per-game work cap.
            meter: Meter::new(if c.branching { u64::MAX } else { search.cap }),
            cached: None,
        })
    }

    // A repeated query must not consume another policy draw or budget, even
    // if the first call faulted. Each Fast instance serves exactly one game.
    pub(crate) fn answer(
        &mut self,
        root: &Session,
        step: u64,
        rows: &[u32],
        search_budget_ms: Option<u32>,
    ) -> Result<u32, ()> {
        let d = decision(root).ok_or(())?;
        if d.step != step || acting(&d) != self.focal || rows.len() != d.legal_action_count as usize
        {
            return Err(());
        }
        if let Some((at, reply)) = self.cached {
            if at == step {
                return reply;
            }
            if step < at || reply.is_err() {
                return Err(());
            }
        }
        let picked = if self.branching {
            let available = search_budget_ms.filter(|&ms| ms <= 1_490_000).ok_or(())?;
            self.branching(root, d.legal_action_count, available)
        } else {
            self.deadline =
                search_budget_ms.map(|ms| Instant::now() + Duration::from_millis(ms.into()));
            self.pick(root, d.legal_action_count)
        };
        self.stats.questions += 1;
        let result = picked
            .map_err(|_| ())
            .and_then(|row| rows.get(row as usize).copied().ok_or(()));
        self.stats.transitions = self.meter.spent;
        self.cached = Some((step, result));
        result
    }

    fn pick(&mut self, root: &Session, count: u32) -> Result<u32, PlayErr> {
        if count < 2 {
            return Ok(0);
        }
        if root.pauper_london_pending_v1() || self.meter.spent >= self.meter.cap {
            return self
                .live
                .select_fast_session_v1(root)
                .map_err(PlayErr::Fault);
        }
        let (raw, scores, _) = self
            .live
            .select_with_training_tensor_v4(root)
            .map_err(PlayErr::Fault)?;
        self.eligible += 1;
        let menu = root
            .diagnostic_current_action_semantics()
            .ok_or_else(|| PlayErr::Fault("missing menu".into()))?;
        if menu.len() != count as usize
            || scores.logits.len() != menu.len()
            || raw >= count
            || !scores.value.is_finite()
            || !scores.logits.iter().all(|v| v.is_finite())
        {
            return Err(PlayErr::Fault("invalid live scores".into()));
        }
        let Some(tactical) = tactical(&menu) else {
            return Ok(raw);
        };
        let Some(other) = alternative(raw, &scores.logits, scores.value, tactical) else {
            return Ok(raw);
        };
        // A sampler refusal must not reveal which of two interchangeable
        // cards activated ninjutsu. Follow the policy for either copy.
        if opponent_hand_ability(root.game_state(), self.focal) {
            return Ok(raw);
        }
        let seeds = RootSeeds {
            model: "basilisk-fast-v1".into(),
            root: format!("{}/{}", self.stream, self.eligible),
        };
        match self.confirm(root, &seeds, [raw, other]) {
            Ok(true) if check_time(self.deadline).is_ok() => {
                self.stats.switches += 1;
                Ok(other)
            }
            Ok(_) | Err(PlayErr::Truncated) => Ok(raw),
            Err(e) => Err(e),
        }
    }

    fn confirm(
        &mut self,
        root: &Session,
        seeds: &RootSeeds,
        moves: [u32; 2],
    ) -> Result<bool, PlayErr> {
        let Some(delta) = self.pair(root, seeds, moves, "proposal", 0, self.search.proposal)?
        else {
            return Ok(false);
        };
        if delta < 30 {
            return Ok(false);
        }
        let (mut gain, mut loss) = (0, 0);
        for i in 0..CHECKS {
            let Some(delta) = self.pair(root, seeds, moves, "check", i, self.search.check)? else {
                return Ok(false);
            };
            gain += delta.max(0);
            loss += (-delta).max(0);
            let left = (CHECKS - i - 1) as i32;
            if (i == 1 && gain <= loss) || !accepts(gain + WIN * left, loss) {
                return Ok(false);
            }
        }
        Ok(accepts(gain, loss))
    }

    fn pair(
        &mut self,
        root: &Session,
        seeds: &RootSeeds,
        moves: [u32; 2],
        phase: &str,
        index: u64,
        horizon: u32,
    ) -> Result<Option<i32>, PlayErr> {
        check_time(self.deadline)?;
        let seed = seeds.get(Purpose::Select, phase, index, b"world");
        let Ok(mut world) = root.kernel_search_redeterminized_clone_hooked_v4(
            seed,
            V4SearchSampleMode::FutureChanceV3,
            |state, actor| {
                apply_fast_prior(state, actor, &self.prior, seed)
                    .map(|_| ())
                    .map_err(|_| V4SearchStateErrorV1::SampleHookRejected)
            },
            &mut None,
        ) else {
            self.stats.refusals += 1;
            return Ok(None);
        };
        self.stats.worlds += 1;
        if decision(&world) != decision(root) {
            return Err(PlayErr::Fault("sample changed decision".into()));
        }
        // Only the synthetic continuation switches the human seat to the
        // model's priority windows and choice presentation.
        world.fast_continuation_v1().map_err(PlayErr::Fault)?;
        let mut scores = [0; 2];
        for (j, action) in moves.into_iter().enumerate() {
            self.us.reset_sampling_v1(seeds.policy(phase, index, "us"));
            self.them
                .reset_sampling_v1(seeds.policy(phase, index, "them"));
            let Some(score) = self.rollout(world.clone(), action, horizon)? else {
                return Ok(None);
            };
            scores[j] = score;
        }
        Ok(Some(scores[1] - scores[0]))
    }

    fn rollout(
        &mut self,
        mut session: Session,
        mut action: u32,
        horizon: u32,
    ) -> Result<Option<i32>, PlayErr> {
        let mut depth = 0;
        let mut d = decision(&session).ok_or_else(|| PlayErr::Fault("missing decision".into()))?;
        loop {
            check_time(self.deadline)?;
            self.meter.charge()?;
            session
                .step(d.episode_id, d.step, action)
                .map_err(|_| PlayErr::Fault("invalid continuation".into()))?;
            depth += 1;
            if let Some(end) = play::terminal(&session, self.focal) {
                return match end {
                    End::Natural { win, draw } => Ok(Some(if win {
                        WIN
                    } else if draw {
                        WIN / 2
                    } else {
                        0
                    })),
                    End::NonNatural => {
                        self.stats.nonnatural += 1;
                        Ok(None)
                    }
                };
            }
            d = decision(&session).ok_or_else(|| PlayErr::Fault("missing continuation".into()))?;
            let ours = acting(&d) == self.focal;
            if depth >= horizon && ours && d.legal_action_count >= 2 {
                let v = self
                    .us
                    .score_fast_session_v1(&session)
                    .map_err(PlayErr::Fault)?
                    .value;
                let value = units(v).map_err(PlayErr::Fault)? as u64;
                return Ok(Some(((value * WIN as u64 + UNIT / 2) / UNIT) as i32));
            }
            let policy = if ours { &mut self.us } else { &mut self.them };
            action = play::act(policy, &session, &d, &mut Counters::default())?;
        }
    }
}

pub(crate) fn opponent_hand_ability(state: &crate::state::GameState, actor: PlayerId) -> bool {
    state
        .stack
        .iter()
        .chain(
            state
                .engine
                .pending_effect
                .as_ref()
                .map(|p| &p.resolving_item),
        )
        .any(|item| {
            item.v4.ability_source_contract.is_some_and(|source| {
                source.owner != actor && source.zone == crate::state::Zone::Hand
            })
        })
}

fn accepts(gain: i32, loss: i32) -> bool {
    gain - loss >= 90 && gain >= 2 * loss + 45
}

// The first non-mana, non-land, non-pass row determines the menu class.
fn tactical(menu: &[Action]) -> Option<bool> {
    for action in menu {
        match action {
            Action::Pass { .. } | Action::PlayLand { .. } | Action::ActivateManaAbility { .. } => {
                continue
            }
            Action::ChooseLondonMulligan { .. } | Action::ChooseLondonBottom { .. } => return None,
            Action::ChooseBlockerInclusion { .. }
            | Action::DeclareBlockersForAttacker { .. }
            | Action::ChooseAttackerInclusion { .. }
            | Action::DeclareAttackers { .. }
            | Action::ChooseTarget { .. }
            | Action::FinishTargetSelection { .. } => return Some(true),
            _ => return Some(false),
        }
    }
    None
}

fn alternative(raw: u32, logits: &[f32], value: f32, tactical: bool) -> Option<u32> {
    if value.abs() > 0.85 {
        return None;
    }
    let a = raw as usize;
    // Stable descending rank, excluding the sampled move.
    let b = (0..logits.len())
        .filter(|&i| i != a)
        .min_by(|&i, &j| logits[j].total_cmp(&logits[i]))?;
    (tactical || logits[a] - logits[b] <= 4.).then_some(b as u32)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn match_deadline_abandons_incomplete_comparisons_only() {
        assert_eq!(check_time(None), Ok(()));
        assert_eq!(check_time(Some(Instant::now())), Err(PlayErr::Truncated));
        assert_eq!(
            check_time(Some(Instant::now() + Duration::from_secs(60))),
            Ok(())
        );
        assert_eq!((FAST.proposal, FAST.check, FAST.cap), (8, 16, 16_000));
        assert_eq!((DEEP.proposal, DEEP.check, DEEP.cap), (16, 32, 32_000));
    }

    #[test]
    fn unknown_opponent_registration_is_replaced_by_the_public_prior() {
        let mut worlds = ["Burn", "Elves"].map(|other| {
            Session::reset_with_decks_and_limits_flat_action_v3(
                1,
                52,
                4096,
                4096,
                ["Burn".into(), other.into()],
            )
            .unwrap()
        });
        let hidden = |session: &Session| {
            let state = session.game_state();
            let player = &state.players[1];
            player
                .hand
                .iter()
                .chain(&player.library)
                .map(|&id| state.objects.get(id).card_def)
                .collect::<Vec<_>>()
        };
        assert_ne!(hidden(&worlds[0]), hidden(&worlds[1]));
        let prior = DeckPrior::new(&(0..9).collect::<Vec<_>>());
        for session in &mut worlds {
            apply_fast_prior(session.game_state_mut_for_test(), PlayerId::P0, &prior, 72).unwrap();
        }
        assert_eq!(hidden(&worlds[0]), hidden(&worlds[1]));
    }

    #[test]
    fn ranking_ties_and_strict_skip_gates() {
        let scores = [5., 1., 1.];
        assert_eq!(alternative(0, &scores, 0.85, false), Some(1));
        assert_eq!(alternative(0, &scores, -0.851, true), None);
        assert_eq!(alternative(0, &[6., 1.], 0., false), None);
        assert_eq!(alternative(0, &[6., 1.], 0., true), Some(1));
        assert_eq!(alternative(1, &scores, -0.85, false), Some(0));
    }

    #[test]
    fn switch_needs_both_margins() {
        assert!(!accepts(89, 0));
        assert!(accepts(90, 0));
        assert!(!accepts(244, 100));
        assert!(accepts(245, 100));
    }
}
