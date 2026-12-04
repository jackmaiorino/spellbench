package spellbench.kit.core;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;

/**
 * XMage-free checks for hidden opponent lists (spec 12.2, spellbench#349): the sampler draws the other seat's list
 * from the public deck pool, among the decks that hold every card the viewer has seen of that seat; the true list is
 * never an input (counterfactual invariance); visible lists and pool-less agents behave as before; the front adds the
 * pool to the runner's game_start only when the list is hidden; and the pool is part of an entry's identity. Prints
 * one JSON line per check and a verdict.
 *
 *   java -cp kit-core.jar spellbench.kit.core.HiddenListCheck
 */
public final class HiddenListCheck {

    private static final List<Map<String, Object>> results = new ArrayList<>();

    private HiddenListCheck() {
    }

    static void check(String id, boolean pass, Object detail) {
        Map<String, Object> m = Json.map("check", id, "pass", pass, "detail", detail);
        results.add(m);
        System.out.println(Json.canonical(m));
    }

    static final Map<String, Object> OWN = SliceCore.deck("own", "Forest", 20L);
    // A and D hold one Island and two Shocks; B holds one Shock; C holds neither
    static final Map<String, Object> A = SliceCore.deck("A", "Island", 10L, "Mountain", 8L, "Shock", 2L);
    static final Map<String, Object> B = SliceCore.deck("B", "Island", 12L, "Shock", 1L, "Swamp", 7L);
    static final Map<String, Object> C = SliceCore.deck("C", "Forest", 10L, "Plains", 10L);
    static final Map<String, Object> D = SliceCore.deck("D", "Island", 8L, "Mountain", 8L, "Shock", 4L);

    /** A world's sampler stream as the kit derives it (java.util.Random's first draws from small seeds correlate). */
    static Random rng(long seed) {
        return Seeds.stream(Seeds.worldSeed(Seeds.gameKey(seed), 0, 0), "sampler", 0);
    }

    static List<Object> pool() {
        return new ArrayList<Object>(Arrays.asList(A, B, C, D));
    }

    static List<Object> domain() {
        return new ArrayList<Object>(Arrays.asList("Forest", "Island", "Mountain", "Plains", "Shock", "Swamp"));
    }

    /** The game_start the host sends p0 when p1's list is hidden: it is the same whatever p1's true list. */
    static Map<String, Object> hiddenStart(List<Object> pool) {
        Map<String, Object> gs = Json.map("own_deck", OWN, "opponent_deck", null,
                "rules", Json.map("opponent_decklist", "hidden", "card_name_domain", Json.map("names", domain())));
        if (pool != null) {
            gs.put(Sampler.DECK_POOL_KEY, pool);
        }
        return gs;
    }

    /** p0 has seen one Island on p1's battlefield and two Shocks in p1's graveyard; p1 holds 5 cards, 12 in library. */
    static Map<String, Object> observation(List<Object> known) {
        List<Object> bf = new ArrayList<>();
        bf.add(SliceCore.rec("o-i1", "Island", "p1", "battlefield", false));
        List<Object> gy = new ArrayList<>();
        gy.add(SliceCore.rec("o-s1", "Shock", "p1", "graveyard", false));
        gy.add(SliceCore.rec("o-s2", "Shock", "p1", "graveyard", false));
        return Json.map("viewer", "p0", "players", Arrays.asList(
                SliceCore.player("p0", 0, 20, new ArrayList<>(), new ArrayList<>(), new ArrayList<>()),
                SliceCore.player("p1", 5, 12, null, bf, gy)), "stack", new ArrayList<>(), "known", known);
    }

    static Map<String, Integer> physical(Sampler.SeatSample p1) {
        Map<String, Integer> all = new TreeMap<>();
        for (Sampler.Slot sl : p1.hand) {
            all.merge(sl.name, 1, Integer::sum);
        }
        for (Sampler.Slot sl : p1.library) {
            all.merge(sl.name, 1, Integer::sum);
        }
        all.merge("Island", 1, Integer::sum);
        all.merge("Shock", 2, Integer::sum);
        return all;
    }

