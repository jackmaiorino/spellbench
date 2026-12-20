//! Basilisk 4 search for the 25-minute match. Grow a new tree at each
//! decision, using only sampled worlds and actor-visible continuation keys.
//! The live model supplies the fallback even if no complete check fits.
use super::super::tree::{self, Canon, Key};
use super::*;
use std::collections::HashMap;

const SCREEN: u64 = 8;
const MAX_PLIES: usize = 6;
const SUPPORT: u64 = 4;

fn sorted_rows(logits: &[f32]) -> Vec<usize> {
    let mut order: Vec<_> = (0..logits.len()).collect();
    order.sort_by(|&a, &b| logits[b].total_cmp(&logits[a]));
    order
}

fn candidates(logits: &[f32], raw: u32) -> Vec<u32> {
    let mut rows = vec![raw];
    for i in sorted_rows(logits) {
        if i == raw as usize {
            continue;
        }
        if rows.len() == 4 || (rows.len() > 1 && logits[rows[1] as usize] - logits[i] > 5.) {
            break;
        }
        rows.push(i as u32);
    }
    rows
}

#[derive(Default)]
struct Evidence {
    n: u64,
    sum: i128,
    squares: i128,
}

impl Evidence {
    fn push(&mut self, delta: i32) {
        self.n += 1;
        self.sum += i128::from(delta);
        self.squares += i128::from(delta).pow(2);
    }

    // Require at least eight complete pairs, a two-point mean improvement
    // on the 0..100 percent scale, and at least two empirical standard errors.
    // A play heuristic, not the statistical test of playing strength.
    fn switch(&self) -> bool {
        let n = i128::from(self.n);
        n >= 8
            && self.sum >= 20 * n
            && self.sum.pow(2) * (n - 1) >= 4 * (n * self.squares - self.sum.pow(2))
    }
}

// The clock supplies only the portion of the bank available in this game.
// Weights and grants use tenths of a tactical decision. Keep fractional
// milliseconds until the last division, including at the end of the bank.
fn grant(prior_weight: &mut u64, weight: u64, available_ms: u32) -> Duration {
    let pending =
        98_u64.saturating_sub(*prior_weight / 3).max(50) + prior_weight.saturating_sub(180) / 6;
    *prior_weight += weight;
    let available = u64::from(available_ms) * 1_000_000;
    Duration::from_nanos((available * weight / pending).min(6_500_000_000 * weight))
}

impl Evidence {
    fn decisive(&self, weight: u64) -> bool {
        // A tight empirical band after very few visits can reflect an
        // immature tree (two lines often give identical early predictions).
        // Retain the short exit for large margins, with a longer opportunity
        // for growth on otherwise close tactical decisions.
        let n = i128::from(self.n);
        let margin = self.sum - 20 * n;
        let minimum = if weight == 10 { 512 } else { 64 };
        n >= 32
            && (margin.abs() >= 150 * n || n >= minimum)
            && margin.pow(2) * (n - 1) > 9 * (n * self.squares - self.sum.pow(2))
    }
}

struct Choice {
    edge: Vec<u8>,
    prior: f64,
    visits: u64,
    points: i64,
}

struct Position {
    choices: Vec<Choice>,
    visits: u64,
    points: i64,
}

impl Position {
    fn new(view: &Canon, logits: &[f32]) -> Self {
        let order = sorted_rows(logits);
        let best = logits[order[0]];
        let mut choices: Vec<_> = order
            .into_iter()
            .take(3)
            .take_while(|&i| best - logits[i] <= 5.)
            .map(|i| Choice {
                edge: view.menu[i].clone(),
                prior: (f64::from(logits[i] - best) / 1.5).exp(),
                visits: 0,
                points: 0,
            })
            .collect();
        let total: f64 = choices.iter().map(|c| c.prior).sum();
        let floor = 0.25 / choices.len() as f64;
        for c in &mut choices {
            c.prior = floor + 0.75 * c.prior / total;
        }
        Self {
            choices,
            visits: 0,
            points: 0,
        }
    }

    fn select(&self, grow: bool) -> usize {
        let untried = if self.visits == 0 {
            0.5
        } else {
            self.points as f64 / (WIN as f64 * self.visits as f64) - 0.035
        };
        let mut best = 0;
        let mut high = f64::NEG_INFINITY;
        for (i, c) in self.choices.iter().enumerate() {
            let score = if grow {
                let q = if c.visits == 0 {
                    untried
                } else {
                    c.points as f64 / (WIN as f64 * c.visits as f64)
                };
                q + 0.9 * c.prior * ((self.visits + 1) as f64).sqrt() / ((1 + c.visits) as f64)
            } else {
                c.visits as f64
            };
            if score > high {
                best = i;
                high = score;
            }
        }
        best
    }

