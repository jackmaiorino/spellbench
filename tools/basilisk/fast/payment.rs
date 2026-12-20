//! Automatic payment tie-break for the portable player. Keep the native
//! solver's legality, reservations, floating mana and tap count intact.
use super::{GameState, ManaColor, ManaColorSetV1, ManaSource, PaymentPlan, Pip};
use crate::card_def::{CardType, CARD_DEFS};
use crate::ids::ObjectId;

fn ordinary_land(state: &GameState, source: &ManaSource) -> bool {
    let obj = state.objects.get(source.id);
    let def = &CARD_DEFS[obj.card_def as usize];
    if source.choices.contains(&ManaColor::C)
        || !def.is_automatic_payment_mana_source()
        || def.conditional_tap_yield.is_some()
        || !def.restricted_mana_abilities.is_empty()
        || !def.additional_mana_abilities.is_empty()
        || !def.activated_abilities.is_empty()
        || (def.mana_ability_includes_chosen_color && obj.v4.chosen_color.is_none())
        || !crate::engine::object_has_type(state, source.id, CardType::Land)
        || crate::engine::object_has_type(state, source.id, CardType::Creature)
    {
        return false;
    }
    let mut printed = ManaColorSetV1::new();
    def.primary_mana_ability_choices_into(obj.v4.chosen_color, &mut printed);
    printed.as_slice() == source.choices.as_slice()
}

/// Move one unit from an allowed color to a desired color through a
/// chain of duals. A zero-length path needs no recoloring. Each other
/// step changes only the color of an already planned tap. Intermediate
/// colors keep their totals. A failed search leaves the plan untouched.
fn shift(
    plan: &mut PaymentPlan,
    duals: &[(usize, [ManaColor; 2])],
    mut reached: [bool; 6],
    target: [bool; 6],
) -> Option<(ManaColor, ManaColor)> {
    let mut via: [Option<(usize, ManaColor)>; 6] = [None; 6];
    let mut queue = std::collections::VecDeque::new();
    for color in ManaColor::ALL {
        if reached[color.pool_index()] {
            queue.push_back(color);
        }
    }
    while let Some(color) = queue.pop_front() {
        if target[color.pool_index()] {
            let mut start = color;
            while let Some((tap, from)) = via[start.pool_index()] {
                plan.taps[tap].1 = start;
                start = from;
            }
            return Some((start, color));
        }
        for &(i, [a, b]) in duals {
            if plan.taps[i].1 != color {
                continue;
            }
            let to = if color == a { b } else { a };
            let end = to.pool_index();
            if !reached[end] {
                reached[end] = true;
                via[end] = Some((i, color));
                queue.push_back(to);
            }
        }
    }
    None
}

/// First maximize the number of departing lands used for mana. A new
/// departure can cover a required color or any generic payment. Already
/// selected duals may switch colors, but must never become untapped.
fn spend_departing(
    state: &GameState,
    sources: &[ManaSource],
    chosen: &[ObjectId],
    plan: &mut PaymentPlan,
    extra: &mut [i32; 6],
) {
    for &id in chosen {
        if plan.taps.iter().any(|t| t.0 == id) {
            continue;
        }
        let Some(leaving) = sources
            .iter()
            .find(|s| s.id == id && ordinary_land(state, s))
        else {
            continue;
        };
        let Some(&first) = leaving.choices.first() else {
            continue;
        };
        let mut starts = extra.map(|n| n > 0);
        for color in leaving.choices.as_slice() {
            starts[color.pool_index()] = true;
        }
        let mut locked = Vec::new();
        let mut duals = [None; 6];
        let mut singles = [None; 6];
        for (i, &(paid, color)) in plan.taps.iter().enumerate() {
            let Some(land) = sources
                .iter()
                .find(|s| s.id == paid && ordinary_land(state, s))
            else {
                continue;
            };
            if chosen.contains(&paid) {
                if let &[a, b] = land.choices.as_slice() {
                    locked.push((i, [a, b]));
                }
            } else if land.choices.len() == 2 {
                duals[color.pool_index()] = Some(i);
            } else {
                singles[color.pool_index()] = Some(i);
            }
        }
        for targets in [duals, singles] {
            let Some((start, end)) = shift(plan, &locked, starts, targets.map(|i| i.is_some()))
            else {
                continue;
            };
            let tapped = if leaving.choices.contains(&start) {
                start
            } else {
                first
            };
            let index = targets[end.pool_index()].unwrap();
            plan.taps[index] = (id, tapped);
            extra[start.pool_index()] -= 1;
            extra[tapped.pool_index()] += 1;
            break;
        }
    }
}