    public static void main(String[] args) throws Exception {
        drawsFittingDecks();
        pinsNarrowThePool();
        noDeckFits();
        counterfactualInvariance();
        withoutPoolUnchanged();
        visibleIgnoresPool();
        frontAddsPoolOnlyWhenHidden();
        poolIsPartOfTheIdentity();
        boolean all = true;
        for (Map<String, Object> r : results) {
            all &= Boolean.TRUE.equals(r.get("pass"));
        }
        System.out.println(Json.canonical(Json.map("verdict", all ? "PASS" : "FAIL", "checks", (long) results.size())));
    }

    static void drawsFittingDecks() {
        Map<String, Object> gs = hiddenStart(pool());
        Map<String, Object> obs = observation(new ArrayList<>());
        Set<String> drawn = new TreeSet<>();
        boolean ok = true;
        Map<String, Map<String, Object>> byName = new HashMap<>();
        byName.put("A", A);
        byName.put("D", D);
        for (int seed = 0; seed < 200; seed++) {
            Sampler.Sample s = Sampler.sample(gs, obs, rng(seed));
            Sampler.SeatSample p1 = s.seats.get("p1");
            drawn.add(p1.sampledList);
            Map<String, Object> list = byName.get(p1.sampledList);
            ok &= list != null && p1.listCandidates == 2 && p1.deficit == 0 && p1.surplus == 0
                    && s.flags.contains("approximate:hidden_list_pool:p1:2/4")
                    && physical(p1).equals(new TreeMap<>(Sampler.counts(list)));
        }
        check("hidden.pool.draws_only_fitting_decks", ok && drawn.equals(new TreeSet<>(Arrays.asList("A", "D"))),
                Json.map("drawn", new ArrayList<Object>(drawn)));
    }

    static void pinsNarrowThePool() {
        List<Object> known = new ArrayList<>();
        known.add(Json.map("owner_seat", "p1", "zone", "hand", "card_name", "Shock", "object_id", "o-look",
                "position_from_top", null, "position_from_bottom", null, "how", "revealed"));
        known.add(Json.map("owner_seat", "p1", "zone", "hand", "card_name", "Shock", "object_id", "o-look2",
                "position_from_top", null, "position_from_bottom", null, "how", "revealed"));
        boolean ok = true;
        for (int seed = 0; seed < 50; seed++) {
            Sampler.Sample s = Sampler.sample(hiddenStart(pool()), observation(known), rng(seed));
            ok &= "D".equals(s.seats.get("p1").sampledList) && s.flags.contains("approximate:hidden_list_pool:p1:1/4");
        }
        check("hidden.pool.known_pins_condition_the_draw", ok, null);
    }

    static void noDeckFits() {
        List<Object> known = new ArrayList<>();
        known.add(Json.map("owner_seat", "p1", "zone", "hand", "card_name", "Swamp", "object_id", "o-look",
                "position_from_top", null, "position_from_bottom", null, "how", "revealed"));
        Sampler.Sample s = Sampler.sample(hiddenStart(pool()), observation(known), rng(4));
        Sampler.SeatSample p1 = s.seats.get("p1");
        check("hidden.pool.none_fit_falls_back_to_domain", p1.sampledList == null
                        && s.flags.contains("approximate:hidden_list_pool_none_fit:p1")
                        && s.flags.contains("approximate:hidden_list_domain_uniform:p1"),
                Json.map("flags", new ArrayList<Object>(s.flags)));
    }

    /**
     * Counterfactual invariance: p1's true list (A or D) changes nothing p0 receives or samples. The host sends the
     * same game_start whatever the true list, so with the observation and the sampler seed held fixed the worlds are
     * byte-identical. Control: had the true list been sent (visible), the worlds would differ.
     */
    static void counterfactualInvariance() {
        Map<String, Object> obs = observation(new ArrayList<>());
        boolean same = true;
        boolean controlDiffers = false;
        for (int seed = 0; seed < 50; seed++) {
            Map<String, Object> trueA = hiddenStart(pool());
            Map<String, Object> trueD = hiddenStart(pool());
            same &= Json.canonical(trueA).equals(Json.canonical(trueD))
                    && Json.canonical(Sampler.sample(trueA, obs, rng(seed)).json())
                    .equals(Json.canonical(Sampler.sample(trueD, obs, rng(seed)).json()));
            Map<String, Object> visA = Json.map("own_deck", OWN, "opponent_deck", A, "rules", Json.map("opponent_decklist", "visible"));
            Map<String, Object> visD = Json.map("own_deck", OWN, "opponent_deck", D, "rules", Json.map("opponent_decklist", "visible"));
            controlDiffers |= !Json.canonical(Sampler.sample(visA, obs, rng(seed)).json())
                    .equals(Json.canonical(Sampler.sample(visD, obs, rng(seed)).json()));
        }
        check("hidden.counterfactual.true_list_changes_nothing", same && controlDiffers,
                Json.map("identical", same, "control_differs", controlDiffers));
    }

