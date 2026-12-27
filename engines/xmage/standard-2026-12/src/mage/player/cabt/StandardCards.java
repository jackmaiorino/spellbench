package mage.player.cabt;

import mage.cards.Card;
import mage.cards.CardWithSpellOption;
import mage.cards.DoubleFacedCard;
import mage.cards.SplitCard;
import mage.cards.repository.CardRepository;

import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

/** Repository-only import for the December board, after the server has scanned the database. */
public final class StandardCards {
    private static final UUID VALIDATION_OWNER = new UUID(0L, 1L);

    private StandardCards() {
    }

    public static CardResolver resolver() {
        return new CardResolver(CardRepository.instance::findPreferredCoreExpansionCard,
                new CabtDeckFactory(), false);
    }

    /** Probe the same factories used by CardResolver.buildDeck. Keep all failures in row order. */
    public static String refusal(CardResolver resolver, List<CabtDeckFactory.Entry> entries) {
        List<String> failures = new ArrayList<>();
        for (CabtDeckFactory.Entry entry : entries) {
            try {
                CardResolution resolution = resolver.resolve(entry.name());
                if (!resolution.isResolved() || resolution.strategy() != CardResolution.Strategy.EXACT) {
                    failures.add(entry.name());
                    continue;
                }
                for (int copy = 0; copy < entry.count(); copy++) {
                    if (!matches(entry.name(), resolution.createCard(VALIDATION_OWNER))) {
                        failures.add(entry.name());
                        break;
                    }
                }
            } catch (RuntimeException | LinkageError e) {
                // A broken registration must not end the census or allow a shortened deck.
                System.err.println("Cannot import " + entry.name() + ": " + e);
                failures.add(entry.name());
            }
        }
        return failures.isEmpty() ? null : "cards this engine cannot import: " + String.join(", ", failures);
    }

    // CardRepository can return a hit on the first face alone or on a secondary name.
    // Compare the actual parts, including adventure, omen and prepared spells.
    static boolean matches(String name, Card card) {
        if (card instanceof CardWithSpellOption) {
            CardWithSpellOption option = (CardWithSpellOption) card;
            return name.equals(card.getName() + " // " + option.getSpellCard().getName());
        }
        if (card instanceof DoubleFacedCard) {
            DoubleFacedCard both = (DoubleFacedCard) card;
            return name.equals(both.getLeftHalfCard().getName() + " // " + both.getRightHalfCard().getName());
        }
        if (card instanceof SplitCard) {
            SplitCard split = (SplitCard) card;
            return name.equals(split.getLeftHalfCard().getName() + " // " + split.getRightHalfCard().getName());
        }
        return !name.contains(" // ") && name.equals(card.getName());
    }
}
