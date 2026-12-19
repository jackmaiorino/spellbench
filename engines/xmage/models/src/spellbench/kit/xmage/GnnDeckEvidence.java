package spellbench.kit.xmage;

import spellbench.kit.core.Json;
import spellbench.kit.core.Sampler;
import spellbench.kit.core.VisibleNames;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** One seat's permitted evidence for the lifetime of one private graph bridge (one game). */
final class GnnDeckEvidence {
    private final Map<String, String> origins = new LinkedHashMap<>();
    private Map<String, Object> start;
    private Sampler.Evidence evidence;

    void bind(Map<String, Object> record) {
        Map<String, Object> game = Json.obj(record, "game_start");
        if (record.containsKey(Sampler.DECK_CANDIDATES_KEY)) {
            throw new IllegalArgumentException("deck candidates must be computed by the bridge");
        }
        if (start == null) {
            start = Json.obj(Json.copy(game));
            evidence = Sampler.Evidence.forGame(start);
        } else if (!start.equals(game)) {
            throw new IllegalArgumentException("game_start changed during graph search");
        }
        if (evidence == null) {
            Map<String, Object> rules = Json.obj(game, "rules");
            if (game.containsKey(Sampler.DECK_POOL_KEY) || record.containsKey("prior_observations")
                    || (rules != null && "hidden".equals(rules.get("opponent_decklist")))) {
                throw new IllegalArgumentException("graph deck evidence requires a hidden list and a public pool");
            }
            return;
        }
        if (!(record.get("prior_observations") instanceof List)) {
            throw new IllegalArgumentException("missing local observation history");
        }
        for (Object observation : Json.arr(record, "prior_observations")) observe(Json.obj(observation));
        observe(Json.obj(Json.obj(record, "decision"), "observation"));
        // Replay samples the anchor using evidence through the current callback, just like the kit.
        // An empty set means no list fits. A missing set would sample from the snapshot alone.
        record.put(Sampler.DECK_CANDIDATES_KEY, evidence.candidates());
    }

    private void observe(Map<String, Object> observation) {
        if (!Json.str(start, "seat").equals(Json.str(observation, "viewer"))) {
            throw new IllegalArgumentException("deck evidence belongs to another viewer");
        }
        VisibleNames.observe(observation, origins);
        evidence.observe(observation, origins);
    }
}
