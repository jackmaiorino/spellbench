package spellbench.kit.core;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.TreeMap;

/**
 * The determinization sampler (design Section 4, with the addendum's change 7: disjoint allocations). It fills
 * every slot hidden from the viewer with a card name, honouring every pin of {@code known}, from the decklists the
 * viewer may see. It reads only permitted inputs: {@code game_start} and the current observation.
 * <p>
 * Allocation (all disjoint):
 * <ul>
 * <li>public cards: every nontoken object with a {@code card_name} in a public zone (battlefield, graveyard,
 * face-up exile, stack spells, command) and the viewer's own hand, counted for its owner;</li>
 * <li>pinned hidden cards: {@code known} entries (other-seat hand, either library);</li>
 * <li>unknown slots U: the rest of the other seat's hand and library, the rest of the viewer's library, and every
 * object whose identity is hidden from the viewer ({@code card_name} null: face-down objects, which are counted
 * here only and never as public cards).</li>
 * </ul>
 * Physical total of a seat = U + pinned + public. The pool for U is the decklist minus public cards minus pins; a
 * pool smaller than U is a deficit (filled from the name domain, flagged), a larger one a surplus (a uniform subset,
 * flagged). Both are reported per decision and expected to be zero on admitted pools.
 * <p>
 * Hidden lists ({@code opponent_decklist: hidden}, spec 12.2): the other seat's list is not an input. When the agent
 * was given the benchmark's public deck pool (kit-private key {@link #DECK_POOL_KEY} in its copy of
 * {@code game_start}, never on the wire), each world first draws that seat's list uniformly from the pool decks that
 * match the observed deck size and can hold every card the viewer has seen of that seat (public cards and
 * {@code known} pins), then fills its hidden
 * slots from the drawn list as for a visible one. Without a pool, or when no pool deck fits, names are uniform over
 * the card-name domain (flagged).
 */
public final class Sampler {

    /**
     * Kit-private {@code game_start} key: the benchmark's public deck pool ({@code [{name, decklist}, ...]}), added by
     * the agent's front from its {@code --deck-pool} file when the opponent's list is hidden. The host never sends it.
     */
    public static final String DECK_POOL_KEY = "kit_deck_pool";
    /** Pool indexes remaining after conditioning on the seat's actual observations, sent only inside the kit. */
    public static final String DECK_CANDIDATES_KEY = "kit_deck_candidates";

    /** One hidden slot: the card name chosen for it and, for a looked-at or searched card, its object id. */
    public static final class Slot {
        public final String name;
        public final String objectId;
        public final boolean pinned;

        public Slot(String name, String objectId, boolean pinned) {
            this.name = name;
            this.objectId = objectId;
            this.pinned = pinned;
        }

        Map<String, Object> json() {
            return Json.map("name", name, "object_id", objectId, "pinned", pinned);
        }
    }

    /** The hidden zones of one seat. */
    public static final class SeatSample {
        public final String seat;
        /** Library top to bottom. */
        public final List<Slot> library = new ArrayList<>();
        /** The other seat's hand (empty for the viewer, whose hand is public to it). */
        public final List<Slot> hand = new ArrayList<>();
        /** Names for this seat's objects whose identity the viewer cannot see, by object id. */
        public final Map<String, String> faceDown = new LinkedHashMap<>();
        public int unknownSlots;
        public int pinned;
        public int publicCards;
        public int poolSize;
        public int deficit;
        public int surplus;
        /** For a hidden list drawn from the deck pool: the drawn deck's name, and how many pool decks fit. */
        public String sampledList;
        public int listCandidates;

        public SeatSample(String seat) {
            this.seat = seat;
        }

        Map<String, Object> json() {
            List<Object> lib = new ArrayList<>();
            for (Slot s : library) {
                lib.add(s.json());
            }
            List<Object> hd = new ArrayList<>();
            for (Slot s : hand) {
                hd.add(s.json());
            }
            Map<String, Object> m = Json.map("seat", seat, "library", lib, "hand", hd, "face_down", new LinkedHashMap<>(faceDown),
                    "unknown_slots", unknownSlots, "pinned", pinned, "public_cards", publicCards,
                    "pool_size", poolSize, "deficit", deficit, "surplus", surplus);
            if (sampledList != null) {
                m.put("sampled_list", sampledList);
                m.put("list_candidates", listCandidates);
            }
            return m;
        }
    }

