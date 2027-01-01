package mage.player.spellbench.decide;

import mage.MageObject;
import mage.abilities.Ability;
import mage.abilities.TriggeredAbility;
import mage.constants.AbilityType;
import mage.constants.MultiplayerAttackOption;
import mage.constants.PhaseStep;
import mage.constants.RangeOfInfluence;
import mage.constants.Zone;
import mage.counters.CounterType;
import mage.game.Game;
import mage.game.GameException;
import mage.game.TwoPlayerDuel;
import mage.game.mulligan.MulliganType;
import mage.game.permanent.Permanent;
import mage.player.spellbench.ids.ObjectIds;
import mage.player.spellbench.observe.ObservationBuilder;
import mage.player.spellbench.server.EngineProfile;
import org.junit.Test;
import org.mage.test.player.TestComputerPlayer;
import org.mage.test.player.TestPlayer;
import org.mage.test.serverside.base.CardTestPlayerBase;

import java.io.FileNotFoundException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Function;

import static org.junit.Assert.*;

/**
 * What a seat is told when it orders triggers, that it is not asked to order replacement effects, and the order of
 * abilities a permanent gained (issue #418). XMage's test players play real cards; both choices go through the engine's
 * own {@link SeatPlayer} and {@link Exchange}, so each decision is the one a bot would get. The first candidate is taken.
 */
public final class SpellbenchPromptsTest extends CardTestPlayerBase {

    private final Map<String, SeatState> seats = new HashMap<>();
    private final List<Map<String, Object>> decisions = new ArrayList<>();
    private final Map<Map<String, Object>, List<String>> rules = new HashMap<>(); // the triggers' texts, by decision
    private final List<String> replacements = new ArrayList<>(); // the choices between replacement effects
    private Exchange exchange;

    // ---------------------------------------------------------------------------------------------
    // order_pick: event_objects and instance

    @Test
    public void triggersNameTheCreatureThatDied() {
        sweep("Zulaport Cutthroat", "Grizzly Bears", "Silvercoat Lion");
        assertTriggers(0, "Zulaport Cutthroat [Grizzly Bears in graveyard] #0",
                "Zulaport Cutthroat [Silvercoat Lion in graveyard] #0",
                "Zulaport Cutthroat [Zulaport Cutthroat in graveyard] #0");
        assertEquals("the last of three places is implied", 2, decisions.size());
        assertEquals(2, candidates(1).size());
    }

    @Test
    public void tokensThatDiedNoLongerExist() {
        addCard(Zone.HAND, playerA, "Dragon Fodder");
        addCard(Zone.BATTLEFIELD, playerA, "Mountain", 2);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Dragon Fodder", true);
        sweep("Zulaport Cutthroat");
        assertTriggers(0, "Zulaport Cutthroat [Zulaport Cutthroat in graveyard] #0",
                "Zulaport Cutthroat [] #0", "Zulaport Cutthroat [] #1");
    }

    @Test
    public void onlyItsOwnerSeesACardThatWasDrawn() {
        addCard(Zone.BATTLEFIELD, playerA, "Psychosis Crawler");
        addCard(Zone.BATTLEFIELD, playerA, "Underworld Dreams");
        addCard(Zone.BATTLEFIELD, playerA, "Island", 2);
        addCard(Zone.HAND, playerA, "Swamp");
        addCard(Zone.HAND, playerA, "Vision Skeins");
        library(playerA, "Forest", "Plains");
        library(playerB, "Forest", "Plains");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Vision Skeins");
        play(PhaseStep.BEGIN_COMBAT);
        assertTriggers(0, "Psychosis Crawler [Forest in hand] #0", "Psychosis Crawler [Plains in hand] #0",
                "Underworld Dreams [] #0", "Underworld Dreams [] #1");
    }

    @Test
    public void aDiscardDoesNotTellWhichCardWasDrawn() {
        // the Swamp was in hand before, the Forest was drawn: both lie face up in the graveyard when A orders
        addCard(Zone.BATTLEFIELD, playerA, "Razorkin Needlehead");
        addCard(Zone.BATTLEFIELD, playerB, "Psychosis Crawler");
        addCard(Zone.BATTLEFIELD, playerB, "Island");
        addCard(Zone.HAND, playerB, "Careful Study");
        addCard(Zone.HAND, playerB, "Swamp");
        library(playerB, "Forest", "Plains", "Mountain"); // the Mountain lies on top and is drawn for the turn
        castSpell(2, PhaseStep.PRECOMBAT_MAIN, playerB, "Careful Study");
        setChoice(playerB, "Swamp^Forest"); // discard these
        play(2, PhaseStep.BEGIN_COMBAT);
        assertGraveyardCount(playerB, "Swamp", 1);
        assertGraveyardCount(playerB, "Forest", 1);
        assertTriggers(0, "Psychosis Crawler [Forest in graveyard] #0", "Psychosis Crawler [Plains in hand] #0");
        assertTriggers(1, "Razorkin Needlehead [] #0", "Razorkin Needlehead [] #1");
    }

    @Test
    public void combatDamageNamesItsSource() {
        addCard(Zone.BATTLEFIELD, playerA, "Coastal Piracy");
        attackWith("Grizzly Bears", "Silvercoat Lion");
        assertTriggers(0, "Coastal Piracy [Grizzly Bears in battlefield] #0",
                "Coastal Piracy [Silvercoat Lion in battlefield] #0");
    }

