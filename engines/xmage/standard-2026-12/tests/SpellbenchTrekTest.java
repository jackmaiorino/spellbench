package org.mage.test.cards.single.spellbench;

import mage.constants.PhaseStep;
import mage.constants.Zone;
import mage.counters.CounterType;
import org.junit.Test;
import org.mage.test.player.TestPlayer;
import org.mage.test.serverside.base.CardTestPlayerBase;

public final class SpellbenchTrekTest extends CardTestPlayerBase {
    private static final String YAR = "Tasha Yar, Out of Time";
    private static final String MCCOY = "Dr. Leonard \"Bones\" McCoy";

    @Test
    public void yarCopyIsSacrificedAndTriggers() {
        skipInitShuffling();
        addCard(Zone.LIBRARY, playerA, "Forest");
        addCard(Zone.GRAVEYARD, playerA, YAR);
        addCard(Zone.BATTLEFIELD, playerA, "Mountain", 3);
        activateAbility(1, PhaseStep.PRECOMBAT_MAIN, playerA, "{2}{R},");
        checkPermanentCount("token", 1, PhaseStep.BEGIN_COMBAT, playerA, YAR, 1);
        checkExileCount("paid cost", 1, PhaseStep.BEGIN_COMBAT, playerA, YAR, 1);
        setStrictChooseMode(true);
        setStopAt(2, PhaseStep.UPKEEP);
        execute();
        assertPermanentCount(playerA, YAR, 0);
        assertExileCount(playerA, YAR, 1);
        assertExileCount(playerA, "Forest", 1);
    }

    @Test
    public void yarPermitsLandOnNextTurn() {
        skipInitShuffling();
        addCard(Zone.LIBRARY, playerA, "Forest");
        addCard(Zone.BATTLEFIELD, playerA, YAR);
        addCard(Zone.BATTLEFIELD, playerA, "Mountain");
        addCard(Zone.HAND, playerA, "Shock");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Shock", YAR);
        checkExileCount("exiled", 2, PhaseStep.PRECOMBAT_MAIN, playerA, "Forest", 1);
        playLand(3, PhaseStep.PRECOMBAT_MAIN, playerA, "Forest");
        setStrictChooseMode(true);
        setStopAt(3, PhaseStep.POSTCOMBAT_MAIN);
        execute();
        assertPermanentCount(playerA, "Forest", 1);
        assertExileCount(playerA, "Forest", 0);
    }