/// Work only on a legal plan and only with the exact sources that the
/// caller allowed for this payment. A saved dual must be able to make the
/// color of the land tapped in its place, even when paying a generic cost.
pub(super) fn prefer_single_color(
    state: &GameState,
    sources: &[ManaSource],
    pips: &[Pip],
    chosen: &[ObjectId],
    plan: &mut PaymentPlan,
) {
    if plan.taps.is_empty()
        || plan.taps.len() >= sources.len()
        || (chosen.is_empty() && !sources.iter().any(|s| s.choices.len() == 2))
        || sources.iter().any(|s| s.yield_per_tap != 1)
        || plan.life_paid != 0
        || plan.surplus != [0; 6]
    {
        return;
    }

    let mut extra = plan.pool_used.map(i32::from);
    for &(_, color) in &plan.taps {
        extra[color.pool_index()] += 1;
    }
    for &pip in pips {
        let Pip::Colored(color) = pip else { return };
        let n = &mut extra[color.pool_index()];
        *n -= 1;
        if *n < 0 {
            return;
        }
    }

    spend_departing(state, sources, chosen, plan, &mut extra);

    let mut room = [0i32; 6];
    let mut duals = Vec::new();
    for (i, &(id, color)) in plan.taps.iter().enumerate().rev() {
        if chosen.contains(&id) {
            continue;
        }
        let Some(source) = sources.iter().find(|s| s.id == id) else {
            continue;
        };
        if let &[a, b] = source.choices.as_slice() {
            if ordinary_land(state, source) {
                duals.push((i, [a, b]));
                room[color.pool_index()] -= 1;
            }
        }
    }
    if duals.is_empty() {
        return;
    }
    let mut singles = Vec::new();
    for s in sources {
        if let &[one] = s.choices.as_slice() {
            if !plan.taps.iter().any(|t| t.0 == s.id) && ordinary_land(state, s) {
                singles.push((s.id, one));
                room[one.pool_index()] += 1;
            }
        }
    }
    // For example, paying {2} with UB, BR, B and R can shift U -> B -> R
    // so both single-color lands pay. Each successful path saves one more dual.
    while room.iter().any(|&n| n > 0) {
        let starts = std::array::from_fn(|i| room[i] < 0 && extra[i] > 0);
        let Some((from, to)) = shift(plan, &duals, starts, room.map(|n| n > 0)) else {
            break;
        };
        extra[from.pool_index()] -= 1;
        extra[to.pool_index()] += 1;
        room[from.pool_index()] += 1;
        room[to.pool_index()] -= 1;
    }
    for (i, _) in duals {
        if let Some(j) = singles.iter().position(|t| t.1 == plan.taps[i].1) {
            plan.taps[i] = singles.remove(j);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::card_def::card_id_by_name;
    use crate::engine::{self, pay_plan, Action, Decision};
    use crate::ids::PlayerId;
    use crate::mana::{
        can_pay, can_pay_excluding_sources, can_pay_owned, gather_sources, plan_activation_mana_v1,
        plan_spell_mana_total_v1, solve, Cost,
    };
    use crate::policy_observation_v6::tests::put;
    use crate::state::{Step, Target, Zone};
    use ManaColor::{B, R, U, W};

    fn table<const N: usize>(player: PlayerId, names: [&str; N]) -> (GameState, [ObjectId; N]) {
        let island = card_id_by_name("Island").unwrap();
        let mut state = GameState::new_from_libraries_with_starting_player_v1(
            &[island; 4],
            &[island; 4],
            crate::rl::card_name,
            9116,
            player,
        );
        let ids = names.map(|name| put(&mut state, player, name, Zone::Battlefield));
        (state, ids)
    }

    fn cost(name: &str) -> Cost {
        CARD_DEFS[card_id_by_name(name).unwrap() as usize].cost
    }

    #[test]
    fn island_pays_blue_and_generic_before_a_dual_in_either_seat_or_order() {
        let brain = cost("Brainstorm");
        let cycle = Cost {
            generic: 1,
            ..Cost::zero()
        };
        for seat in [PlayerId::P0, PlayerId::P1] {
            for name in ["Azorius Guildgate", "Idyllic Beachfront"] {
                for order in [[name, "Island"], ["Island", name]] {
                    let (state, ids) = table(seat, order);
                    let [dual, island] = if order[0] == name {
                        ids
                    } else {
                        [ids[1], ids[0]]
                    };
                    let mut hand = state.clone();
                    let lorien = put(&mut hand, seat, "Lorien Revealed", Zone::Hand);
                    // Check the spell, resolution-time, ordinary and hand ability paths.
                    for plan in [
                        plan_spell_mana_total_v1(brain.pips, 0, seat, &state, false, &[], 0),
                        can_pay_owned(brain.pips, 0, seat, &state),
                        can_pay(&brain, 0, seat, &state),
                        plan_activation_mana_v1(&cycle, 0, seat, &hand, lorien, &[]),
                    ] {
                        let plan = plan.unwrap();
                        assert_eq!(plan.taps, [(island, U)]);
                        let mut after = state.clone();
                        pay_plan(&mut after, seat, &plan);
                        assert!(
                            after.objects.get(island).tapped && !after.objects.get(dual).tapped
                        );
                        let cat = can_pay(&cost("Sacred Cat"), 0, seat, &after).unwrap();
                        assert_eq!(cat.taps, [(dual, W)]);
                    }
                    let two = can_pay(&cost("Counterspell"), 0, seat, &state).unwrap();
                    assert_eq!(two.taps, ids.map(|id| (id, U)));
                    let white = can_pay(&cost("Journey to Nowhere"), 0, seat, &state).unwrap();
                    assert!(white.taps.contains(&(dual, W)));
                    assert!(white.taps.contains(&(island, U)));
                    assert!(can_pay_excluding_sources(
                        &cost("Counterspell"),
                        0,
                        seat,
                        &state,
                        &[island]
                    )
                    .is_none());
                    let reserved =
                        can_pay_excluding_sources(&brain, 0, seat, &state, &[island]).unwrap();
                    assert_eq!(reserved.taps, [(dual, U)]);
                    let ps = &mut hand.players[seat.index()];
                    ps.mana_pool[U.pool_index()] = 1;
                    let float = can_pay(&brain, 0, seat, &hand).unwrap();
                    assert!(float.taps.is_empty());
                    assert_eq!(float.pool_used[U.pool_index()], 1);
                }
            }
        }
    }

    #[test]
    fn only_exchange_if_the_live_dual_can_cover_the_saved_color() {
        let p = PlayerId::P0;
        let generic = Cost {
            generic: 1,
            ..Cost::zero()
        };
        for (gate, basic, color) in [("Sea Gate", "Mountain", R), ("Citadel Gate", "Island", U)] {
            let (mut state, [dual, single]) = table(p, [gate, basic]);
            for choice in [None, Some(B), Some(color)] {
                state.objects.get_mut(dual).v4.chosen_color = choice;
                let paid = can_pay(&generic, 0, p, &state).unwrap();
                if choice == Some(color) {
                    assert_eq!(paid.taps, [(single, color)]);
                } else {
                    assert_eq!(paid.taps[0].0, dual);
                }
            }
        }
        for other in ["Great Furnace", "Basilisk Gate", "Heap Gate"] {
            let (state, [first, _, _]) = table(p, ["Mistvault Bridge", "Mistvault Bridge", other]);
            let plan = can_pay(&generic, 0, p, &state).unwrap();
            assert_eq!(plan.taps[0].0, first);
        }
        let (state, [bridge, _]) = table(p, ["Slagwoods Bridge", "Llanowar Elves"]);
        assert_eq!(can_pay(&generic, 0, p, &state).unwrap().taps[0].0, bridge);
        let (state, [_, blue]) = table(p, ["Mistvault Bridge", "Seat of the Synod"]);
        assert_eq!(can_pay(&generic, 0, p, &state).unwrap().taps, [(blue, U)]);
    }

    #[test]
    fn spend_a_sacrificed_bridge_before_the_furnace_for_activations_and_spells() {
        let player = PlayerId::P0;
        for activated in [true, false] {
            for order in [
                ["Drossforge Bridge", "Great Furnace"],
                ["Great Furnace", "Drossforge Bridge"],
            ] {
                let (mut state, ids) = table(player, order);
                let bridge = ids[usize::from(order[1] == "Drossforge Bridge")];
                let furnace = ids[usize::from(order[1] == "Great Furnace")];
                state.step = Step::Main1;
                state.active_player = player;
                state.priority_player = player;
                if activated {
                    let source = put(&mut state, player, "Makeshift Munitions", Zone::Battlefield);
                    engine::step(&mut state, Action::ActivateAbility(source, 0)).unwrap();
                    assert!(matches!(
                        engine::advance_until_decision(&mut state),
                        Decision::ChooseTargets { .. }
                    ));
                    engine::step(
                        &mut state,
                        Action::ChooseTarget(Target::Player(PlayerId::P1)),
                    )
                    .unwrap();
                } else {
                    // Reckoner's Bargain costs {1}{B}. Black is already floating.
                    state.players[player.index()].mana_pool[B.pool_index()] = 1;
                    let spell = put(&mut state, player, "Reckoner's Bargain", Zone::Hand);
                    engine::step(&mut state, Action::CastSpell(spell)).unwrap();
                }
                assert!(matches!(
                    engine::advance_until_decision(&mut state),
                    Decision::ChooseCostTargets { .. }
                ));
                engine::step(&mut state, Action::ChooseCostTarget(bridge)).unwrap();
                engine::advance_until_decision(&mut state);
                assert_eq!(state.objects.get(bridge).zone, Zone::Graveyard);
                assert!(!state.objects.get(furnace).tapped);
                assert_eq!(state.players[player.index()].mana_pool, [0; 6]);
                assert_eq!(state.stack.len(), 1);
            }
        }
    }

    #[test]
    fn bargain_spends_a_departing_seat_even_when_the_initial_plan_uses_only_black() {
        for p in [PlayerId::P0, PlayerId::P1] {
            let mut names = [
                "Mistvault Bridge",
                "Drossforge Bridge",
                "Vault of Whispers",
                "Great Furnace",
                "Seat of the Synod",
            ];
            for _ in 0..names.len() {
                let (mut state, ids) = table(p, names);
                let find = |name: &str| ids[names.iter().position(|&n| n == name).unwrap()];
                let seat = find("Seat of the Synod");
                if names[0] == "Mistvault Bridge" {
                    let raw = solve(
                        &cost("Reckoner's Bargain"),
                        0,
                        [0; 6],
                        &gather_sources(p, &state),
                    )
                    .unwrap();
                    assert_eq!(raw.taps, [(ids[0], B), (ids[1], B)]);
                }
                state.step = Step::Main1;
                state.active_player = p;
                state.priority_player = p;
                let spell = put(&mut state, p, "Reckoner's Bargain", Zone::Hand);
                engine::step(&mut state, Action::CastSpell(spell)).unwrap();
                assert!(matches!(
                    engine::advance_until_decision(&mut state),
                    Decision::ChooseCostTargets { .. }
                ));
                engine::step(&mut state, Action::ChooseCostTarget(seat)).unwrap();
                engine::advance_until_decision(&mut state);
                assert_eq!(state.objects.get(seat).zone, Zone::Graveyard);
                assert!(state.objects.get(find("Vault of Whispers")).tapped);
                for name in ["Mistvault Bridge", "Drossforge Bridge", "Great Furnace"] {
                    assert!(!state.objects.get(find(name)).tapped, "{name} in {names:?}");
                }
                assert_eq!(state.players[p.index()].mana_pool, [0; 6]);
                assert_eq!(state.stack.len(), 1);
                names.rotate_left(1);
            }
        }
    }

    #[test]
    fn two_departures_can_share_required_colors_without_spending_another_land() {
        let p = PlayerId::P0;
        let (state, [ub, black, blue]) = table(
            p,
            ["Mistvault Bridge", "Vault of Whispers", "Seat of the Synod"],
        );
        let sources = gather_sources(p, &state);
        let cost = Cost {
            pips: &[Pip::Colored(U), Pip::Colored(B)],
            ..Cost::zero()
        };
        let mut plan = solve(&cost, 0, [0; 6], &sources[..2]).unwrap();
        assert!(plan.taps.contains(&(ub, U)) && plan.taps.contains(&(black, B)));
        prefer_single_color(&state, &sources, cost.pips, &[ub, blue], &mut plan);
        assert_eq!(plan.taps.len(), 2);
        assert!(plan.taps.contains(&(ub, B)) && plan.taps.contains(&(blue, U)));

        // A single-color land may cover a generic cost even without a dual.
        let (state, [red, blue]) = table(p, ["Great Furnace", "Seat of the Synod"]);
        let sources = gather_sources(p, &state);
        let generic = Cost {
            generic: 1,
            ..Cost::zero()
        };
        let mut plan = solve(&generic, 0, [0; 6], &sources).unwrap();
        assert_eq!(plan.taps, [(red, R)]);
        prefer_single_color(&state, &sources, &[], &[blue], &mut plan);
        assert_eq!(plan.taps, [(blue, U)]);
        let red_cost = Cost {
            pips: &[Pip::Colored(R)],
            ..Cost::zero()
        };
        let mut plan = solve(&red_cost, 0, [0; 6], &sources).unwrap();
        prefer_single_color(&state, &sources, red_cost.pips, &[blue], &mut plan);
        assert_eq!(plan.taps, [(red, R)]);
    }

    #[test]
    fn joint_generic_payment_keeps_blue_and_preserves_mandatory_pips() {
        let p = PlayerId::P1;
        let (mut state, [ub, br, black, red]) = table(
            p,
            [
                "Mistvault Bridge",
                "Drossforge Bridge",
                "Vault of Whispers",
                "Great Furnace",
            ],
        );
        let required = can_pay_owned(&[Pip::Colored(U)], 1, p, &state).unwrap();
        assert!(required.taps.contains(&(ub, U)));
        assert!(required.taps.contains(&(black, B)) || required.taps.contains(&(red, R)));
        let cost = cost("Ichor Wellspring");
        let plan =
            plan_spell_mana_total_v1(cost.pips, u32::from(cost.generic), p, &state, false, &[], 0)
                .unwrap();
        assert!(plan.taps.contains(&(black, B)));
        assert!(plan.taps.contains(&(red, R)));
        pay_plan(&mut state, p, &plan);
        assert!(!state.objects.get(ub).tapped && !state.objects.get(br).tapped);
        assert_eq!(
            can_pay_owned(&[Pip::Colored(U)], 0, p, &state)
                .unwrap()
                .taps,
            [(ub, U)]
        );
    }

    #[test]
    fn ordinary_payments_preserve_affordability_and_required_colors() {
        let p = PlayerId::P1;
        const COSTS: &[&[Pip]] = &[
            &[],
            &[Pip::Colored(W)],
            &[Pip::Colored(U)],
            &[Pip::Colored(R)],
            &[Pip::Colored(W), Pip::Colored(U)],
            &[Pip::Colored(U), Pip::Colored(U)],
            &[Pip::Hybrid(W, U)],
            &[Pip::Phyrexian(U)],
        ];
        for a in ["Azorius Guildgate", "Island", "Mistvault Bridge"] {
            for b in ["Mountain", "Island", "Vault of Whispers"] {
                let (mut state, _) = table(p, [a, b, "Idyllic Beachfront", "Island"]);
                for floating in [0, 1] {
                    state.players[p.index()].mana_pool[U.pool_index()] = floating;
                    let pool = state.players[p.index()].mana_pool;
                    let sources = gather_sources(p, &state);
                    for &pips in COSTS {
                        for generic in 0..=5 {
                            let c = Cost {
                                pips,
                                generic,
                                x_count: 0,
                            };
                            let before = solve(&c, 0, pool, &sources);
                            let after = can_pay(&c, 0, p, &state);
                            assert_eq!(before.is_some(), after.is_some());
                            let (Some(old), Some(new)) = (before, after) else {
                                continue;
                            };
                            if !pips.iter().all(|pip| matches!(pip, Pip::Colored(_))) {
                                assert_eq!(old, new);
                                continue;
                            }
                            assert_eq!(old.taps.len(), new.taps.len());
                            assert_eq!(old.pool_used, new.pool_used);
                            let mut paid = new.pool_used;
                            for (i, &(id, color)) in new.taps.iter().enumerate() {
                                assert!(!new.taps[..i].iter().any(|(other, _)| *other == id));
                                assert!(sources
                                    .iter()
                                    .any(|s| s.id == id && s.choices.contains(&color)));
                                paid[color.pool_index()] += 1;
                            }
                            for pip in pips {
                                let Pip::Colored(color) = pip else {
                                    unreachable!()
                                };
                                let count = &mut paid[color.pool_index()];
                                assert!(*count > 0);
                                *count -= 1;
                            }
                            assert_eq!(paid.into_iter().sum::<u8>(), generic);
                        }
                    }
                }
            }
        }
    }
}
