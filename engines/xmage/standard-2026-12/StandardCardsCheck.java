package mage.player.cabt;

import mage.cards.Card;
import mage.cards.PrepareCard;
import mage.cards.repository.CardScanner;
import mage.player.spellbench.rng.GameRandom;

import java.util.Collections;
import java.util.UUID;

/** Exercise importer failures that the public deck digest guard would otherwise mask. */
public final class StandardCardsCheck {
    private static Card card(CardResolver resolver, String name) {
        Card card = resolver.resolve(name).createCard(new UUID(0L, 1L));
        if (!StandardCards.matches(name, card)) {
            throw new AssertionError("wrong import: " + name);
        }
        return card;
    }

    private static void reject(Card card, String name) {
        if (StandardCards.matches(name, card)) {
            throw new AssertionError("unexpected match: " + name);
        }
    }

    private static void check() throws Exception {
        GameRandom.installBoot();
        CardScanner.scan();
        CardResolver resolver = StandardCards.resolver();
        Card prepared = card(resolver, "Emeritus of Ideation // Ancestral Recall");
        if (!(prepared instanceof PrepareCard)) {
            throw new AssertionError("missing prepared spell");
        }
        reject(prepared, "Emeritus of Ideation");
        reject(prepared, "Emeritus of Ideation // Regrowth");
        reject(prepared, "Ancestral Recall");
        reject(card(resolver, "Bramble Familiar // Fetch Quest"), "Bramble Familiar // Regrowth");
        reject(card(resolver, "Braided Net // Braided Quipu"), "Braided Net // Fetch Quest");
        reject(card(resolver, "Unholy Annex // Ritual Chamber"), "Ritual Chamber");
        reject(card(resolver, "Dáin's Company"), "Dain's Company");
        reject(card(resolver, "Kíli the Resourceful"), "Kili the Resourceful");
        reject(card(resolver, "Bartolomé del Presidio"), "Bartolome del Presidio");

        // Even when the class exists, an unavailable repository is not a valid import.
        CardResolver empty = new CardResolver(name -> null, new CabtDeckFactory(), false);
        if (StandardCards.refusal(empty, Collections.singletonList(new CabtDeckFactory.Entry("Forest", 1))) == null) {
            throw new AssertionError("unavailable repository accepted Forest");
        }
    }

    public static void main(String[] args) {
        // XMage leaves executor threads running on both success and failure.
        try {
            check();
        } catch (Throwable e) {
            e.printStackTrace();
            System.exit(1);
        }
        System.exit(0);
    }
}