    public static final class Sample {
        public final Map<String, SeatSample> seats = new LinkedHashMap<>();
        public final List<String> flags = new ArrayList<>();

        public Map<String, Object> json() {
            Map<String, Object> s = new LinkedHashMap<>();
            for (Map.Entry<String, SeatSample> e : seats.entrySet()) {
                s.put(e.getKey(), e.getValue().json());
            }
            return Json.map("seats", s, "flags", new ArrayList<Object>(flags));
        }
    }

    private Sampler() {
    }

    static String other(String seat) {
        return "p0".equals(seat) ? "p1" : "p0";
    }

    /** Decklist rows as a name -> count map (code point order). */
    static TreeMap<String, Integer> counts(Map<String, Object> deck) {
        TreeMap<String, Integer> out = new TreeMap<>();
        if (deck == null) {
            return out;
        }
        for (Object r : Json.arr(deck, "decklist")) {
            Map<String, Object> row = Json.obj(r);
            out.merge(Json.str(row, "name"), (int) Json.num(row, "count", 0), Integer::sum);
        }
        return out;
    }

    /**
     * The decklist row a public object counts against. A multi-face card shows the name of its current face (a
     * transformed permanent shows its back face), while the list names the card by its front face or its full name;
     * {@code full_name} ({@code "A // B"}, Section 6) bridges the two. A name the list holds, or one no face of which
     * it holds, is returned unchanged.
     */
    static String listName(String name, String fullName, Map<String, Integer> list) {
        if (list.containsKey(name) || fullName == null) {
            return name;
        }
        if (list.containsKey(fullName)) {
            return fullName;
        }
        for (String face : fullName.split(" // ")) {
            if (list.containsKey(face)) {
                return face;
            }
        }
        return name;
    }

    /** The canonical row of a seen face, including observations that omit full_name (looks and spells). */
    private static String poolName(Map<String, Object> record, Map<String, Integer> list) {
        String name = Json.str(record, "card_name");
        String row = listName(name, Json.str(record, "full_name"), list);
        if (!list.containsKey(row)) {
            for (String candidate : list.keySet()) {
                if (candidate.contains(" // ")) {
                    for (String face : candidate.split(" // ")) {
                        if (face.equals(name)) {
                            return candidate;
                        }
                    }
                }
            }
        }
        return row;
    }

    private static List<Object> deckPool(Map<String, Object> gameStart) {
        Map<String, Object> rules = Json.obj(gameStart, "rules");
        return gameStart.get("opponent_deck") == null && !"visible".equals(rules == null ? null : Json.str(rules, "opponent_decklist"))
                ? Json.arr(gameStart, DECK_POOL_KEY) : Collections.emptyList();
    }

    private static boolean ownedCard(Map<String, Object> rec, String seat) {
        return seat.equals(Json.str(rec, "owner_seat")) && !Json.bool(rec, "token") && !Json.bool(rec, "copy");
    }

    /** The hidden opponent's evidence in one game's seat view. Create it afresh at game start. */
    public static final class Evidence {
        private final List<TreeMap<String, Integer>> lists = new ArrayList<>();
        private final List<Map<String, Integer>> lowerBounds = new ArrayList<>();
        private Integer deckSize;

        private Evidence(List<Object> pool) {
            for (Object deck : pool) {
                lists.add(counts(Json.obj(deck)));
                lowerBounds.add(new TreeMap<String, Integer>());
            }
        }

        public static Evidence forGame(Map<String, Object> start) {
            List<Object> pool = deckPool(start);
            return pool.isEmpty() ? null : new Evidence(pool);
        }

        public void observe(Map<String, Object> observation) {
            observe(observation, Collections.emptyMap());
        }

        public void observe(Map<String, Object> observation, Map<String, String> cardOrigins) {
            observe(observation, publicRecords(observation), cardOrigins);
        }

