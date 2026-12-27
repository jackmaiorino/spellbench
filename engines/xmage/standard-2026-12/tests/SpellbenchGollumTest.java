package org.mage.test.cards.single.spellbench;

import mage.constants.PhaseStep;
import mage.constants.Zone;
import mage.counters.CounterType;
import org.junit.Test;
import org.mage.test.serverside.base.CardTestPlayerBase;

public final class SpellbenchGollumTest extends CardTestPlayerBase {
    private static final String GOLLUM = "Gollum, Riddle Master";

    @Test
    public void evenIncludesZeroAndModesAreSpent() {
        addCard(Zone.HAND, playerA, GOLLUM);
        addCard(Zone.BATTLEFIELD, playerA, "Swamp", 2);
        addCard(Zone.HAND, playerB, "Ornithopter", 4);
        addCard(Zone.HAND, playerB, "Llanowar Elves");
        addCard(Zone.BATTLEFIELD, playerB, "Forest");

        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, GOLLUM);
        setChoice(playerA, "even");
        castSpell(2, PhaseStep.PRECOMBAT_MAIN, playerB, "Llanowar Elves");
        waitStackResolved(2, PhaseStep.PRECOMBAT_MAIN);
        checkPermanentCounters("odd spell ignored", 2, PhaseStep.PRECOMBAT_MAIN, playerB,
                GOLLUM, CounterType.P1P1, 0);

        for (int i = 0; i < 4; i++) {
            castSpell(2, PhaseStep.PRECOMBAT_MAIN, playerB, "Ornithopter");
            if (i < 3) {
                setModeChoice(playerA, "1"); // first remaining mode
            }
            waitStackResolved(2, PhaseStep.PRECOMBAT_MAIN);
        }
        setStrictChooseMode(true);
        setStopAt(2, PhaseStep.POSTCOMBAT_MAIN);
        execute();
        assertCounterCount(GOLLUM, CounterType.P1P1, 1);
        assertLife(playerA, 22);
        assertLife(playerB, 18);
        assertHandCount(playerA, 1);
        assertPermanentCount(playerB, "Ornithopter", 4);
    }
}
