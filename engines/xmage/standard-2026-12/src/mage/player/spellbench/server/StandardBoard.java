package mage.player.spellbench.server;

import mage.player.cabt.CardResolver;
import mage.player.cabt.StandardCards;

import java.io.IOException;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Exact tournament lists and public name domain verified by check_standard.py at build time. */
final class StandardBoard {
    final CardResolver resolver = StandardCards.resolver();
    private final Set<String> unavailable = new HashSet<>();
    private final Set<String> decks = new HashSet<>();
    private final Set<String> names;

    @SuppressWarnings("unchecked")
    StandardBoard(Map<String, Object> source) throws IOException {
        for (Map<String, Object> deck : (List<Map<String, Object>>) source.get("archetypes")) {
            decks.add((String) deck.get("deck_id"));
        }
        names = new LinkedHashSet<>(((Map<String, Object>) source.get("oracle_ids")).keySet());
        if (!"2026-12-27".equals(source.get("snapshot")) || decks.size() != 65 || names.size() != 479) {
            throw new IOException("expected the December 2026 Standard snapshot");
        }
        // Validate once per identity before the server accepts a reset. Protocol 9.6
        // allows validate_deck while a game is active, when factories would draw IDs
        // from that game's streams and could change class or mana-cost caches.
        for (String name : names) {
            if (!StandardCards.canImport(resolver, name)) {
                unavailable.add(name);
            }
        }
    }

    String refusal(List<Requests.Row> rows) {
        if (!decks.contains(Digests.deckId(rows))) {
            return "not one of the 65 tournament Standard main decks";
        }
        List<String> failed = new ArrayList<>();
        for (Requests.Row row : rows) {
            if (!names.contains(row.name) || unavailable.contains(row.name)) {
                failed.add(row.name);
            }
        }
        return failed.isEmpty() ? null : "cards this engine cannot import: " + String.join(", ", failed);
    }

    boolean matchesDomain(List<String> domain) {
        // Requests.rules already checks uniqueness and verifies the digest supplied by the host.
        return domain.size() == names.size() && names.containsAll(domain);
    }
}