    fn backup(&mut self, index: usize, value: i32) {
        let c = &mut self.choices[index];
        self.visits += 1;
        self.points += i64::from(value);
        c.visits += 1;
        c.points += i64::from(value);
    }
}

type SearchTree = HashMap<Key, Position>;

struct PathState {
    parent: Key,
    edge: Vec<u8>,
    path: Vec<(Key, usize)>,
    grow: bool,
    done: bool,
}

impl PathState {
    fn new(row: u32, grow: bool) -> Self {
        // The root is local to one menu and binds each physical candidate once.
        Self {
            parent: [0; 32],
            edge: row.to_le_bytes().to_vec(),
            path: Vec::new(),
            grow,
            done: false,
        }
    }

    fn next(
        &mut self,
        nodes: &mut SearchTree,
        view: Canon,
        logits: &[f32],
        sample: u32,
    ) -> Result<u32, PlayErr> {
        if view.menu.len() != logits.len() {
            return Err(PlayErr::Fault("continuation menu mismatch".into()));
        }
        let key = tree::child_key(&self.parent, &self.edge, &view);
        // Grow by one node at most. Verification never creates or modifies a node.
        let pos = if self.grow {
            nodes
                .entry(key)
                .or_insert_with(|| Position::new(&view, logits))
        } else if let Some(pos) = nodes.get_mut(&key).filter(|p| p.visits >= SUPPORT) {
            pos
        } else {
            self.done = true;
            return Ok(sample);
        };
        let edge = pos.select(self.grow);
        let action = tree::live_index(&view, &pos.choices[edge].edge)?;
        self.parent = key;
        self.edge.clone_from(&pos.choices[edge].edge);
        self.path.push((key, edge));
        self.done = pos.visits == 0 || self.path.len() >= MAX_PLIES;
        Ok(action)
    }

    fn commit(self, nodes: &mut SearchTree, value: i32) {
        if self.grow {
            for (key, i) in self.path {
                nodes.get_mut(&key).unwrap().backup(i, value);
            }
        }
    }
}

struct Trial<'a> {
    seeds: &'a RootSeeds,
    index: u64,
    grow: bool,
    nodes: &'a mut SearchTree,
}

impl Fast {
    fn branch(
        &mut self,
        mut session: Session,
        mut action: u32,
        trial: &mut Trial<'_>,
    ) -> Result<Option<(i32, PathState)>, PlayErr> {
        self.us
            .reset_sampling_v1(trial.seeds.policy("tree", trial.index, "us"));
        self.them
            .reset_sampling_v1(trial.seeds.policy("tree", trial.index, "them"));
        let mut path = PathState::new(action, trial.grow);
        let horizon = if trial.index % 4 == 3 { 80 } else { 32 };
        let mut d = decision(&session).ok_or_else(|| PlayErr::Fault("missing start".into()))?;
        for depth in 1.. {
            check_time(self.deadline)?;
            self.meter.charge()?;
            session
                .step(d.episode_id, d.step, action)
                .map_err(|_| PlayErr::Fault("invalid branch".into()))?;
            if let Some(end) = play::terminal(&session, self.focal) {
                let End::Natural { win, draw } = end else {
                    self.stats.nonnatural += 1;
                    return Ok(None);
                };
                let points = if win {
                    WIN
                } else if draw {
                    WIN / 2
                } else {
                    0
                };
                return Ok(Some((points, path)));
            }
            d = decision(&session).ok_or_else(|| PlayErr::Fault("missing decision".into()))?;
            let ours = acting(&d) == self.focal;
            if d.legal_action_count < 2 {
                action = 0;
            } else if ours && depth >= horizon {
                let v = self
                    .us
                    .score_fast_session_v1(&session)
                    .map_err(PlayErr::Fault)?
                    .value;
                let score = units(v).map_err(PlayErr::Fault)? as u64;
                return Ok(Some((
                    ((score * WIN as u64 + UNIT / 2) / UNIT) as i32,
                    path,
                )));
            } else if ours
                && !path.done
                && !opponent_hand_ability(session.game_state(), self.focal)
                && tactical(
                    &session
                        .diagnostic_current_action_semantics()
                        .ok_or_else(|| PlayErr::Fault("missing simulated menu".into()))?,
                )
                .is_some()
            {
                let (draw, scores, _) = self
                    .us
                    .select_with_training_tensor_v4(&session)
                    .map_err(PlayErr::Fault)?;
                let logits = scores.logits;
                if logits.len() != d.legal_action_count as usize
                    || !logits.iter().all(|x| x.is_finite())
                {
                    return Err(PlayErr::Fault("invalid simulated scores".into()));
                }
                let ranks = sorted_rows(&logits);
                action = if logits[ranks[0]] - logits[ranks[1]] <= 5. {
                    path.next(
                        trial.nodes,
                        tree::canon(&session, d.clone())?,
                        &logits,
                        draw,
                    )?
                } else {
                    draw
                };
            } else {
                let policy = if ours { &mut self.us } else { &mut self.them };
                action = play::act(policy, &session, &d, &mut Counters::default())?;
            }
        }
        unreachable!()
    }

