//! A private engine command. It never accepts positions or model inputs
//! from the caller. Only the live game's bot may request its current pick.
use super::*;
use crate::regret_census_v1::stage4a::fast::Fast;

impl SpellbenchBridgeServerV1 {
    pub fn enable_basilisk_fast(&mut self, config: &str) -> Result<(), &'static str> {
        if !self.london_human || self.game.is_some() || self.fast.is_some() {
            return Err("Fast requires a fresh London human server");
        }
        self.fast = Some(Box::new(Fast::load(config)?));
        Ok(())
    }

    pub(super) fn handle_private_fast(
        &mut self,
        request_id: &str,
        game_id: &str,
        step: u64,
        search_budget_ms: Option<u32>,
    ) -> Value {
        let reject =
            |message| error_response_value_v1(Some(request_id), "malformed_request", message);
        let (Some(fast), Some(game)) = (self.fast.as_mut(), self.game.as_ref()) else {
            return reject("Fast is not configured for this game");
        };
        if game.game_id != game_id || game.terminal_sent || !game.flat_v7 {
            return reject("Fast requires the active London game");
        }
        let RlSessionResponseV1::Decision(root) = game.session.current_response() else {
            return reject("Fast requires a pending decision");
        };
        if root.step != step {
            return reject("Fast step mismatch");
        }
        let Some(lockstep) = game.flat_v4.as_ref() else {
            return reject("Fast requires native rows");
        };
        let Ok(candidate_id) = fast.answer(
            lockstep.fast_session(),
            step,
            &game.flat_v4_rows,
            search_budget_ms,
        ) else {
            return reject("Fast requires the configured bot's turn and a valid policy decision");
        };
        json!({
            "protocol": SPELLBENCH_PROTOCOL_V1, "response_type": "private_fast",
            "request_id": request_id, "game_id": game_id, "step": step,
            "seat": if fast.focal.0 == 0 { "p0" } else { "p1" },
            "candidate_id": candidate_id, "model_state_sha256": fast.digest, "counters": fast.stats,
        })
    }
}
