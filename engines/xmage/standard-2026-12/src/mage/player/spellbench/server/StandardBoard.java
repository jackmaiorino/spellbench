package mage.player.spellbench.server;

import java.io.IOException;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Exact tournament lists and public name domain verified by check_standard.py at build time. */
final class StandardBoard {
    private final Set<String> decks = new HashSet<>();
    private final Set<String> names;

    @SuppressWarnings("unchecked")
    StandardBoard(Map<String, Object> source) throws IOException {
        for (Map<String, Object> deck : (List<Map<String, Object>>) source.get("archetypes")) {
            decks.add((String) deck.get("deck_id"));
        }
        names = new HashSet<>(((Map<String, Object>) source.get("oracle_ids")).keySet());
        if (!"2026-12-27".equals(source.get("snapshot")) || decks.size() != 65 || names.size() != 479) {
            throw new IOException("expected the December 2026 Standard snapshot");
        }
    }

    boolean accepts(List<Requests.Row> rows) {
        // Bind the whole multiset before narrowing unsigned wire counts to ints or constructing copies.
        return decks.contains(Digests.deckId(rows));
    }

    boolean matchesDomain(List<String> domain) {
        // Requests.rules already checks uniqueness and verifies the digest supplied by the host.
        return domain.size() == names.size() && names.containsAll(domain);
    }
}