    @Test
    public void mccoyReturnsAnotherOwnersCardAtEndStep() {
        // Leave red for Shock regardless of which land pays McCoy's generic cost.
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 2);
        addCard(Zone.BATTLEFIELD, playerA, "Mountain", 2);
        addCard(Zone.HAND, playerA, MCCOY);
        addCard(Zone.HAND, playerA, "Shock");
        addCard(Zone.GRAVEYARD, playerA, "Island");
        addCard(Zone.BATTLEFIELD, playerB, "Grizzly Bears");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, MCCOY);
        setModeChoice(playerA, "2");
        addTarget(playerA, "Grizzly Bears");
        castSpell(1, PhaseStep.BEGIN_COMBAT, playerA, "Shock", "Grizzly Bears");
        checkPermanentCount("still gone", 1, PhaseStep.POSTCOMBAT_MAIN, playerA, playerB, "Grizzly Bears", 0);
        setStrictChooseMode(true);
        setStopAt(2, PhaseStep.UPKEEP);
        execute();
        assertPermanentCount(playerB, "Grizzly Bears", 1);
        assertCounterCount(playerB, "Grizzly Bears", CounterType.P1P1, 1);
    }

    @Test
    public void mccoyCanReturnANonDoctorPermanent() {
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 3);
        addCard(Zone.HAND, playerA, MCCOY);
        addCard(Zone.GRAVEYARD, playerA, MCCOY);
        addCard(Zone.GRAVEYARD, playerA, "Island");
        addCard(Zone.GRAVEYARD, playerA, "Shock");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, MCCOY);
        setModeChoice(playerA, "1");
        addTarget(playerA, "Island");
        setStrictChooseMode(true);
        setStopAt(1, PhaseStep.END_TURN);
        execute();
        assertHandCount(playerA, "Island", 1);
        assertGraveyardCount(playerA, MCCOY, 1);
        assertGraveyardCount(playerA, "Shock", 1);
    }

    private static final String Q = "Q, Stacking the Deck";

    @Test
    public void qExhaustsAllLandLibrary() {
        removeAllCardsFromLibrary(playerA);
        addCard(Zone.LIBRARY, playerA, "Island", 3);
        addCard(Zone.HAND, playerA, Q);
        addCard(Zone.BATTLEFIELD, playerA, "Mountain", 4);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, Q);
        setStrictChooseMode(true);
        setStopAt(1, PhaseStep.POSTCOMBAT_MAIN);
        execute();
        assertExileCount(playerA, "Island", 3);
        assertLibraryCount(playerA, 0);
    }

    @Test
    public void qGrantsAnActivationToTheExiledCard() {
        removeAllCardsFromLibrary(playerA);
        addCard(Zone.LIBRARY, playerA, "Grizzly Bears");
        addCard(Zone.HAND, playerA, Q);
        addCard(Zone.HAND, playerA, "Swamp");
        addCard(Zone.BATTLEFIELD, playerA, "Mountain", 4);
        // Keep a guaranteed green source for the copy after paying for Q.
        addCard(Zone.BATTLEFIELD, playerA, "Forest");
        addCard(Zone.HAND, playerA, "Forest");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, Q);
        waitStackResolved(1, PhaseStep.PRECOMBAT_MAIN);
        playLand(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Forest");
        activateAbility(1, PhaseStep.BEGIN_COMBAT, playerA, "Exile a card from your hand");
        setChoice(playerA, "Swamp");
        setChoice(playerA, true);
        setStrictChooseMode(true);
        setStopAt(1, PhaseStep.POSTCOMBAT_MAIN);
        execute();
        assertExileCount(playerA, "Swamp", 1);
        assertExileCount(playerA, "Grizzly Bears", 1);
        assertPermanentCount(playerA, "Grizzly Bears", 1);
        assertTappedCount("Mountain", true, 4);
        assertTappedCount("Forest", true, 2);
    }

    private void prepareCopy(String card) {
        removeAllCardsFromLibrary(playerA);
        addCard(Zone.LIBRARY, playerA, card);
        addCard(Zone.HAND, playerA, Q);
        addCard(Zone.HAND, playerA, "Swamp");
        addCard(Zone.BATTLEFIELD, playerA, "Mountain", 4);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, Q, true);
    }

    private void checkCopyCost(String card) {
        setStrictChooseMode(true);
        setStopAt(1, PhaseStep.POSTCOMBAT_MAIN);
        execute();
        assertExileCount(playerA, "Swamp", 1);
        assertExileCount(playerA, card, 1);
    }

    @Test
    public void qMakesTheCopyButDoesNotOfferAnUntargetableSnare() {
        prepareCopy("Spell Snare");
        addCard(Zone.HAND, playerA, "Island");
        playLand(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Island");
        activateAbility(1, PhaseStep.BEGIN_COMBAT, playerA, "Exile a card from your hand");
        setChoice(playerA, "Swamp");
        // Strict mode must see no cast prompt. The activation and its cost are still legal.
        checkCopyCost("Spell Snare");
        assertTappedCount("Island", false, 1);
    }

    @Test
    public void qDoesNotOfferACopyWithoutMana() {
        prepareCopy("Grizzly Bears");
        activateAbility(1, PhaseStep.BEGIN_COMBAT, playerA, "Exile a card from your hand");
        setChoice(playerA, "Swamp");
        checkCopyCost("Grizzly Bears");
        assertPermanentCount(playerA, "Grizzly Bears", 0);
    }

    @Test
    public void qCanSnareATwoManaSpellUnderTheActivation() {
        prepareCopy("Spell Snare");
        addCard(Zone.HAND, playerA, "Island");
        addCard(Zone.HAND, playerB, "Think Twice");
        addCard(Zone.BATTLEFIELD, playerB, "Island", 2);
        playLand(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Island");
        castSpell(1, PhaseStep.BEGIN_COMBAT, playerB, "Think Twice");
        activateAbility(1, PhaseStep.BEGIN_COMBAT, playerA, "Exile a card from your hand",
                TestPlayer.NO_TARGET, "Think Twice");
        setChoice(playerA, "Swamp");
        setChoice(playerA, true);
        addTarget(playerA, "Think Twice");
        checkCopyCost("Spell Snare");
        assertHandCount(playerB, 0);
        assertGraveyardCount(playerB, "Think Twice", 1);
        assertTappedCount("Island", true, 3);
    }
}
