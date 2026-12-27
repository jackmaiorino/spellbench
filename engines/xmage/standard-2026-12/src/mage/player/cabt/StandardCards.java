package mage.player.cabt;

import mage.cards.Card;
import mage.cards.CardWithSpellOption;
import mage.cards.DoubleFacedCard;
import mage.cards.SplitCard;
import mage.cards.repository.CardRepository;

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

    /** Only run during boot. Even a temporary card consumes object and ability IDs. */
    public static boolean canImport(CardResolver resolver, String name) {
        try {
            CardResolution resolution = resolver.resolve(name);
            return resolution.isResolved()
                    && resolution.strategy() == CardResolution.Strategy.EXACT
                    && matches(name, resolution.createCard(VALIDATION_OWNER));
        } catch (RuntimeException | LinkageError e) {
            System.err.println("Cannot import " + name + ": " + e);
            return false;
        }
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
