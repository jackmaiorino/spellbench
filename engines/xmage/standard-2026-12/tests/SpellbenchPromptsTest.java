package mage.player.spellbench.decide;

import mage.MageObject;
import mage.abilities.Ability;
import mage.abilities.TriggeredAbility;
import mage.constants.AbilityType;
import mage.constants.MultiplayerAttackOption;
import mage.constants.PhaseStep;
import mage.constants.RangeOfInfluence;
import mage.constants.Zone;
import mage.game.Game;
import mage.game.GameException;
import mage.game.TwoPlayerDuel;
import mage.game.events.GameEvent;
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
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Function;

import static org.junit.Assert.*;

/**
 * What a seat is told when it orders triggers or chooses between replacement effects, and the order of abilities a
 * permanent gained (issue #418). XMage's test players play real cards; those two prompts go through the engine's own
 * {@link SeatPlayer} and {@link Exchange}, so each decision is the one a bot would get. The first candidate is taken.
 */
public final class SpellbenchPromptsTest extends CardTestPlayerBase {

    private final Map<String, SeatState> seats = new HashMap<>();
    private final List<Map<String, Object>> decisions = new ArrayList<>();
    private final Map<Map<String, Object>, List<String>> rules = new HashMap<>(); // the triggers' texts, by decision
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
        assertEquals(2, candidates(0).size());
        for (int i = 0; i < 2; i++) {
            List<String> cards = names(trigger(0, i));
            Collections.sort(cards);
            assertEquals("[Forest in graveyard, Plains in graveyard]", cards.toString());
            assertHeldInOrder(0, castList(trigger(0, i).get("event_objects")));
        }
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

    // ---------------------------------------------------------------------------------------------
    // choose_replacement: affected and event

    @Test
    public void damageToAPlayer() {
        twoFurnaces();
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Lightning Bolt", playerB);
        play(PhaseStep.BEGIN_COMBAT);
        assertReplacement("p1", "damage", "player p1", "Furnace of Rath", "Furnace of Rath");
    }

    @Test
    public void damageToACreature() {
        twoFurnaces();
        addCard(Zone.BATTLEFIELD, playerB, "Craw Wurm");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Lightning Bolt", "Craw Wurm");
        play(PhaseStep.BEGIN_COMBAT);
        assertReplacement("p1", "damage", "Craw Wurm in battlefield", "Furnace of Rath", "Furnace of Rath");
    }

    @Test
    public void draw() {
        addCard(Zone.BATTLEFIELD, playerA, "Thought Reflection", 2);
        addCard(Zone.BATTLEFIELD, playerA, "Island", 3);
        addCard(Zone.HAND, playerA, "Divination");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Divination");
        play(PhaseStep.BEGIN_COMBAT);
        assertReplacement("p0", "draw", "player p0", "Thought Reflection", "Thought Reflection");
    }

    @Test
    public void life() {
        addCard(Zone.BATTLEFIELD, playerA, "Boon Reflection", 2);
        addCard(Zone.BATTLEFIELD, playerA, "Plains", 4);
        addCard(Zone.HAND, playerA, "Angel's Mercy");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Angel's Mercy");
        play(PhaseStep.BEGIN_COMBAT);
        assertReplacement("p0", "life", "player p0", "Boon Reflection", "Boon Reflection");
    }

    @Test
    public void counters() {
        addCard(Zone.BATTLEFIELD, playerA, "Doubling Season", 2);
        addCard(Zone.BATTLEFIELD, playerA, "Grizzly Bears");
        addCard(Zone.BATTLEFIELD, playerA, "Forest");
        addCard(Zone.HAND, playerA, "Battlegrowth");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Battlegrowth", "Grizzly Bears");
        play(PhaseStep.BEGIN_COMBAT);
        assertReplacement("p0", "counters", "Grizzly Bears in battlefield", "Doubling Season", "Doubling Season");
    }