        private void observe(Map<String, Object> observation, List<Map<String, Object>> visible,
                             Map<String, String> cardOrigins) {
            String seat = other(Json.str(observation, "viewer"));
            List<Map<String, Object>> named = new ArrayList<>();
            int publicSize = 0;
            Set<String> objects = new HashSet<>();
            for (Map<String, Object> rec : visible) {
                if (ownedCard(rec, seat) && freshObject(rec, objects)) {
                    publicSize++;
                    String name = Json.str(rec, "card_name");
                    if (name != null) {
                        String origin = cardOrigins.get(Json.str(rec, "object_id"));
                        if (origin != null && !origin.equals(name)) {
                            Map<String, Object> original = new LinkedHashMap<>(rec);
                            original.put("card_name", origin);
                            named.add(original);
                        } else {
                            named.add(rec);
                        }
                    }
                }
            }
            if (deckSize == null) {
                for (Object player : Json.arr(observation, "players")) {
                    Map<String, Object> pm = Json.obj(player);
                    if (seat.equals(Json.str(pm, "seat"))) {
                        deckSize = (int) (Json.num(pm, "hand_count", 0) + Json.num(pm, "library_count", 0)) + publicSize;
                    }
                }
            }
            for (Object pin : Json.arr(observation, "known")) {
                Map<String, Object> rec = Json.obj(pin);
                if (ownedCard(rec, seat) && Json.str(rec, "card_name") != null && freshObject(rec, objects)) {
                    named.add(rec);
                }
            }
            for (int i = 0; i < lists.size(); i++) {
                Map<String, Integer> simultaneous = new TreeMap<>();
                for (Map<String, Object> rec : named) {
                    simultaneous.merge(poolName(rec, lists.get(i)), 1, Integer::sum);
                }
                // A zone change can mint a fresh id for the same card. Only simultaneous objects add up.
                Map<String, Integer> bounds = lowerBounds.get(i);
                simultaneous.forEach((name, count) -> bounds.merge(name, count, Math::max));
            }
        }

        private static boolean freshObject(Map<String, Object> rec, Set<String> seen) {
            String id = Json.str(rec, "object_id");
            return id == null || seen.add(id);
        }

        public List<Object> candidates() {
            List<Object> indexes = new ArrayList<>();
            for (int i = 0; i < lists.size(); i++) {
                Map<String, Integer> list = lists.get(i);
                int size = list.values().stream().mapToInt(Integer::intValue).sum();
                if ((deckSize == null || deckSize == size) && lowerBounds.get(i).entrySet().stream()
                        .allMatch(bound -> list.getOrDefault(bound.getKey(), 0) >= bound.getValue())) {
                    indexes.add((long) i);
                }
            }
            return indexes;
        }
    }

    private static List<Map<String, Object>> publicRecords(Map<String, Object> observation) {
        List<Map<String, Object>> visible = new ArrayList<>();
        for (Object p : Json.arr(observation, "players")) {
            Map<String, Object> pm = Json.obj(p);
            // XMage command objects in the supported formats are generated (emblems, dungeons).
            for (String zone : new String[]{"hand", "battlefield", "graveyard", "exile"}) {
                for (Object o : Json.arr(pm, zone)) {
                    visible.add(Json.obj(o));
                }
            }
        }
        for (Object o : Json.arr(observation, "stack")) {
            Map<String, Object> e = Json.obj(o);
            if ("spell".equals(Json.str(e, "stack_kind"))) {
                visible.add(e);
            }
        }
        return visible;
    }

    /**
     * Samples one world. {@code gameStart} is the {@code game_start} request, {@code observation} the current
     * decision's observation; {@code rng} the world's sampler stream.
     */
    public static Sample sample(Map<String, Object> gameStart, Map<String, Object> observation, Random rng) {
        return sample(gameStart, observation, rng, null);
    }

