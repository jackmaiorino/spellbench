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
        if (args.length == 2 && "opening".equals(args[0])) {
            openingSizes(Entries.loadDeckPool(args[1]));
        } else if (args.length == 2 && "counterfactual".equals(args[0])) {
            counterfactualInvariance(Json.parseObject(new String(Files.readAllBytes(new File(args[1]).toPath()),
                    StandardCharsets.UTF_8)));
        } else {
            coreChecks();
        }
        boolean all = true;
        for (Map<String, Object> r : results) {
            all &= Boolean.TRUE.equals(r.get("pass"));
        }
        System.out.println(Json.canonical(Json.map("verdict", all ? "PASS" : "FAIL", "checks", (long) results.size())));
    }

    private static void coreChecks() throws Exception {
        drawsFittingDecks();
        pinsNarrowThePool();
        noDeckFits();
        remembersSimultaneousMultiplicity();
        renamedCardThroughFront();
        openingCountsPhysicalCardsByOwner();
        matchesFaces();
        withoutPoolUnchanged();
        visibleIgnoresPool();
        frontAddsPoolOnlyWhenHidden();
        poolIsPartOfTheIdentity();
        malformedPoolShapes();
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

    static void counterfactualInvariance(Map<String, Object> fixture) {
        List<Object> pool = Json.arr(fixture, "pool");
        List<Object> hidden = Json.arr(fixture, "hidden");
        List<Object> visible = Json.arr(fixture, "visible");
        boolean ok = true;
        for (int seed = 0; seed < 50; seed++) {
            Sampler.Sample left = sampleArm(hidden.get(0), pool, seed);
            Sampler.Sample right = sampleArm(hidden.get(1), pool, seed);
            ok &= left.seats.get("p1").listCandidates == 3 && Json.canonical(left.json()).equals(Json.canonical(right.json()));
            ok &= Json.canonical(sampleArm(hidden.get(0), null, seed).json())
                    .equals(Json.canonical(sampleArm(hidden.get(1), null, seed).json()));
            ok &= !Json.canonical(sampleArm(visible.get(0), pool, seed).json())
                    .equals(Json.canonical(sampleArm(visible.get(1), pool, seed).json()));
        }
        check("hidden.counterfactual.true_list_changes_nothing", ok, null);
    }

    private static Sampler.Sample sampleArm(Object arm, List<Object> pool, int seed) {
        List<Object> messages = Json.arr(arm);
        Map<String, Object> start = Json.obj(Json.arr(messages.get(0)).get(1));
        Map<String, Object> choose = Json.obj(Json.arr(messages.get(1)).get(1));
        return Sampler.sample(Front.runnerGameStart(start, pool),
                Json.obj(Json.obj(choose, "decision"), "observation"), rng(seed));
    }

    private static Map<String, Object> opening(int hand, int library, List<Object> known) {
        return Json.map("viewer", "p0", "players", Arrays.asList(
                SliceCore.player("p0", 0, 20, new ArrayList<>(), new ArrayList<>(), new ArrayList<>()),
                SliceCore.player("p1", hand, library, null, new ArrayList<>(), new ArrayList<>())),
                "stack", new ArrayList<>(), "known", known);
    }

    private static void openingSizes(List<Object> pool) {
        int[] sizes = {40, 41, 49};
        int[] candidates = {14, 1, 1};
        for (int i = 0; i < sizes.length; i++) {
            int size = sizes[i];
            Map<String, Object> start = hiddenStart(pool);
            Sampler.Evidence evidence = Sampler.Evidence.forGame(start);
            evidence.observe(opening(7, size - 7, new ArrayList<>()));
            boolean ok = true;
            for (int seed = 0; seed < 30; seed++) {
                // After a London mulligan, the bottomed cards are part of the library.
                int hand = seed % 2 == 0 ? 7 : 6;
                Sampler.SeatSample p1 = Sampler.sample(start, opening(hand, size - hand, new ArrayList<>()),
                        rng(seed), evidence.candidates()).seats.get("p1");
                ok &= p1.listCandidates == candidates[i] && p1.poolSize == size && p1.deficit == 0 && p1.surplus == 0;
                ok &= size != 49 || "FDN_top_21511_WUR".equals(p1.sampledList);
            }
            check("hidden.pool.opening_size_" + size, ok, null);
        }
    }

    private static Map<String, Object> handPin(String name, String id) {
        return Json.map("owner_seat", "p1", "zone", "hand", "card_name", name, "object_id", id, "how", "revealed");
    }

    private static void permanent(Map<String, Object> obs, String controller, String owner, String id,
                                  String name, boolean token, boolean copy) {
        for (Object player : Json.arr(obs, "players")) {
            Map<String, Object> p = Json.obj(player);
            if (controller.equals(Json.str(p, "seat"))) {
                Json.arr(p, "battlefield").add(Json.map("object_id", id, "zone", "battlefield",
                        "controller_seat", controller, "owner_seat", owner, "card_name", name,
                        "full_name", null, "face_down", name == null, "token", token, "copy", copy));
            }
        }
    }

    private static void openingCountsPhysicalCardsByOwner() {
        List<Object> pool = Arrays.<Object>asList(
                SliceCore.deck("39", "Island", 39L), SliceCore.deck("40", "Island", 40L),
                SliceCore.deck("41", "Island", 41L), SliceCore.deck("42", "Island", 42L),
                SliceCore.deck("43", "Island", 43L));
        Map<String, Object> obs = opening(7, 31, new ArrayList<>());
        permanent(obs, "p0", "p1", "stolen", "Island", false, false);
        permanent(obs, "p1", "p1", "hidden", null, false, false);
        permanent(obs, "p1", "p0", "their-stolen", "Forest", false, false);
        permanent(obs, "p1", "p1", "token", "Goblin", true, false);
        permanent(obs, "p1", "p1", "copy", "Goblin", false, true);
        Sampler.SeatSample p1 = Sampler.sample(hiddenStart(pool), obs, rng(1)).seats.get("p1");
        check("hidden.pool.size_uses_ownership_and_physical_cards", "40".equals(p1.sampledList)
                && p1.listCandidates == 1 && p1.deficit == 0 && p1.surplus == 0
                && "Island".equals(p1.faceDown.get("hidden")), p1.json());
    }

    private static void renamedCardThroughFront() throws Exception {
        Map<String, Object> hawk = SliceCore.deck("hawk", "Healer's Hawk", 1L, "Plains", 19L);
        Map<String, Object> witness = SliceCore.deck("witness", "Island", 19L, "Witness Protection", 1L);
        File root = new File(".");
        File poolFile = File.createTempFile("rename-pool", ".json", root);
        try {
            Files.write(poolFile.toPath(), Json.canonicalBytes(Json.map("schema", "spellbench-kit-deck-pool/v1",
                    "decks", Arrays.asList(hawk, witness))));
            FrontCheck.Agent agent = new FrontCheck.Agent(root, "hidden-rename", Json.map(),
                    "deck-pool", poolFile.getAbsolutePath());
            try {
                Map<String, Object> before = opening(7, 12, new ArrayList<>());
                permanent(before, "p1", "p1", "hawk", "Healer's Hawk", false, false);
                Map<String, Object> local = FrontCheck.priority(0, new ArrayList<>());
                local.put("observation", before);
                local.put("candidates", Arrays.asList(FrontCheck.cand(0, Json.map("kind", "pass"))));
                Map<String, Object> answer = agent.choose(local, 60_000, 60_000);
                boolean ok = "single".equals(answer.get("path")) && Long.valueOf(0).equals(answer.get("candidate"))
                        && agent.decides("priority") == 0;

                Map<String, Object> renamed = opening(7, 12, new ArrayList<>());
                permanent(renamed, "p1", "p1", "hawk", "Legitimate Businessperson", false, false);
                permanent(renamed, "p1", "p0", "aura", "Witness Protection", false, false);
                Map<String, Object> after = opening(7, 13, new ArrayList<>());
                long step = 1;
                for (Map<String, Object> obs : Arrays.asList(renamed, after)) {
                    Map<String, Object> searched = FrontCheck.priority(step++, new ArrayList<>());
                    searched.put("observation", obs);
                    agent.choose(searched, 60_000, 60_000);
                }
                List<Object> candidates = new ArrayList<>();
                for (Map<String, Object> request : agent.requests()) {
                    if ("decide".equals(request.get("op"))) {
                        candidates.add(request.get(Sampler.DECK_CANDIDATES_KEY));
                    }
                }
                check("hidden.front.retains_local_original_through_rename_and_exit",
                        ok && candidates.equals(Arrays.asList(Arrays.asList(0L), Arrays.asList(0L))), candidates);
            } finally {
                agent.close();
            }
        } finally {
            Files.deleteIfExists(poolFile.toPath());
        }
    }

    private static void remembersSimultaneousMultiplicity() {
        Map<String, Object> start = hiddenStart(Arrays.<Object>asList(A, B, C));
        Sampler.Evidence evidence = Sampler.Evidence.forGame(start);
        Map<String, Object> unseen = opening(7, 13, new ArrayList<>());
        evidence.observe(opening(7, 13, Arrays.<Object>asList(handPin("Shock", "hand-shock"))));
        evidence.observe(unseen);
        boolean ok = evidence.candidates().equals(Arrays.<Object>asList(0L, 1L));
        // The same Shock can return to hand with another identifier.
        evidence.observe(opening(7, 13, Arrays.<Object>asList(handPin("Shock", "returned-shock"))));
        ok &= evidence.candidates().equals(Arrays.<Object>asList(0L, 1L));
        evidence.observe(opening(7, 13, Arrays.<Object>asList(handPin("Shock", "returned-shock"), handPin("Shock", "second"))));
        evidence.observe(unseen);
        Sampler.SeatSample sampled = Sampler.sample(start, unseen, rng(1), evidence.candidates()).seats.get("p1");
        ok &= "A".equals(sampled.sampledList) && sampled.listCandidates == 1;
        ok &= Sampler.Evidence.forGame(start).candidates().size() == 3;
        check("hidden.pool.remembers_distinct_simultaneous_reveals", ok, null);
    }

    private static void matchesFaces() {
        String canonical = "Questing Druid // Seek the Beast";
        Map<String, Object> druid = SliceCore.deck("druid", "Forest", 19L, canonical, 1L);
        Map<String, Object> start = hiddenStart(Arrays.<Object>asList(druid, C));
        Map<String, Object> reveal = opening(7, 13, Arrays.<Object>asList(handPin("Questing Druid", "look")));
        Map<String, Object> cast = opening(6, 13, new ArrayList<>());
        Json.arr(cast, "stack").add(Json.map("stack_kind", "spell", "owner_seat", "p1", "object_id", "spell",
                "card_name", "Seek the Beast"));
        for (Map<String, Object> obs : Arrays.asList(reveal, cast)) {
            Sampler.Sample sample = Sampler.sample(start, obs, rng(1));
            Sampler.SeatSample p1 = sample.seats.get("p1");
            boolean ok = "druid".equals(p1.sampledList) && p1.poolSize == 19 && p1.deficit == 0 && p1.surplus == 0
                    && p1.library.stream().allMatch(slot -> "Forest".equals(slot.name));
            check("hidden.pool.face_name_" + (obs == reveal ? "reveal" : "spell"), ok, sample.flags);
        }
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
                "own_deck", A, "opponent_deck", null);
        Map<String, Object> visible = Json.map("request_type", "game_start", "protocol", "spellbench/v2", "request_id", "r",
                "own_deck", OWN, "opponent_deck", A);
        Map<String, Object> h = Front.runnerGameStart(hidden, pool());
        Map<String, Object> v = Front.runnerGameStart(visible, pool());
        Map<String, Object> none = Front.runnerGameStart(hidden, null);
        boolean ok = Json.canonical(h.get(Sampler.DECK_POOL_KEY)).equals(Json.canonical(pool()))
                && !v.containsKey(Sampler.DECK_POOL_KEY) && !none.containsKey(Sampler.DECK_POOL_KEY)
                && !h.containsKey("request_id") && !hidden.containsKey(Sampler.DECK_POOL_KEY);
        check("front.pool_only_for_hidden_lists", ok, null);
        boolean rejected = false;
        try {
            Front.runnerGameStart(hiddenStart(null), pool());
        } catch (IllegalArgumentException e) {
            rejected = e.getMessage().contains("own deck_id");
        }
        check("front.wrong_pool_is_refused", rejected, null);
        Map<String, Object> injected = hiddenStart(pool());
        injected.put(Sampler.DECK_CANDIDATES_KEY, Arrays.asList(0L));
        Map<String, Object> cleaned = Front.runnerGameStart(injected, null);
        check("front.ignores_injected_prior", !cleaned.containsKey(Sampler.DECK_POOL_KEY)
                && !cleaned.containsKey(Sampler.DECK_CANDIDATES_KEY)
                && !Front.withoutExtensions(injected).containsKey(Sampler.DECK_CANDIDATES_KEY), null);
        injected.put("opponent_deck", C);
        rejected = false;
        try {
            Front.runnerGameStart(injected, pool());
        } catch (IllegalArgumentException e) {
            rejected = e.getMessage().contains("hidden opponent deck");
        }
        check("front.rejects_true_hidden_list", rejected, null);
    }

    static void poolIsPartOfTheIdentity() throws Exception {
        File f = File.createTempFile("kit-deck-pool", ".json");
        f.deleteOnExit();
        Files.write(f.toPath(), Json.canonical(Json.map("schema", "spellbench-kit-deck-pool/v1", "decks", pool()))
                .getBytes(StandardCharsets.UTF_8));
        Map<String, String> opts = new LinkedHashMap<>();
        opts.put("entry", "mad7-s7");
        Map<String, Object> plain = Entries.configure("mad7-s7", opts);
        opts.put("deck-pool", f.getPath());
        int[] loads = {0};
        Front front = new Front(opts, new ArrayList<String>(), path -> {
            loads[0]++;
            List<Object> loaded = Entries.loadDeckPool(path);
            // Simulate a file replacement immediately after the front's read.
            try {
                Files.write(f.toPath(), Json.canonical(Json.map("schema", "spellbench-kit-deck-pool/v1", "decks", Arrays.asList(C)))
                        .getBytes(StandardCharsets.UTF_8));
            } catch (java.io.IOException e) {
                throw new java.io.UncheckedIOException(e);
            }
            return loaded;
        });
        Map<String, Object> pooled = front.config;
        Map<String, Object> hl = Json.obj(pooled, "hidden_list");
        boolean ok = plain.get("name").equals(pooled.get("name")) && !plain.containsKey("hidden_list")
                && !Entries.version(plain).equals(Entries.version(pooled)) && hl != null
                && Json.num(hl, "decks", 0) == 4 && !pooled.containsKey("overridden");
        Map<String, Object> start = hiddenStart(null);
        start.put("own_deck", A);
        Map<String, Object> runnerStart = Front.runnerGameStart(start, front.deckPool);
        Object runnerPool = runnerStart.get(Sampler.DECK_POOL_KEY);
        check("entries.pool_in_identity", ok && loads[0] == 1
                && !Entries.version(pooled).equals(Entries.version(Entries.configure("mad7-s7", opts)))
                && hl.get("deck_pool_sha256").equals(Entries.sha256(Json.canonicalBytes(runnerPool)))
                && pooled.equals(Entries.configure("mad7-s7", opts, front.deckPool)), null);
        for (String count : Arrays.asList("1.5", "0", "2147483648", "true")) {
            Files.write(f.toPath(), ("{\"schema\":\"spellbench-kit-deck-pool/v1\",\"decks\":[{\"name\":\"bad\","
                    + "\"decklist\":[{\"name\":\"Island\",\"count\":" + count + "}]}]}").getBytes(StandardCharsets.UTF_8));
            boolean refused = false;
            try {
                Entries.configure("mad7-s7", opts);
            } catch (IllegalArgumentException e) {
                refused = e.getMessage().contains("malformed row");
            }
            check("entries.pool_refuses_count_" + count, refused, null);
        }
    }

    private static void malformedPoolShapes() throws Exception {
        File file = File.createTempFile("bad-pool", ".json");
        try {
            String row = "{\"name\":\"Island\",\"count\":40}";
            for (String decks : Arrays.asList("{}", "[null]", "[1]", "[{\"name\":\"\",\"decklist\":[" + row + "]}]",
                    "[{\"name\":17,\"decklist\":[" + row + "]}]", "[{\"name\":\"valid\",\"decklist\":{}}]",
                    "[{\"name\":\"valid\",\"decklist\":[null]}]", "[{\"name\":\"valid\",\"decklist\":[\"Island\"]}]",
                    "[{\"name\":\"valid\",\"decklist\":[{\"name\":\"\",\"count\":40}]}]",
                    "[{\"name\":\"valid\",\"decklist\":[{\"name\":false,\"count\":40}]}]")) {
                String doc = "{\"schema\":\"spellbench-kit-deck-pool/v1\",\"decks\":" + decks + "}";
                Files.write(file.toPath(), doc.getBytes(StandardCharsets.UTF_8));
                boolean refused = false;
                try {
                    Entries.loadDeckPool(file.getPath());
                } catch (IllegalArgumentException expected) {
                    refused = true;
                }
                check("entries.pool_refuses_malformed_container_or_name", refused, decks);
            }
        } finally {
            Files.deleteIfExists(file.toPath());
        }
    }

}