    @Test
    public void anotherKindOfEvent() {
        addCard(Zone.BATTLEFIELD, playerA, "Doubling Season", 2);
        addCard(Zone.BATTLEFIELD, playerA, "Mountain", 2);
        addCard(Zone.HAND, playerA, "Dragon Fodder");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Dragon Fodder");
        play(PhaseStep.BEGIN_COMBAT);
        assertReplacement("p0", "other", "player p0", "Doubling Season", "Doubling Season");
    }

    @Test
    public void aCreatureThatWouldDie() {
        graveyardHate();
        addCard(Zone.BATTLEFIELD, playerA, "Grizzly Bears");
        addCard(Zone.BATTLEFIELD, playerB, "Mountain");
        addCard(Zone.HAND, playerB, "Lightning Bolt");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerB, "Lightning Bolt", "Grizzly Bears");
        play(PhaseStep.BEGIN_COMBAT);
        assertReplacement("p0", "zone_change", "Grizzly Bears in battlefield", "Leyline of the Void", "Rest in Peace");
    }

    @Test
    public void aCardThatIsPutOntoTheBattlefield() {
        addCard(Zone.BATTLEFIELD, playerB, "Containment Priest", 2);
        addCard(Zone.GRAVEYARD, playerA, "Grizzly Bears");
        addCard(Zone.BATTLEFIELD, playerA, "Swamp");
        addCard(Zone.HAND, playerA, "Reanimate");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Reanimate", "Grizzly Bears");
        play(PhaseStep.BEGIN_COMBAT);
        assertReplacement("p0", "enter_battlefield", "Grizzly Bears in graveyard",
                "Containment Priest", "Containment Priest");
    }

    @Test
    public void aCreatureSpellThatResolves() {
        enterTapped();
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 2);
        addCard(Zone.HAND, playerA, "Grizzly Bears");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Grizzly Bears");
        play(PhaseStep.BEGIN_COMBAT);
        assertReplacement("p0", "enter_battlefield", "Grizzly Bears in stack",
                "Authority of the Consuls", "Orb of Dreams");
    }

    @Test
    public void aCreatureFromTheLibraryBecomesPublicAsItEnters() {
        enterTapped();
        library(playerA, "Forest", "Ornithopter", "Plains");
        addCard(Zone.BATTLEFIELD, playerA, "Ornithopter");
        addCard(Zone.BATTLEFIELD, playerA, "Island", 3);
        addCard(Zone.HAND, playerA, "Tinker");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Tinker");
        setChoice(playerA, "Ornithopter"); // sacrificed
        addTarget(playerA, "Ornithopter"); // found
        play(PhaseStep.BEGIN_COMBAT);
        assertReplacement("p0", "enter_battlefield", "Ornithopter in library",
                "Authority of the Consuls", "Orb of Dreams");
    }

    @Test
    public void aCardThatEntersFaceDownStaysHidden() {
        enterTapped();
        library(playerA, "Forest", "Plains");
        addCard(Zone.BATTLEFIELD, playerA, "Plains", 2);
        addCard(Zone.HAND, playerA, "Soul Summons");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Soul Summons");
        play(PhaseStep.BEGIN_COMBAT);
        assertReplacement("p0", "enter_battlefield", "player p0", "Authority of the Consuls", "Orb of Dreams");
        assertEquals(Collections.emptyList(), observation(0).get("known"));
    }

    @Test
    public void aTokenThatWouldEnterDoesNotExistYet() {
        enterTapped();
        addCard(Zone.BATTLEFIELD, playerA, "Mountain", 2);
        addCard(Zone.HAND, playerA, "Dragon Fodder");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Dragon Fodder");
        play(PhaseStep.BEGIN_COMBAT);
        assertReplacement("p0", "enter_battlefield", "player p0", "Authority of the Consuls", "Orb of Dreams");
    }

    @Test
    public void aMilledCardStaysHidden() {
        graveyardHate();
        library(playerA, "Forest", "Plains", "Swamp", "Island", "Mountain");
        addCard(Zone.BATTLEFIELD, playerB, "Island");
        addCard(Zone.HAND, playerB, "Tome Scour");
        castSpell(2, PhaseStep.PRECOMBAT_MAIN, playerB, "Tome Scour", playerA);
        play(2, PhaseStep.BEGIN_COMBAT);
        assertReplacement("p0", "zone_change", "player p0", "Leyline of the Void", "Rest in Peace");
        assertEquals(Collections.emptyList(), observation(0).get("known"));
    }

    // ---------------------------------------------------------------------------------------------
    // ability_index: gained abilities in the order they were gained

    private static final String STUDY = "{T}: {this} deals 1 damage to any target.";
    private static final String GOND = "{T}: Create a 1/1 green Elf Warrior creature token.";
    private static final String KNACK = "{T}: Return target nonland permanent to its owner's hand.";
    private static final String VITAE = "{0}: Untap {this}. Activate only once.";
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
    public void gainedTriggersAreInTheOrderTheyWereGained() {
        addCard(Zone.BATTLEFIELD, playerA, "Forest", 3);
        addCard(Zone.BATTLEFIELD, playerA, "Island", 3);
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

    private void twoFurnaces() {
        addCard(Zone.BATTLEFIELD, playerA, "Furnace of Rath", 2);
        addCard(Zone.BATTLEFIELD, playerA, "Mountain");
        addCard(Zone.HAND, playerA, "Lightning Bolt");
    }

    private void graveyardHate() {
        addCard(Zone.BATTLEFIELD, playerB, "Rest in Peace");
        addCard(Zone.BATTLEFIELD, playerB, "Leyline of the Void");
    }

    private void enterTapped() {
        addCard(Zone.BATTLEFIELD, playerB, "Orb of Dreams");
        addCard(Zone.BATTLEFIELD, playerB, "Authority of the Consuls");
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

    private void assertReplacement(String seat, String event, String affected, String... sources) {
        assertFalse("nobody was asked", decisions.isEmpty());
        assertEquals(seat, decisions.get(0).get("acting_seat"));
        List<String> told = new ArrayList<>();
        for (Map<String, Object> choice : candidates(0)) {
            assertEquals("choose_replacement", choice.get("kind"));
            Map<String, Object> target = castMap(choice.get("affected"));
            assertEquals(event + ": " + affected, choice.get("event") + ": " + (target.containsKey("player")
                    ? "player " + target.get("player") : name(castMap(target.get("object")))));
            if (target.containsKey("object")) {
                assertHeldInOrder(0, Collections.singletonList(castMap(target.get("object"))));
            }
            told.add((String) castMap(choice.get("replacement_source")).get("card_name"));
        }
        assertEquals(lines(Arrays.asList(sources)), lines(told));
    }

    /** The texts of a permanent's abilities of one type, by the index a seat names them with. */
    private void assertIndexes(String card, AbilityType type, String... expected) {
        Map<Long, String> byIndex = new TreeMap<>();
        runCode("indexes", 1, PhaseStep.PRECOMBAT_MAIN, playerA, (info, player, game) -> {
            Permanent permanent = getPermanent(card);
            for (Ability ability : permanent.getAbilities(game)) {
                if (ability.getAbilityType() == type) {
                    byIndex.put(SeatPlayer.abilityIndex(game, ability), ability.getRule());
                }
            }
        });
        play(PhaseStep.BEGIN_COMBAT);
        assertEquals(Arrays.asList(expected).toString(), byIndex.values().toString());
        assertEquals("{0=", byIndex.toString().substring(0, 3));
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
            out.add(name(reference));
        }
        return out;
    }

    private static String name(Map<String, Object> reference) {
        return reference.get("card_name") + " in " + reference.get("zone");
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
        public int chooseReplacementEffect(GameEvent event, Map<String, String> effects,
                                           Map<String, MageObject> objects, Game game) {
            return pose(getName(), game, seat -> seat.chooseReplacementEffect(event, effects, objects, game), null);
        }
    }
}
