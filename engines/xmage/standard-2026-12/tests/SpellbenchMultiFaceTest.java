package org.mage.test.cards.single.spellbench;

import mage.constants.PhaseStep;
import mage.constants.Zone;
import mage.counters.CounterType;
import org.junit.Test;
import org.mage.test.serverside.base.CardTestPlayerBase;

/** A successful lookup of the combined name alone does not exercise either face. */
public final class SpellbenchMultiFaceTest extends CardTestPlayerBase {
    @Test
    public void preparedSpellIsACastableCopyOnlyAfterTheCreatureEnters() {
        addCard(Zone.HAND, playerA, "Emeritus of Ideation");
        addCard(Zone.BATTLEFIELD, playerA, "Island", 7);
        checkPlayableAbility("not prepared yet", 1, PhaseStep.PRECOMBAT_MAIN, playerA,
                "Cast Ancestral Recall", false);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Emeritus of Ideation", true);
        checkExileCount("prepared", 1, PhaseStep.PRECOMBAT_MAIN, playerA, "Ancestral Recall", 1);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Ancestral Recall", playerA);
        waitStackResolved(1, PhaseStep.PRECOMBAT_MAIN);
        checkPlayableAbility("spent", 1, PhaseStep.PRECOMBAT_MAIN, playerA,
                "Cast Ancestral Recall", false);
        setStrictChooseMode(true);
        setStopAt(1, PhaseStep.BEGIN_COMBAT);
        execute();
        assertPermanentCount(playerA, "Emeritus of Ideation", 1);
        assertHandCount(playerA, 3);
        assertExileCount(playerA, "Ancestral Recall", 0);
    }

    @Test
    public void adventureResolvesThenCreatureCanBeCastFromExile() {
        removeAllCardsFromLibrary(playerA);
        addCard(Zone.LIBRARY, playerA, "Opt", 7);
        addCard(Zone.HAND, playerA, "Bramble Familiar");
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 9);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Fetch Quest", true);
        checkExileCount("on adventure", 1, PhaseStep.PRECOMBAT_MAIN, playerA, "Bramble Familiar", 1);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Bramble Familiar");
        setStrictChooseMode(true);
        setStopAt(1, PhaseStep.BEGIN_COMBAT);
        execute();
        assertGraveyardCount(playerA, "Opt", 7);
        assertExileCount(playerA, "Bramble Familiar", 0);
        assertPermanentCount(playerA, "Bramble Familiar", 1);
    }

    @Test
    public void craftReturnsTheBackFace() {
        addCard(Zone.HAND, playerA, "Braided Net");
        addCard(Zone.BATTLEFIELD, playerA, "Island", 5);
        addCard(Zone.GRAVEYARD, playerA, "Ornithopter");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Braided Net", true);
        checkPermanentCounters("front", 1, PhaseStep.PRECOMBAT_MAIN, playerA,
                "Braided Net", CounterType.NET, 3);
        addTarget(playerA, "Ornithopter");
        activateAbility(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Craft");
        setStrictChooseMode(true);
        setStopAt(1, PhaseStep.BEGIN_COMBAT);
        execute();
        assertExileCount(playerA, "Ornithopter", 1);
        assertPermanentCount(playerA, "Braided Net", 0);
        assertPermanentCount(playerA, "Braided Quipu", 1);
    }

    @Test
    public void unlockingSecondDoorAffectsTheFirstDoorsEndStep() {
        String room = "Unholy Annex // Ritual Chamber";
        addCard(Zone.HAND, playerA, room);
        addCard(Zone.BATTLEFIELD, playerA, "Swamp", 8);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Unholy Annex", true);
        activateAbility(1, PhaseStep.PRECOMBAT_MAIN, playerA, "{3}{B}{B}: Unlock the right half.");
        setStrictChooseMode(true);
        setStopAt(2, PhaseStep.UPKEEP);
        execute();
        assertPermanentCount(playerA, room, 1);
        assertHandCount(playerA, 1);
        assertLife(playerA, 22);
        assertLife(playerB, 18);
    }
}
