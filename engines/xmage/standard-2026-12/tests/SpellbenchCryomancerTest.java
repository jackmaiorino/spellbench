package org.mage.test.cards.single.spellbench;

import mage.constants.PhaseStep;
import mage.constants.Zone;
import mage.counters.CounterType;
import org.junit.Test;
import org.mage.test.serverside.base.CardTestPlayerBase;

public final class SpellbenchCryomancerTest extends CardTestPlayerBase {
    private static final String CARD = "Seasoned Cryomancer";

    private void play(String first, String second, String targets) {
        skipInitShuffling();
        addCard(Zone.BATTLEFIELD, playerA, "Island", 3);
        addCard(Zone.HAND, playerA, CARD);
        addCard(Zone.LIBRARY, playerA, first);
        addCard(Zone.LIBRARY, playerA, second);
        addCard(Zone.BATTLEFIELD, playerB, "Grizzly Bears");
        addCard(Zone.BATTLEFIELD, playerB, "Serra Angel");

        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, CARD);
        if (targets != null) {
            addTarget(playerA, targets);
        }
        setStrictChooseMode(true);
        setStopAt(1, PhaseStep.END_TURN);
        execute();

        assertHandCount(playerA, 0);
        assertGraveyardCount(playerA, first, 1);
        assertGraveyardCount(playerA, second, 1);
    }

    @Test
    public void onlyLands() {
        play("Mountain", "Forest", null);
        assertTapped("Grizzly Bears", false);
        assertCounterCount("Grizzly Bears", CounterType.STUN, 0);
    }

    @Test
    public void oneNonland() {
        play("Mountain", "Shock", "Grizzly Bears");
        assertTapped("Grizzly Bears", true);
        assertCounterCount("Grizzly Bears", CounterType.STUN, 1);
        assertCounterCount("Serra Angel", CounterType.STUN, 0);
    }

    @Test
    public void bothNonlands() {
        play("Opt", "Shock", "Grizzly Bears^Serra Angel");
        for (String creature : new String[]{"Grizzly Bears", "Serra Angel"}) {
            assertTapped(creature, true);
            assertCounterCount(creature, CounterType.STUN, 1);
        }
    }

    @Test
    public void exileFromGraveyardToDraw() {
        addCard(Zone.BATTLEFIELD, playerA, "Island", 5);
        addCard(Zone.GRAVEYARD, playerA, CARD);
        activateAbility(1, PhaseStep.PRECOMBAT_MAIN, playerA, "{3}{U}{U},");
        setStrictChooseMode(true);
        setStopAt(1, PhaseStep.END_TURN);
        execute();
        assertHandCount(playerA, 2);
        assertGraveyardCount(playerA, CARD, 0);
        assertExileCount(playerA, CARD, 1);
    }
}