    fn round(
        &mut self,
        root: &Session,
        trial: &mut Trial<'_>,
        moves: &[u32],
    ) -> Result<Option<Vec<(i32, PathState)>>, PlayErr> {
        check_time(self.deadline)?;
        let seed = trial
            .seeds
            .get(Purpose::Select, "tree", trial.index, b"world");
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
        world.fast_continuation_v1().map_err(PlayErr::Fault)?;
        let mut paths = Vec::with_capacity(moves.len());
        for &action in moves {
            let Some(result) = self.branch(world.clone(), action, trial)? else {
                return Ok(None);
            };
            paths.push(result);
        }
        Ok(Some(paths))
    }

    pub(super) fn branching(
        &mut self,
        root: &Session,
        count: u32,
        available_ms: u32,
    ) -> Result<u32, PlayErr> {
        let start = Instant::now();
        if count < 2 {
            return Ok(0);
        }
        if root.pauper_london_pending_v1() {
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
        let logits = &scores.logits;
        if menu.len() != count as usize
            || logits.len() != menu.len()
            || raw >= count
            || !scores.value.is_finite()
            || !logits.iter().all(|v| v.is_finite())
        {
            return Err(PlayErr::Fault("invalid live scores".into()));
        }
        if opponent_hand_ability(root.game_state(), self.focal)
            || menu
                .iter()
                .all(|a| matches!(a, Action::ActivateManaAbility { .. } | Action::Pass { .. }))
        {
            return Ok(raw);
        }
        let moves = candidates(logits, raw);
        let weight = if tactical(&menu).is_none()
            || scores.value.abs() > 0.9
            || logits[raw as usize] - logits[moves[1] as usize] > 5.
        {
            1
        } else {
            10
        };
        self.deadline = Some(start + grant(&mut self.prior_weight, weight, available_ms));
        let seeds = RootSeeds {
            model: "basilisk-fast-v1".into(),
            root: format!("{}/{}", self.stream, self.eligible),
        };
        let mut nodes = SearchTree::new();
        let mut screen = vec![0_i64; moves.len()];
        let mut check = Evidence::default();
        let mut completed = 0;
        let mut nominee = 0;
        while check_time(self.deadline).is_ok() {
            let before = self.stats.clone();
            let used = self.meter.spent;
            // Screen all candidates on the same worlds. Then verify the
            // nominee twice on fresh worlds for each further growth round.
            let screening = completed < SCREEN;
            let grow = screening || (completed - SCREEN) % 3 == 2;
            let pair = [raw, moves[nominee]];
            let active = if screening { moves.as_slice() } else { &pair };
            let mut trial = Trial {
                seeds: &seeds,
                index: completed,
                grow,
                nodes: &mut nodes,
            };
            let result = self.round(root, &mut trial, active);
            if let Err(PlayErr::Fault(e)) = result {
                return Err(PlayErr::Fault(e));
            }
            if result.is_err() || check_time(self.deadline).is_err() {
                // A partial round provides neither a comparison nor a backup.
                self.stats = before;
                self.meter.spent = used;
                break;
            }
            let Some(paths) = result? else {
                return Ok(raw);
            };
            let values: Vec<_> = paths.iter().map(|(value, _)| *value).collect();
            for (value, path) in paths {
                path.commit(&mut nodes, value);
            }
            completed += 1;
            if screening {
                for (n, s) in screen.iter_mut().zip(values) {
                    *n += i64::from(s);
                }
                if completed == SCREEN {
                    nominee = (1..moves.len()).min_by_key(|&i| -screen[i]).unwrap();
                }
            } else if !grow {
                check.push(values[1] - values[0]);
                if check.decisive(weight) {
                    break;
                }
            }
        }
        if check.switch() {
            self.stats.switches += 1;
            Ok(moves[nominee])
        } else {
            Ok(raw)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn screen_keeps_the_sample_and_at_most_three_plausible_alternatives() {
        assert_eq!(candidates(&[1., 3., 2., 2., 1.], 0), [0, 1, 2, 3]);
        assert_eq!(candidates(&[1., -6., -13.], 0), [0, 1]);
        assert_eq!(candidates(&[5., 0., -1., -9.], 3), [3, 0, 1]);
    }

    #[test]
    fn checks_require_a_complete_margin_and_do_not_stop_close_tactics_early() {
        let mut close = Evidence::default();
        let mut clear = Evidence::default();
        for n in 1..=512 {
            close.push(0);
            clear.push(200);
            assert!(!close.switch());
            assert_eq!(clear.switch(), n >= 8);
            assert_eq!(clear.decisive(10), n >= 32);
            assert_eq!(close.decisive(1), n >= 64);
            assert_eq!(close.decisive(10), n >= 512);
        }
        let mut noisy = Evidence::default();
        for _ in 0..4 {
            noisy.push(1000);
            noisy.push(-940);
        }
        assert!(!noisy.switch());
    }

    #[test]
    fn clock_scales_by_decision_and_never_exceeds_the_available_bank() {
        let mut prior = 0;
        assert_eq!(grant(&mut prior, 10, 640_000), Duration::from_secs(65));
        assert_eq!(grant(&mut prior, 1, 640_000), Duration::from_millis(6500));
        assert_eq!(grant(&mut prior, 10, 0), Duration::ZERO);
        assert_eq!(prior, 21);
        assert_eq!(grant(&mut prior, 1, 91), Duration::from_millis(1));
        assert!(grant(&mut prior, 10, 7) < Duration::from_millis(7));
        let mut long = 1800;
        assert!(grant(&mut long, 10, 1000) < Duration::from_millis(100));
    }

    #[test]
    fn verification_uses_supported_paths_without_learning_from_them() {
        let canon = || Canon {
            obs: vec![7],
            menu: vec![vec![1], vec![2]],
            edges: vec![vec![1], vec![2]],
        };
        let mut nodes = SearchTree::new();
        let mut v = PathState::new(0, false);
        assert_eq!(v.next(&mut nodes, canon(), &[0., 0.], 1).unwrap(), 1);
        assert!(nodes.is_empty() && v.done);
        for _ in 0..16 {
            let mut p = PathState::new(0, true);
            let a = p.next(&mut nodes, canon(), &[0., 0.], 0).unwrap();
            p.commit(&mut nodes, if a == 1 { WIN } else { 0 });
        }
        let mut other = PathState::new(1, false);
        assert_eq!(other.next(&mut nodes, canon(), &[0., 0.], 0).unwrap(), 0);
        let mut hidden = canon();
        hidden.obs.push(1);
        let mut unseen = PathState::new(0, false);
        assert_eq!(unseen.next(&mut nodes, hidden, &[0., 0.], 0).unwrap(), 0);
        let mut v = PathState::new(0, false);
        let mut swapped = canon();
        swapped.menu.swap(0, 1);
        assert_eq!(v.next(&mut nodes, swapped, &[0., 0.], 1).unwrap(), 0);
        v.commit(&mut nodes, 500);
        assert_eq!(nodes.len(), 1);
        assert_eq!(nodes.values().next().unwrap().visits, 16);
        for _ in 0..12 {
            let mut p = PathState::new(0, true);
            p.next(&mut nodes, canon(), &[0., 0.], 0).unwrap();
            let a = p.next(&mut nodes, canon(), &[0.1, 0.], 0).unwrap();
            p.commit(&mut nodes, if a == 1 { WIN } else { 0 });
        }
        let mut v = PathState::new(0, false);
        assert_eq!(v.next(&mut nodes, canon(), &[0., 0.], 1).unwrap(), 1);
        assert_eq!(v.next(&mut nodes, canon(), &[0.1, 0.], 0).unwrap(), 1);
        assert_eq!(v.path.len(), 2);
    }
}