    public static Sample sample(Map<String, Object> gameStart, Map<String, Object> observation, Random rng,
                                List<Object> candidates) {
        String viewer = Json.str(observation, "viewer");
        String opp = other(viewer);
        Sample out = new Sample();
        Map<String, Map<String, Object>> players = new LinkedHashMap<>();
        for (Object p : Json.arr(observation, "players")) {
            Map<String, Object> pm = Json.obj(p);
            players.put(Json.str(pm, "seat"), pm);
        }
        Map<String, Object> rules = Json.obj(gameStart, "rules");
        boolean oppHidden = gameStart.get("opponent_deck") == null
                || "hidden".equals(rules == null ? null : Json.str(rules, "opponent_decklist"));
        List<String> domain = new ArrayList<>();
        if (rules != null && rules.get("card_name_domain") != null) {
            for (Object n : Json.arr(Json.obj(rules, "card_name_domain"), "names")) {
                domain.add((String) n);
            }
        }
        Collections.sort(domain);

        // public cards per owner, and face-down (identity hidden) objects per owner
        Map<String, TreeMap<String, Integer>> publicCards = new LinkedHashMap<>();
        Map<String, List<String>> hiddenObjects = new LinkedHashMap<>();
        for (String s : new String[]{"p0", "p1"}) {
            publicCards.put(s, new TreeMap<String, Integer>());
            hiddenObjects.put(s, new ArrayList<String>());
        }
        List<Map<String, Object>> visible = publicRecords(observation);
        // a hidden list: draw it from the pool decks that fit what the viewer has seen (only rng use before the fill)
        Map<String, Object> drawnList = null;
        List<Object> poolDecks = deckPool(gameStart);
        if (!poolDecks.isEmpty() && candidates == null) {
            Evidence evidence = new Evidence(poolDecks);
            evidence.observe(observation, visible, Collections.emptyMap());
            candidates = evidence.candidates();
        }
        if (!poolDecks.isEmpty() && !candidates.isEmpty()) {
            int index = ((Number) candidates.get(rng.nextInt(candidates.size()))).intValue();
            drawnList = Json.obj(poolDecks.get(index));
            out.flags.add("approximate:hidden_list_pool:" + opp + ":" + candidates.size() + "/" + poolDecks.size());
        } else if (!poolDecks.isEmpty()) {
            out.flags.add("approximate:hidden_list_pool_none_fit:" + opp);
        }
        Map<String, Integer> drawnCounts = counts(drawnList);
        boolean copies = false;
        for (Map<String, Object> rec : visible) {
            if (Json.bool(rec, "token")) {
                continue;
            }
            if (Json.bool(rec, "copy")) {
                copies = true;
                continue; // a nontoken copy is not one of the list's cards (approximate, below)
            }
            String owner = Json.str(rec, "owner_seat");
            String name = Json.str(rec, "card_name");
            if (name == null) {
                hiddenObjects.get(owner).add(Json.str(rec, "object_id"));
            } else {
                Map<String, Object> deck = owner.equals(viewer) ? Json.obj(gameStart, "own_deck")
                        : drawnList != null ? drawnList : Json.obj(gameStart, "opponent_deck");
                String row = owner.equals(opp) && drawnList != null ? poolName(rec, drawnCounts)
                        : listName(name, Json.str(rec, "full_name"), counts(deck));
                publicCards.get(owner).merge(row, 1, Integer::sum);
            }
        }
        if (copies) {
            out.flags.add("approximate:nontoken_copy");
        }

        // pins from known
        Map<String, List<Map<String, Object>>> knownHand = new LinkedHashMap<>();
        Map<String, List<Map<String, Object>>> knownLibrary = new LinkedHashMap<>();
        for (String s : new String[]{"p0", "p1"}) {
            knownHand.put(s, new ArrayList<Map<String, Object>>());
            knownLibrary.put(s, new ArrayList<Map<String, Object>>());
        }
        for (Object o : Json.arr(observation, "known")) {
            Map<String, Object> k = Json.obj(o);
            String owner = Json.str(k, "owner_seat");
            if ("hand".equals(Json.str(k, "zone"))) {
                knownHand.get(owner).add(k);
            } else {
                knownLibrary.get(owner).add(k);
            }
        }

        for (String seat : new String[]{"p0", "p1"}) {
            Map<String, Object> pm = players.get(seat);
            SeatSample ss = new SeatSample(seat);
            out.seats.put(seat, ss);
            boolean isViewer = seat.equals(viewer);
            int handCount = (int) Json.num(pm, "hand_count", 0);
            int libraryCount = (int) Json.num(pm, "library_count", 0);
            List<Map<String, Object>> kh = isViewer ? new ArrayList<Map<String, Object>>() : knownHand.get(seat);
            List<Map<String, Object>> kl = knownLibrary.get(seat);
            if (kh.size() > handCount) {
                out.flags.add("approximate:known_hand_exceeds_count");
                kh = kh.subList(0, handCount);
            }
            int handSlots = isViewer ? 0 : handCount - kh.size();
            int libSlots = Math.max(0, libraryCount - kl.size());
            List<String> faceDownIds = hiddenObjects.get(seat);
            ss.unknownSlots = handSlots + libSlots + faceDownIds.size();
            ss.pinned = kh.size() + kl.size();
            int pub = 0;
            for (int c : publicCards.get(seat).values()) {
                pub += c;
            }
            ss.publicCards = pub;

            // the pool: decklist minus public cards minus pins
            boolean listHidden = !isViewer && oppHidden && drawnList == null;
            Map<String, Object> list = isViewer ? Json.obj(gameStart, "own_deck")
                    : drawnList != null ? drawnList : Json.obj(gameStart, "opponent_deck");
            if (!isViewer && drawnList != null) {
                ss.sampledList = Json.str(drawnList, "name");
                ss.listCandidates = candidates.size();
            }
            TreeMap<String, Integer> pool = listHidden ? new TreeMap<String, Integer>() : counts(list);
            if (!listHidden) {
                for (Map.Entry<String, Integer> e : publicCards.get(seat).entrySet()) {
                    pool.merge(e.getKey(), -e.getValue(), Integer::sum);
                }
                for (List<Map<String, Object>> pins : java.util.Arrays.asList(kh, kl)) {
                    for (Map<String, Object> k : pins) {
                        String row = !isViewer && drawnList != null ? poolName(k, drawnCounts) : Json.str(k, "card_name");
                        pool.merge(row, -1, Integer::sum);
                    }
                }
            }
            List<String> poolNames = new ArrayList<>();
            int negative = 0;
            for (Map.Entry<String, Integer> e : pool.entrySet()) {
                for (int i = 0; i < e.getValue(); i++) {
                    poolNames.add(e.getKey());
                }
                if (e.getValue() < 0) {
                    negative -= e.getValue();
                }
            }
            if (negative > 0) {
                out.flags.add("approximate:public_exceeds_list:" + seat + ":" + negative);
            }
            ss.poolSize = poolNames.size();
            int u = ss.unknownSlots;
            List<String> fill;
            if (listHidden) {
                // first release: names uniform over the domain (A1 build-out adds the DomainPrior of Section 4.2)
                fill = new ArrayList<>();
                for (int i = 0; i < u && !domain.isEmpty(); i++) {
                    fill.add(domain.get(rng.nextInt(domain.size())));
                }
                out.flags.add("approximate:hidden_list_domain_uniform:" + seat);
            } else if (poolNames.size() == u) {
                fill = new ArrayList<>(poolNames);
            } else if (poolNames.size() > u) {
                ss.surplus = poolNames.size() - u;
                Collections.shuffle(poolNames, rng);
                fill = new ArrayList<>(poolNames.subList(0, u));
                Collections.sort(fill);
                out.flags.add("approximate:pool_surplus:" + seat + ":" + ss.surplus);
            } else {
                ss.deficit = u - poolNames.size();
                fill = new ArrayList<>(poolNames);
                List<String> from = domain.isEmpty() ? new ArrayList<>(pool.keySet()) : domain;
                for (int i = 0; i < ss.deficit && !from.isEmpty(); i++) {
                    fill.add(from.get(rng.nextInt(from.size())));
                }
                out.flags.add("approximate:pool_deficit:" + seat + ":" + ss.deficit);
            }
            Collections.shuffle(fill, rng);
            int at = 0;
            // face-down objects first (their own slots), then the hand, then the library
            for (String id : faceDownIds) {
                ss.faceDown.put(id, at < fill.size() ? fill.get(at++) : null);
            }
            for (Map<String, Object> k : kh) {
                ss.hand.add(new Slot(Json.str(k, "card_name"), Json.str(k, "object_id"), true));
            }
            for (int i = 0; i < handSlots; i++) {
                ss.hand.add(new Slot(at < fill.size() ? fill.get(at++) : null, null, false));
            }
            // library: positional pins in place, searching pins and unknown cards shuffled into the rest
            Slot[] lib = new Slot[libraryCount];
            List<Slot> loose = new ArrayList<>();
            for (Map<String, Object> k : kl) {
                Slot s = new Slot(Json.str(k, "card_name"), Json.str(k, "object_id"), true);
                Object top = k.get("position_from_top");
                Object bottom = k.get("position_from_bottom");
                int pos = -1;
                if (top instanceof Number) {
                    pos = ((Number) top).intValue();
                } else if (bottom instanceof Number) {
                    pos = libraryCount - 1 - ((Number) bottom).intValue();
                }
                if (pos >= 0 && pos < libraryCount && lib[pos] == null) {
                    lib[pos] = s;
                } else {
                    loose.add(s);
                }
            }
            for (int i = 0; i < libSlots; i++) {
                loose.add(new Slot(at < fill.size() ? fill.get(at++) : null, null, false));
            }
            Collections.shuffle(loose, rng);
            int li = 0;
            for (int i = 0; i < libraryCount; i++) {
                if (lib[i] == null && li < loose.size()) {
                    lib[i] = loose.get(li++);
                }
            }
            for (Slot s : lib) {
                if (s != null) {
                    ss.library.add(s);
                }
            }
        }
        return out;
    }
}
