//! Automatic payment tie-break for the portable player. Keep the native
//! solver's legality, reservations, floating mana and tap count intact.
use super::{GameState, ManaColor, ManaColorSetV1, ManaSource, PaymentPlan, Pip};
use crate::card_def::{CardType, CARD_DEFS};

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

/// Replace a planned dual tap only with an available one-color land that
/// the dual could stand in for later. For example, an Island can stand in
/// for a Guildgate paying blue. An unrelated Mountain cannot, even for {1}.
pub(super) fn prefer_single_color(
    state: &GameState,
    sources: &[ManaSource],
    pips: &[Pip],
    plan: &mut PaymentPlan,
) {
    if plan.taps.is_empty()
        || plan.taps.len() >= sources.len()
        || !sources.iter().any(|s| s.choices.len() == 2)
        || sources.iter().any(|s| s.yield_per_tap != 1)
        || plan.life_paid != 0
        || plan.surplus != [0; 6]
    {
        return;
    }

    // Only a color paid in excess of its printed requirements can change.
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
    for i in (0..plan.taps.len()).rev() {
        let (paid, color) = plan.taps[i];
        let Some(dual) = sources.iter().find(|s| s.id == paid) else {
            continue;
        };
        if dual.choices.len() != 2 || !ordinary_land(state, dual) {
            continue;
        }
        let replacement = sources
            .iter()
            .filter_map(|s| {
                let &[one] = s.choices.as_slice() else {
                    return None;
                };
                (dual.choices.contains(&one)
                    && (one == color || extra[color.pool_index()] > 0)
                    && !plan.taps.iter().any(|(id, _)| *id == s.id)
                    && ordinary_land(state, s))
                .then_some((s.id, one))
            })
            .min_by_key(|&(_, one)| one != color);
        if let Some((id, one)) = replacement {
            plan.taps[i] = (id, one);
            extra[color.pool_index()] -= 1;
            extra[one.pool_index()] += 1;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::card_def::card_id_by_name;
    use crate::engine::pay_plan;
    use crate::ids::{ObjectId, PlayerId};
    use crate::mana::{
        can_pay, can_pay_excluding_sources, can_pay_owned, gather_sources, plan_activation_mana_v1,
        plan_spell_mana_total_v1, solve, Cost,
    };
    use crate::policy_observation_v6::tests::put;
    use crate::state::Zone;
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
        for (gate, basic, color) in [("Sea Gate", "Plains", W), ("Citadel Gate", "Island", U)] {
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
            for b in ["Plains", "Island", "Great Furnace"] {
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