    @Test
    public void attackTriggersNameTheAttackers() {
        addCard(Zone.BATTLEFIELD, playerA, "Firemane Commando", 2);
        attackWith("Grizzly Bears", "Silvercoat Lion");
        String both = "Firemane Commando [Grizzly Bears in battlefield, Silvercoat Lion in battlefield] #0";
        assertTriggers(0, both, both);
        assertNotEquals(trigger(0, 0).get("source"), trigger(0, 1).get("source"));
    }

    @Test
    public void anAttackTriggerNamesOnlyItsOwnCreature() {
        // XMage checks "whenever this creature attacks" when all attackers are declared
        addCard(Zone.BATTLEFIELD, playerA, "Borderland Marauder", 2);
        attack(1, playerA, "Borderland Marauder");
        attack(1, playerA, "Borderland Marauder");
        attackWith("Grizzly Bears");
        String own = "Borderland Marauder [Borderland Marauder in battlefield] #0";
        assertTriggers(0, own, own);
        for (int i = 0; i < 2; i++) {
            assertEquals(Collections.singletonList(trigger(0, i).get("source")), trigger(0, i).get("event_objects"));
        }
    }

    @Test
    public void anAttackTriggerNamesOnlyTheAttackersItCounts() {
        addCard(Zone.BATTLEFIELD, playerA, "Hired Claw"); // "whenever you attack with one or more Lizards"
        attackWith("Hired Claw", "Grizzly Bears");
        String lizard = "Hired Claw [Hired Claw in battlefield] #0";
        assertTriggers(0, lizard, lizard);
        assertEquals(trigger(0, 0).get("event_objects"), trigger(0, 1).get("event_objects"));
    }

    @Test
    public void attackTriggersNameTheAttackedPlaneswalker() {
        addCard(Zone.BATTLEFIELD, playerB, "Jace Beleren");
        addCard(Zone.BATTLEFIELD, playerB, "Liliana Vess"); // attacked by a creature neither trigger is about
        addCard(Zone.BATTLEFIELD, playerA, "Hired Claw", 2);
        addCard(Zone.BATTLEFIELD, playerA, "Borderland Marauder");
        addCard(Zone.BATTLEFIELD, playerA, "Grizzly Bears");
        attack(1, playerA, "Hired Claw", "Jace Beleren");
        attack(1, playerA, "Borderland Marauder", "Jace Beleren");
        attack(1, playerA, "Grizzly Bears", "Liliana Vess");
        play(PhaseStep.POSTCOMBAT_MAIN);
        String lizard = "Hired Claw [Hired Claw in battlefield, Jace Beleren in battlefield] #0";
        assertTriggers(0, lizard, lizard,
                "Borderland Marauder [Borderland Marauder in battlefield, Jace Beleren in battlefield] #0");
    }

    @Test
    public void attackedPlayerTriggersNameTheAttackers() {
        addCard(Zone.BATTLEFIELD, playerA, "Bitter Work", 2);
        attackWith("Craw Wurm", "Grizzly Bears");
        String both = "Bitter Work [Craw Wurm in battlefield, Grizzly Bears in battlefield] #0";
        assertTriggers(0, both, both);
    }

    @Test
    public void aBatchTriggerNamesOnlyWhatItIsAbout() {
        // the Chainsaws go to the graveyard in the same sweep, but only creatures die
        addCard(Zone.BATTLEFIELD, playerA, "Chainsaw", 2);
        addCard(Zone.BATTLEFIELD, playerA, "Grizzly Bears");
        addCard(Zone.BATTLEFIELD, playerA, "Silvercoat Lion");
        addCard(Zone.BATTLEFIELD, playerA, "Plains", 6);
        addCard(Zone.HAND, playerA, "Planar Cleansing");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Planar Cleansing");
        play(PhaseStep.BEGIN_COMBAT);
        String both = "Chainsaw [Grizzly Bears in graveyard, Silvercoat Lion in graveyard] #0";
        assertTriggers(0, both, both);
    }

    @Test
    public void aDamageTriggerNamesEveryCreatureItIsAbout() {
        addCard(Zone.BATTLEFIELD, playerA, "Professional Face-Breaker", 2);
        attackWith("Grizzly Bears", "Silvercoat Lion");
        String both = "Professional Face-Breaker [Grizzly Bears in battlefield, Silvercoat Lion in battlefield] #0";
        assertTriggers(0, both, both);
    }

    @Test
    public void aDiscardTriggerNamesEveryCard() {
        addCard(Zone.BATTLEFIELD, playerA, "Marauding Mako", 2);
        addCard(Zone.BATTLEFIELD, playerA, "Island");
        addCard(Zone.HAND, playerA, "Careful Study");
        library(playerA, "Forest", "Plains");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Careful Study");
        play(PhaseStep.BEGIN_COMBAT);
        String both = "Marauding Mako [Forest in graveyard, Plains in graveyard] #0";
        assertTriggers(0, both, both);
    }

    @Test
    public void anActivatedAbilityStandsForItself() {
        addCard(Zone.GRAVEYARD, playerA, "Forsaken Miner", 2); // "whenever you commit a crime"
        addCard(Zone.BATTLEFIELD, playerA, "Prodigal Sorcerer");
        activateAbility(1, PhaseStep.PRECOMBAT_MAIN, playerA, "{T}:", playerB);
        play(PhaseStep.BEGIN_COMBAT);
        String both = "Forsaken Miner [Prodigal Sorcerer in stack] #0";
        assertTriggers(0, both, both);
    }

