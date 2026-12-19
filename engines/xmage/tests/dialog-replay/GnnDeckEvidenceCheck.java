package spellbench.kit.xmage;

import spellbench.kit.core.Json;
import spellbench.kit.core.Sampler;

import java.util.Arrays;
import java.util.Collections;
import java.util.Map;

/** The graph bridge conditions search, combat and replay on this game's permitted observations. */
public final class GnnDeckEvidenceCheck {
    private static Map<String, Object> deck(String name) {
        return Json.map("name", name, "decklist", Collections.singletonList(Json.map("name", name, "count", 40L)));
    }

    private static Map<String, Object> observation(String reveal) {
        return Json.map("viewer", "p0", "players", Arrays.asList(
                Json.map("seat", "p0", "hand_count", 0L, "library_count", 40L),
                Json.map("seat", "p1", "hand_count", 7L, "library_count", 33L)),
                "known", reveal == null ? Collections.emptyList() : Collections.singletonList(
                        Json.map("owner_seat", "p1", "zone", "hand", "object_id", "shown",
                                "card_name", reveal, "how", "revealed")));
    }

    private static Map<String, Object> request(String operation, String local, String current) {
        return Json.map("operation", operation, "game_start", Json.map("seat", "p0", "agent_seed", 9L,
                "own_deck", deck("Island"), "opponent_deck", null,
                "rules", Json.map("opponent_decklist", "hidden", "card_name_domain",
                        Json.map("names", Arrays.asList("Island", "Forest"))),
                Sampler.DECK_POOL_KEY, Arrays.asList(deck("Island"), deck("Forest"))),
                "prior_observations", local == null ? Collections.emptyList() : Collections.singletonList(observation(local)),
                "decision", Json.map("observation", observation(current)));
    }

    private static Sampler.Sample bind(GnnDeckEvidence evidence, Map<String, Object> record, int candidates) {
        String before = Json.canonical(record.get("decision"));
        evidence.bind(record);
        if (Json.arr(record, Sampler.DECK_CANDIDATES_KEY).size() != candidates
                || !before.equals(Json.canonical(record.get("decision")))) throw new AssertionError("bad evidence");
        // An earlier replay anchor has no reveal. It must still use the candidates through the callback.
        return MageZeroSearchMain.sample(record, observation(null), KitRandom.installBoot());
    }

    public static void main(String[] args) {
        GnnDeckEvidence game = new GnnDeckEvidence();
        Sampler.Sample a = bind(game, request("search", "Forest", null), 1);
        Sampler.Sample b = bind(game, request("combat", null, null), 1);
        Sampler.Sample c = bind(new GnnDeckEvidence(), request("search", null, "Forest"), 1);
        for (Sampler.Sample sample : Arrays.asList(a, b, c)) {
            if (!"Forest".equals(sample.seats.get("p1").sampledList)) throw new AssertionError("lost reveal");
        }
        Sampler.Sample none = bind(game, request("search", null, "Island"), 0);
        if (!none.flags.contains("approximate:hidden_list_pool_none_fit:p1")) throw new AssertionError("lost empty set");
        bind(new GnnDeckEvidence(), request("search", null, null), 2);
        Map<String, Object> wrong = request("search", "Forest", null);
        Json.obj(Json.arr(wrong, "prior_observations").get(0)).put("viewer", "p1");
        try {
            game.bind(wrong);
            throw new AssertionError("accepted the other viewer");
        } catch (IllegalArgumentException expected) {
            if (!expected.getMessage().contains("viewer")) throw expected;
        }
        Map<String, Object> forged = request("search", null, null);
        forged.put(Sampler.DECK_CANDIDATES_KEY, Collections.singletonList(1L));
        try {
            game.bind(forged);
            throw new AssertionError("accepted supplied deck indexes");
        } catch (IllegalArgumentException expected) {
            if (!expected.getMessage().contains("candidates")) throw expected;
        }
    }
}