    static void withoutPoolUnchanged() {
        Sampler.Sample s = Sampler.sample(hiddenStart(null), observation(new ArrayList<>()), rng(2));
        Sampler.SeatSample p1 = s.seats.get("p1");
        boolean ok = p1.sampledList == null && s.flags.equals(Arrays.asList("approximate:hidden_list_domain_uniform:p1"))
                && !p1.json().containsKey("sampled_list");
        check("hidden.no_pool.domain_uniform_as_before", ok, Json.map("flags", new ArrayList<Object>(s.flags)));
    }

    static void visibleIgnoresPool() {
        Map<String, Object> obs = observation(new ArrayList<>());
        boolean ok = true;
        for (int seed = 0; seed < 20; seed++) {
            Map<String, Object> plain = Json.map("own_deck", OWN, "opponent_deck", A, "rules", Json.map("opponent_decklist", "visible"));
            Map<String, Object> withPool = Json.map("own_deck", OWN, "opponent_deck", A, "rules", Json.map("opponent_decklist", "visible"),
                    Sampler.DECK_POOL_KEY, pool());
            ok &= Json.canonical(Sampler.sample(plain, obs, rng(seed)).json())
                    .equals(Json.canonical(Sampler.sample(withPool, obs, rng(seed)).json()));
        }
        check("visible.pool_is_ignored", ok, null);
    }

    static void frontAddsPoolOnlyWhenHidden() {
        Map<String, Object> hidden = Json.map("request_type", "game_start", "protocol", "spellbench/v2", "request_id", "r",
                "own_deck", OWN, "opponent_deck", null);
        Map<String, Object> visible = Json.map("request_type", "game_start", "protocol", "spellbench/v2", "request_id", "r",
                "own_deck", OWN, "opponent_deck", A);
        Map<String, Object> h = Front.runnerGameStart(hidden, pool());
        Map<String, Object> v = Front.runnerGameStart(visible, pool());
        Map<String, Object> none = Front.runnerGameStart(hidden, null);
        boolean ok = Json.canonical(h.get(Sampler.DECK_POOL_KEY)).equals(Json.canonical(pool()))
                && !v.containsKey(Sampler.DECK_POOL_KEY) && !none.containsKey(Sampler.DECK_POOL_KEY)
                && !h.containsKey("request_id") && !hidden.containsKey(Sampler.DECK_POOL_KEY);
        check("front.pool_only_for_hidden_lists", ok, null);
    }

    static void poolIsPartOfTheIdentity() throws Exception {
        File f = File.createTempFile("kit-deck-pool", ".json");
        f.deleteOnExit();
        Files.write(f.toPath(), Json.canonical(Json.map("schema", "spellbench-kit-deck-pool/v1", "decks", pool()))
                .getBytes(StandardCharsets.UTF_8));
        Map<String, String> opts = new LinkedHashMap<>();
        Map<String, Object> plain = Entries.configure("mad7-s7", opts);
        opts.put("deck-pool", f.getPath());
        Map<String, Object> pooled = Entries.configure("mad7-s7", opts);
        Map<String, Object> hl = Json.obj(pooled, "hidden_list");
        boolean ok = plain.get("name").equals(pooled.get("name")) && !plain.containsKey("hidden_list")
                && !Entries.version(plain).equals(Entries.version(pooled)) && hl != null
                && Json.num(hl, "decks", 0) == 4 && !pooled.containsKey("overridden");
        boolean refused = false;
        Files.write(f.toPath(), "{\"schema\":\"other\",\"decks\":[]}".getBytes(StandardCharsets.UTF_8));
        try {
            Entries.configure("mad7-s7", opts);
        } catch (IllegalArgumentException e) {
            refused = true;
        }
        check("entries.pool_in_identity", ok && refused, Json.map("plain", Entries.version(plain),
                "pooled", Entries.version(pooled), "malformed_refused", refused));
    }
}