    @Test
    public void aTwoFacedCardIsFoundInTheGraveyard() {
        addCard(Zone.BATTLEFIELD, playerA, "Zulaport Cutthroat");
        addCard(Zone.BATTLEFIELD, playerA, "Kazandu Mammoth");
        addCard(Zone.BATTLEFIELD, playerA, "Plains", 6);
        addCard(Zone.HAND, playerA, "Planar Cleansing");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Planar Cleansing");
        play(PhaseStep.BEGIN_COMBAT);
        assertTriggers(0, "Zulaport Cutthroat [Kazandu Mammoth in graveyard] #0",
                "Zulaport Cutthroat [Zulaport Cutthroat in graveyard] #0");
    }

    @Test
    public void aCastTriggerNamesTheSpell() {
        addCard(Zone.BATTLEFIELD, playerA, "Beast Whisperer", 2);
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 2);
        addCard(Zone.HAND, playerA, "Grizzly Bears");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Grizzly Bears");
        play(PhaseStep.BEGIN_COMBAT);
        assertTriggers(0, "Beast Whisperer [Grizzly Bears in stack] #0", "Beast Whisperer [Grizzly Bears in stack] #0");
    }

    @Test
    public void aCounteredSpellIsACardAgain() {
        addCard(Zone.BATTLEFIELD, playerA, "Multani's Presence", 2);
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 2);
        addCard(Zone.HAND, playerA, "Grizzly Bears");
        addCard(Zone.BATTLEFIELD, playerB, "Island", 2);
        addCard(Zone.HAND, playerB, "Counterspell");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Grizzly Bears");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerB, "Counterspell", "Grizzly Bears");
        play(PhaseStep.BEGIN_COMBAT);
        String both = "Multani's Presence [Grizzly Bears in graveyard] #0";
        assertTriggers(0, both, both);
    }

    @Test
    public void aTargetTriggerNamesTheTargetAndTheSpell() {
        addCard(Zone.BATTLEFIELD, playerA, "Rayne, Academy Chancellor");
        addCard(Zone.BATTLEFIELD, playerA, "Leovold, Emissary of Trest");
        addCard(Zone.BATTLEFIELD, playerA, "Grizzly Bears");
        addCard(Zone.BATTLEFIELD, playerB, "Mountain");
        addCard(Zone.HAND, playerB, "Lightning Bolt");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerB, "Lightning Bolt", "Grizzly Bears");
        play(PhaseStep.BEGIN_COMBAT);
        String objects = " [Grizzly Bears in battlefield, Lightning Bolt in stack] #0";
        assertTriggers(0, "Leovold, Emissary of Trest" + objects, "Rayne, Academy Chancellor" + objects);
    }

    @Test
    public void aTargetTriggerNamesAnAbilityNotItsPermanent() {
        addCard(Zone.BATTLEFIELD, playerA, "Rayne, Academy Chancellor");
        addCard(Zone.BATTLEFIELD, playerA, "Leovold, Emissary of Trest");
        addCard(Zone.BATTLEFIELD, playerA, "Grizzly Bears");
        addCard(Zone.BATTLEFIELD, playerB, "Prodigal Sorcerer");
        activateAbility(1, PhaseStep.PRECOMBAT_MAIN, playerB, "{T}:", "Grizzly Bears");
        play(PhaseStep.BEGIN_COMBAT);
        String objects = " [Grizzly Bears in battlefield, Prodigal Sorcerer in stack] #0";
        assertTriggers(0, "Leovold, Emissary of Trest" + objects, "Rayne, Academy Chancellor" + objects);
    }

    @Test
    public void aReflexiveTriggerNamesTheDiscardedCard() {
        addCard(Zone.BATTLEFIELD, playerA, "Inti, Seneschal of the Sun");
        addCard(Zone.HAND, playerA, "Mountain");
        attack(1, playerA, "Inti, Seneschal of the Sun");
        setChoice(playerA, true); // discard
        play(PhaseStep.DECLARE_BLOCKERS);
        String both = "Inti, Seneschal of the Sun [Mountain in graveyard] #0";
        assertTriggers(0, both, both);
    }

    @Test
    public void aReflexiveTriggerNamesEveryDiscardedCard() {
        addCard(Zone.BATTLEFIELD, playerA, "Inti, Seneschal of the Sun");
        addCard(Zone.BATTLEFIELD, playerA, "Island", 3);
        addCard(Zone.BATTLEFIELD, playerA, "Mountain", 3);
        addCard(Zone.HAND, playerA, "Ill-Timed Explosion");
        library(playerA, "Forest", "Plains");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Ill-Timed Explosion");
        setChoice(playerA, true); // discard two
        setChoice(playerA, "Forest^Plains");
        play(PhaseStep.BEGIN_COMBAT);
        assertTriggers(0, "Ill-Timed Explosion [Forest in graveyard, Plains in graveyard] #0",
                "Inti, Seneschal of the Sun [Forest in graveyard, Plains in graveyard] #0");
    }

    @Test
    public void aReflexiveTriggerNamesOnlyTheCardsItCounts() {
        addCard(Zone.BATTLEFIELD, playerA, "Inti, Seneschal of the Sun");
        addCard(Zone.BATTLEFIELD, playerA, "Island", 6);
        addCard(Zone.HAND, playerA, "Seasoned Cryomancer");
        library(playerA, "Forest", "Grizzly Bears");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Seasoned Cryomancer");
        addTarget(playerA, TestPlayer.TARGET_SKIP);
        play(PhaseStep.BEGIN_COMBAT);
        assertTriggers(0, "Seasoned Cryomancer [Grizzly Bears in graveyard] #0",
                "Inti, Seneschal of the Sun [Forest in graveyard, Grizzly Bears in graveyard] #0");
    }

    @Test
    public void aCopiedCardTakesPartInTheCopy() {
        addCard(Zone.GRAVEYARD, playerA, "Elvish Visionary"); // has a trigger of its own
        addCard(Zone.BATTLEFIELD, playerA, "Island", 3);
        addCard(Zone.BATTLEFIELD, playerA, "Swamp", 3);
        addCard(Zone.HAND, playerA, "Superior Spider-Man");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Superior Spider-Man");
        setChoice(playerA, true);
        setChoice(playerA, "Elvish Visionary");
        play(PhaseStep.BEGIN_COMBAT);
        assertTriggers(0, "Superior Spider-Man [Superior Spider-Man in battlefield] #0",
                "Superior Spider-Man [Elvish Visionary in graveyard, Superior Spider-Man in battlefield] #0");
    }

    @Test
    public void aReflexiveTriggerNamesThePermanentThatGotACounter() {
        addCard(Zone.BATTLEFIELD, playerA, "Earthbender Ascension");
        addCard(Zone.BATTLEFIELD, playerA, "Grizzly Bears");
        addCard(Zone.HAND, playerA, "Forest");
        addCounters(1, PhaseStep.UPKEEP, playerA, "Earthbender Ascension", CounterType.QUEST, 3);
        playLand(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Forest");
        waitStackResolved(1, PhaseStep.PRECOMBAT_MAIN, 1);
        assertTopTrigger(PhaseStep.PRECOMBAT_MAIN, "Earthbender Ascension");
    }

    @Test
    public void aReflexiveTriggerNamesThePermanentThatLostACounter() {
        addCard(Zone.BATTLEFIELD, playerA, "Leatherhead, Swamp Stalker");
        addCard(Zone.BATTLEFIELD, playerB, "Chainsaw");
        attack(1, playerA, "Leatherhead, Swamp Stalker");
        setChoice(playerA, true); // remove a counter
        waitStackResolved(1, PhaseStep.COMBAT_DAMAGE, 1);
        assertTopTrigger(PhaseStep.COMBAT_DAMAGE, "Leatherhead, Swamp Stalker");
    }

    @Test
    public void aReflexiveTriggerNamesTheEquipmentThatWasAttached() {
        addCard(Zone.BATTLEFIELD, playerA, "Umbral Mantle");
        addCard(Zone.BATTLEFIELD, playerA, "Grizzly Bears");
        addCard(Zone.BATTLEFIELD, playerA, "Mountain", 4);
        addCard(Zone.BATTLEFIELD, playerB, "Silvercoat Lion");
        addCard(Zone.HAND, playerA, "Thorin, Mountain-king");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Thorin, Mountain-king");
        addTarget(playerA, "Umbral Mantle");
        addTarget(playerA, "Grizzly Bears");
        addTarget(playerA, "Silvercoat Lion");
        waitStackResolved(1, PhaseStep.PRECOMBAT_MAIN, 1);
        waitStackResolved(1, PhaseStep.PRECOMBAT_MAIN, 1);
        assertTopTrigger(PhaseStep.PRECOMBAT_MAIN, "Grizzly Bears", "Umbral Mantle");
    }

    // ---------------------------------------------------------------------------------------------
    // replacement effects: the engine declares that it orders them itself

    @Test
    public void theEngineOrdersReplacementEffects() {
        // a question about them would have to name these tokens before they exist
        addCard(Zone.BATTLEFIELD, playerB, "Orb of Dreams", 2);
        addCard(Zone.BATTLEFIELD, playerA, "Mountain", 2);
        addCard(Zone.HAND, playerA, "Dragon Fodder");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Dragon Fodder");
        play(PhaseStep.BEGIN_COMBAT);
        assertTappedCount("Goblin Token", true, 2);
        String token = "p0: Orb of Dreams, 0 of 2";
        assertEquals(Arrays.asList("p1: Orb of Dreams, 0 of 2", token, token), replacements); // the second Orb comes first
        assertEquals(Collections.emptyList(), decisions);
    }

    @Test
    public void aCopyComesBeforeOtherReplacementEffects() {
        copyACrewedVehicle(playerA, playerB);
    }

    @Test
    public void aCopyComesBeforeOtherReplacementEffectsTheOtherWay() {
        copyACrewedVehicle(playerB, playerA);
    }

    @Test
    public void everyCopyOfTheBoardComesFirst() {
        addCard(Zone.BATTLEFIELD, playerB, "Authority of the Consuls");
        addCard(Zone.GRAVEYARD, playerB, "Silvercoat Lion");
        addCard(Zone.BATTLEFIELD, playerA, "Island", 6);
        addCard(Zone.BATTLEFIELD, playerA, "Swamp", 3);
        addCard(Zone.HAND, playerA, "Superior Spider-Man");
        addCard(Zone.HAND, playerA, "Visage Bandit");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Superior Spider-Man", true);
        setChoice(playerA, true);
        setChoice(playerA, "Silvercoat Lion");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Visage Bandit", true);
        setChoice(playerA, true);
        setChoice(playerA, "Superior Spider-Man");
        play(PhaseStep.BEGIN_COMBAT);
        assertEquals(2, replacements.size());
        assertTrue(replacements.toString(), replacements.get(0).startsWith("p0: Superior Spider-Man, "));
        assertTrue(replacements.toString(), replacements.get(1).startsWith("p0: Visage Bandit, "));
    }

    // ---------------------------------------------------------------------------------------------
    // ability_index: gained abilities in the order they were gained

    private static final String STUDY = "{T}: {this} deals 1 damage to any target.";
    private static final String GOND = "{T}: Create a 1/1 green Elf Warrior creature token.";
    private static final String KNACK = "{T}: Return target nonland permanent to its owner's hand.";
    private static final String VITAE = "{0}: Untap {this}. Activate only once.";
    private static final String MANTLE = "{3}, {Q}: This creature gets +2/+2 until end of turn.";
    private static final String LONGBOW = "{T}: This creature deals 1 damage to any target.";
    private static final String GREEN = "{T}: Add {G}.";
    private static final String ANY_COLOR = "{T}: Add one mana of any color.";

    @Test
    public void gainedAbilitiesAreInTheOrderTheyWereGained() {
        enchantBears("Hermetic Study", "Presence of Gond");
        assertIndexes("Grizzly Bears", AbilityType.ACTIVATED_NONMANA, STUDY, GOND);
    }

    @Test
    public void gainedAbilitiesAreInTheOtherOrder() {
        enchantBears("Presence of Gond", "Hermetic Study");
        assertIndexes("Grizzly Bears", AbilityType.ACTIVATED_NONMANA, GOND, STUDY);
    }

    @Test
    public void gainedManaAbilitiesAreInTheOrderTheyWereGained() {
        addCard(Zone.BATTLEFIELD, playerA, "Grizzly Bears");
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 6);
        addCard(Zone.HAND, playerA, "Citanul Hierophants");
        addCard(Zone.HAND, playerA, "Cryptolith Rite");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Citanul Hierophants", true);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Cryptolith Rite", true);
        assertIndexes("Grizzly Bears", AbilityType.ACTIVATED_MANA, GREEN, ANY_COLOR);
    }

    @Test
    public void spellsAndPermanentsShareOneClock() {
        enchantBears("Hermetic Study", "Touch of Vitae");
        assertIndexes("Grizzly Bears", AbilityType.ACTIVATED_NONMANA, STUDY, VITAE);
    }

    @Test
    public void spellsAndPermanentsShareOneClockTheOtherWay() {
        enchantBears("Touch of Vitae", "Hermetic Study");
        assertIndexes("Grizzly Bears", AbilityType.ACTIVATED_NONMANA, VITAE, STUDY);
    }

    @Test
    public void aSpellIsOlderThanAPermanentThatEntersLater() {
        // an Aura would count from when it was attached
        addCard(Zone.BATTLEFIELD, playerA, "Metallic Sliver");
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 3);
        addCard(Zone.BATTLEFIELD, playerA, "Swamp", 3);
        addCard(Zone.HAND, playerA, "Touch of Vitae");
        addCard(Zone.HAND, playerA, "Crypt Sliver");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Touch of Vitae", "Metallic Sliver", true);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Crypt Sliver", true);
        assertIndexes("Metallic Sliver", AbilityType.ACTIVATED_NONMANA, VITAE, "{T}: Regenerate target Sliver.");
    }

    @Test
    public void twoSpellsInARowKeepTheirOrder() {
        // no permanent enters in between
        enchantBears("Banishing Knack", "Touch of Vitae");
        assertIndexes("Grizzly Bears", AbilityType.ACTIVATED_NONMANA, KNACK, VITAE);
    }

    @Test
    public void aLandsTypeIsOlderThanWhatItGainsLater() {
        // the Guide was created first, and its effect is the first one that adds an ability in its layer
        addCard(Zone.HAND, playerA, "Great Divide Guide");
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 2);
        playPassage();
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Great Divide Guide", true);
        assertIndexes("Multiversal Passage", AbilityType.ACTIVATED_MANA, GREEN, ANY_COLOR);
    }

    @Test
    public void aCopyIsAsOldAsItsPermanent() {
        addCard(Zone.BATTLEFIELD, playerB, "Great Divide Guide");
        addCard(Zone.BATTLEFIELD, playerA, "Island", 4);
        addCard(Zone.HAND, playerA, "Clone");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Clone", true);
        setChoice(playerA, true);
        setChoice(playerA, "Great Divide Guide");
        playPassage();
        assertIndexes("Multiversal Passage", AbilityType.ACTIVATED_MANA, ANY_COLOR, GREEN);
    }

    @Test
    public void anOldPermanentThatBecomesACopyIsNot() {
        addCard(Zone.BATTLEFIELD, playerB, "Great Divide Guide");
        addCard(Zone.BATTLEFIELD, playerA, "Mirage Mirror");
        addCard(Zone.BATTLEFIELD, playerA, "Island", 2);
        playPassage();
        activateAbility(1, PhaseStep.PRECOMBAT_MAIN, playerA, "{2}", "Great Divide Guide");
        waitStackResolved(1, PhaseStep.PRECOMBAT_MAIN);
        assertIndexes("Multiversal Passage", AbilityType.ACTIVATED_MANA, GREEN, ANY_COLOR);
    }

    @Test
    public void aPermanentThatReturnsIsANewOne() {
        // the Hierophants are older than the Guide until Cloudshift exiles and returns them
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 6);
        addCard(Zone.BATTLEFIELD, playerA, "Plains");
        addCard(Zone.HAND, playerA, "Citanul Hierophants");
        addCard(Zone.HAND, playerA, "Great Divide Guide");
        addCard(Zone.HAND, playerA, "Cloudshift");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Citanul Hierophants", true);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Great Divide Guide", true);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Cloudshift", "Citanul Hierophants", true);
        assertIndexes("Great Divide Guide", AbilityType.ACTIVATED_MANA, ANY_COLOR, GREEN);
    }

    @Test
    public void anEquipmentCountsFromWhenItWasAttached() {
        addCard(Zone.BATTLEFIELD, playerA, "Viridian Longbow"); // the older one
        addCard(Zone.BATTLEFIELD, playerA, "Umbral Mantle");
        addCard(Zone.BATTLEFIELD, playerA, "Grizzly Bears");
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 6);
        addCard(Zone.HAND, playerA, "Touch of Vitae");
        equip("{0}", "Grizzly Bears");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Touch of Vitae", "Grizzly Bears", true);
        equip("{3}", "Grizzly Bears");
        assertIndexes("Grizzly Bears", AbilityType.ACTIVATED_NONMANA, MANTLE, VITAE, LONGBOW);
    }

    @Test
    public void anEquipmentThatComesBackIsTheYoungest() {
        addCard(Zone.BATTLEFIELD, playerA, "Umbral Mantle"); // the older one
        addCard(Zone.BATTLEFIELD, playerA, "Viridian Longbow");
        addCard(Zone.BATTLEFIELD, playerA, "Grizzly Bears");
        addCard(Zone.BATTLEFIELD, playerA, "Silvercoat Lion");
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 3);
        equip("{0}", "Grizzly Bears");
        equip("{3}", "Grizzly Bears");
        equip("{0}", "Silvercoat Lion");
        equip("{0}", "Grizzly Bears");
        assertIndexes("Grizzly Bears", AbilityType.ACTIVATED_NONMANA, LONGBOW, MANTLE);
    }

    @Test
    public void gainedTriggersAreInTheOrderTheyWereGained() {
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 4);
        addCard(Zone.HAND, playerA, "Snake Umbra");
        addCard(Zone.HAND, playerA, "Sixth Sense");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Snake Umbra", "Grizzly Bears", true);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Sixth Sense", "Grizzly Bears", true);
        attackWith("Grizzly Bears");
        Map<Object, String> byIndex = new TreeMap<>();
        for (int i = 0; i < 2; i++) {
            byIndex.put(trigger(0, i).get("ability_index"), rules.get(decisions.get(0)).get(i));
        }
        assertEquals("[Whenever {this} deals damage to an opponent, you may draw a card., "
                + "Whenever this creature deals combat damage to a player, you may draw a card.]", byIndex.values().toString());
    }

    @Test
    public void anAbilityThatIsGainedTwiceHasTwoIndexes() {
        addCard(Zone.BATTLEFIELD, playerA, "Grizzly Bears");
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 3);
        addCard(Zone.BATTLEFIELD, playerA, "Mountain", 4);
        addCard(Zone.HAND, playerA, "Touch of Vitae");
        addCard(Zone.HAND, playerA, "Reverberate");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Touch of Vitae", "Grizzly Bears");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Reverberate", "Touch of Vitae", "Touch of Vitae");
        setChoice(playerA, false); // no new target
        waitStackResolved(1, PhaseStep.PRECOMBAT_MAIN);
        assertIndexes("Grizzly Bears", AbilityType.ACTIVATED_NONMANA, VITAE, VITAE);
    }

    @Test
    public void aTriggerThatIsGainedTwiceHasTwoIndexes() {
        addCard(Zone.BATTLEFIELD, playerA, "Simic Basilisk");
        addCard(Zone.BATTLEFIELD, playerA, "Grizzly Bears");
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 5);
        addCard(Zone.HAND, playerA, "Battlegrowth");
        addCard(Zone.BATTLEFIELD, playerB, "Ornithopter");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Battlegrowth", "Grizzly Bears", true); // its target needs a counter
        for (int i = 0; i < 2; i++) {
            activateAbility(1, PhaseStep.PRECOMBAT_MAIN, playerA, "{1}{G}:", "Grizzly Bears");
            waitStackResolved(1, PhaseStep.PRECOMBAT_MAIN);
        }
        attack(1, playerA, "Grizzly Bears");
        block(1, playerB, "Ornithopter", "Grizzly Bears");
        play(PhaseStep.POSTCOMBAT_MAIN);
        String both = "Grizzly Bears [Grizzly Bears in battlefield, Ornithopter in graveyard] #0";
        assertTriggers(0, both, both);
        assertEquals("[0, 1]", Arrays.asList(trigger(0, 0).get("ability_index"), trigger(0, 1).get("ability_index")).toString());
    }

    @Test
    public void oneEffectGrantsItsAbilitiesInTextOrder() {
        // XMage adds these from a hash set, so only their text can order them the same way in every run
        addCard(Zone.BATTLEFIELD, playerA, "Necrotic Ooze");
        addCard(Zone.GRAVEYARD, playerA, "Prodigal Sorcerer");
        addCard(Zone.GRAVEYARD, playerB, "Merfolk Looter");
        assertIndexes("Necrotic Ooze", AbilityType.ACTIVATED_NONMANA,
                "{T}: Draw a card, then discard a card.", STUDY);
    }

    // ---------------------------------------------------------------------------------------------
    // scenarios

    /** Pyroclasm kills these creatures of player A. */
    private void sweep(String... creatures) {
        for (String name : creatures) {
            addCard(Zone.BATTLEFIELD, playerA, name);
        }
        addCard(Zone.BATTLEFIELD, playerA, "Mountain", 2);
        addCard(Zone.HAND, playerA, "Pyroclasm");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Pyroclasm");
        play(PhaseStep.BEGIN_COMBAT);
    }

    private void attackWith(String... creatures) {
        for (String name : creatures) {
            addCard(Zone.BATTLEFIELD, playerA, name);
            attack(1, playerA, name);
        }
        play(PhaseStep.POSTCOMBAT_MAIN);
    }

    /** The Mockingbird enters as a Vehicle that is no creature, and Authority of the Consuls only taps creatures (616.1c). */
    private void copyACrewedVehicle(TestPlayer copier, TestPlayer other) {
        int turn = copier == playerA ? 1 : 2;
        addCard(Zone.BATTLEFIELD, other, "Authority of the Consuls");
        addCard(Zone.BATTLEFIELD, copier, "Smuggler's Copter");
        addCard(Zone.BATTLEFIELD, copier, "Silvercoat Lion");
        addCard(Zone.BATTLEFIELD, copier, "Island", 2);
        addCard(Zone.HAND, copier, "Mockingbird");
        activateAbility(turn, PhaseStep.PRECOMBAT_MAIN, copier, "Crew 1");
        setChoice(copier, "Silvercoat Lion");
        waitStackResolved(turn, PhaseStep.PRECOMBAT_MAIN);
        castSpell(turn, PhaseStep.PRECOMBAT_MAIN, copier, "Mockingbird");
        setChoice(copier, "X=1");
        setChoice(copier, true);
        setChoice(copier, "Smuggler's Copter");
        play(turn, PhaseStep.BEGIN_COMBAT);
        assertPermanentCount(copier, "Smuggler's Copter", 2);
        assertTappedCount("Smuggler's Copter", true, 0);
    }

    private void enchantBears(String first, String second) {
        addCard(Zone.BATTLEFIELD, playerA, "Grizzly Bears");
        addCard(Zone.BATTLEFIELD, playerA, "Island", 3);
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 3);
        addCard(Zone.HAND, playerA, first);
        addCard(Zone.HAND, playerA, second);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, first, "Grizzly Bears", true);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, second, "Grizzly Bears", true);
    }

    private void equip(String cost, String creature) {
        activateAbility(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Equip " + cost, creature);
        waitStackResolved(1, PhaseStep.PRECOMBAT_MAIN);
    }

    /** A land that gives itself a mana ability by becoming a Forest. */
    private void playPassage() {
        addCard(Zone.HAND, playerA, "Multiversal Passage");
        playLand(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Multiversal Passage");
        setChoice(playerA, "Forest");
        setChoice(playerA, false); // it enters tapped
    }

    private void library(TestPlayer player, String... cards) {
        skipInitShuffling();
        removeAllCardsFromLibrary(player);
        for (String name : cards) {
            addCard(Zone.LIBRARY, player, name);
        }
    }

    private void play(PhaseStep step) {
        play(1, step);
    }

    private void play(int turn, PhaseStep step) {
        setStopAt(turn, step);
        execute();
    }

    // ---------------------------------------------------------------------------------------------
    // what a seat was told

    private void assertTriggers(int decision, String... expected) {
        List<String> told = new ArrayList<>();
        for (int i = 0; i < candidates(decision).size(); i++) {
            Map<String, Object> trigger = trigger(decision, i);
            told.add(trigger.get("source_name") + " " + names(trigger) + " #" + trigger.get("instance"));
            assertHeldInOrder(decision, castList(trigger.get("event_objects")));
        }
        assertEquals(lines(Arrays.asList(expected)), lines(told));
    }

    /** What the trigger on top of the stack is about, where no second one asks for an order. */
    private void assertTopTrigger(PhaseStep step, String... expected) {
        List<String> told = new ArrayList<>();
        runCode("top trigger", 1, step, playerA, (info, player, game) -> {
            for (UUID id : ((TriggeredAbility) game.getStack().getFirst().getStackAbility()).getTriggerObjects()) {
                told.add(game.getObject(id).getName());
            }
        });
        play(PhaseStep.POSTCOMBAT_MAIN);
        Collections.sort(told);
        assertEquals(Arrays.asList(expected), told);
    }

    /** The texts of a permanent's abilities of one type, by the index a seat names them with, also after a rewind. */
    private void assertIndexes(String card, AbilityType type, String... expected) {
        List<String> told = new ArrayList<>();
        runCode("indexes", 1, PhaseStep.PRECOMBAT_MAIN, playerA, (info, player, game) -> {
            Permanent permanent = getPermanent(card);
            Game rewound = game.copy();
            told.add(indexes(game, permanent, type));
            told.add(indexes(rewound, permanent, type));
            rewound.applyEffects();
            told.add(indexes(rewound, permanent, type));
        });
        play(PhaseStep.BEGIN_COMBAT);
        Map<Long, String> byIndex = new TreeMap<>();
        for (String text : expected) {
            byIndex.put((long) byIndex.size(), text);
        }
        assertEquals(Collections.nCopies(3, byIndex.toString()), told);
    }

    private static String indexes(Game game, Permanent permanent, AbilityType type) {
        Map<Long, String> byIndex = new TreeMap<>();
        for (Ability ability : game.getPermanent(permanent.getId()).getAbilities(game)) {
            if (ability.getAbilityType() == type) {
                byIndex.put(SeatPlayer.abilityIndex(game, ability), ability.getRule());
            }
        }
        return byIndex.toString();
    }

    /** Each reference repeats a record of the observation, and they come in the observation's order. */
    private void assertHeldInOrder(int decision, List<Map<String, Object>> references) {
        Map<String, Map<String, Object>> records = new LinkedHashMap<>();
        for (Map<String, Object> player : this.<Map<String, Object>>castList(observation(decision).get("players"))) {
            for (String zone : Arrays.asList("hand", "battlefield", "graveyard", "exile", "command")) {
                if (player.get(zone) != null) {
                    for (Map<String, Object> record : this.<Map<String, Object>>castList(player.get(zone))) {
                        records.put((String) record.get("object_id"), record);
                    }
                }
            }
        }
        for (Map<String, Object> record : this.<Map<String, Object>>castList(observation(decision).get("stack"))) {
            records.put((String) record.get("object_id"), record);
        }
        for (Map<String, Object> entry : this.<Map<String, Object>>castList(observation(decision).get("known"))) {
            Map<String, Object> record = new HashMap<>(entry);
            record.put("controller_seat", entry.get("owner_seat"));
            records.put((String) entry.get("object_id"), record);
        }
        List<String> places = new ArrayList<>(records.keySet());
        int last = -1;
        for (Map<String, Object> reference : references) {
            Map<String, Object> record = records.get((String) reference.get("object_id"));
            assertNotNull("not in the observation: " + reference, record);
            for (Map.Entry<String, Object> field : reference.entrySet()) {
                assertEquals(field.getKey(), record.get(field.getKey()), field.getValue());
            }
            int place = places.indexOf((String) reference.get("object_id"));
            assertTrue("out of order or twice: " + references, place > last);
            last = place;
        }
    }

    private Map<String, Object> observation(int decision) {
        return castMap(decisions.get(decision).get("observation"));
    }

    private List<Map<String, Object>> candidates(int decision) {
        assertTrue("decisions: " + decisions.size(), decision < decisions.size());
        List<Map<String, Object>> out = new ArrayList<>();
        for (Map<String, Object> candidate
                : this.<Map<String, Object>>castList(decisions.get(decision).get("candidates"))) {
            out.add(castMap(candidate.get("semantic")));
        }
        return out;
    }

    private Map<String, Object> trigger(int decision, int candidate) {
        Map<String, Object> pick = candidates(decision).get(candidate);
        assertEquals("order_pick", pick.get("kind"));
        return castMap(castMap(pick.get("item")).get("trigger"));
    }

    private List<String> names(Map<String, Object> trigger) {
        List<String> out = new ArrayList<>();
        for (Map<String, Object> reference : this.<Map<String, Object>>castList(trigger.get("event_objects"))) {
            out.add(reference.get("card_name") + " in " + reference.get("zone"));
        }
        Collections.sort(out);
        return out;
    }

    private static String lines(List<String> items) {
        List<String> sorted = new ArrayList<>(items);
        Collections.sort(sorted);
        return String.join("\n", sorted);
    }

    private static Map<String, Object> castMap(Object o) {
        return Exchange.castMap(o);
    }

    private <T> List<T> castList(Object o) {
        return Exchange.castList(o);
    }

    // ---------------------------------------------------------------------------------------------
    // the prompts of both test players go to their seats

    @Override
    protected Game createNewGameAndPlayers() throws GameException, FileNotFoundException {
        Game game = new TwoPlayerDuel(MultiplayerAttackOption.LEFT, RangeOfInfluence.ONE,
                MulliganType.GAME_DEFAULT.getMulligan(0), 60, 20, 7);
        playerA = createPlayer(game, "p0", deckNameA); // the exchange finds a seat's player by this name
        playerB = createPlayer(game, "p1", deckNameB);
        return game;
    }

    @Override
    protected TestPlayer createPlayer(String name, RangeOfInfluence range) {
        return new PromptPlayer(new TestComputerPlayer(name, range));
    }

    private <T> T pose(String seat, Game game, Function<SeatPlayer, T> prompt, List<String> texts) {
        if (exchange == null) {
            exchange = new Exchange(game, new ObservationBuilder(game, new ObjectIds(new byte[32]),
                    EngineProfile.observationFlags(), playerA.getId(), playerB.getId()),
                    1000, 1000, Collections.emptyList(), false);
        }
        SeatState state = seats.computeIfAbsent(seat, SeatState::new);
        state.exchange = exchange;
        SeatPlayer player = new SeatPlayer(seat, state);
        AtomicReference<T> result = new AtomicReference<>();
        Exchange.Outcome next = exchange.start(() -> result.set(prompt.apply(player)));
        while (next.seatDecision != null) {
            decisions.add(next.seatDecision);
            rules.put(next.seatDecision, texts);
            next = exchange.answer(0);
        }
        assertTrue("the prompt ended the game: " + next.terminal, next.gameOver);
        return result.get();
    }

    private final class PromptPlayer extends TestPlayer {

        PromptPlayer(TestComputerPlayer player) {
            super(player);
        }

        private PromptPlayer(PromptPlayer player) {
            super(player);
        }

        @Override
        public PromptPlayer copy() {
            return new PromptPlayer(this);
        }

        @Override
        public TriggeredAbility chooseTriggeredAbility(List<TriggeredAbility> abilities, Game game) {
            List<String> texts = new ArrayList<>();
            abilities.forEach(ability -> texts.add(ability.getRule()));
            return pose(getName(), game, seat -> seat.chooseTriggeredAbility(abilities, game), texts);
        }

        @Override
        public int chooseReplacementEffect(Map<String, String> effects, Map<String, MageObject> objects, Game game) {
            int chosen = pose(getName(), game, seat -> seat.chooseReplacementEffect(effects, objects, game), null);
            String source = new ArrayList<>(effects.values()).get(chosen).split(" \\[")[0];
            replacements.add(getName() + ": " + source + ", " + chosen + " of " + effects.size());
            return chosen;
        }
    }
}
