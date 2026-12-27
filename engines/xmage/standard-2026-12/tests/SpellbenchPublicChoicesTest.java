package org.mage.test.cards.single.spellbench;

import mage.constants.PhaseStep;
import mage.constants.Zone;
import mage.game.Game;
import mage.player.spellbench.ids.ObjectIds;
import mage.player.spellbench.observe.ObservationBuilder;
import mage.player.spellbench.observe.ObservationException;
import mage.player.spellbench.server.EngineProfile;
import org.junit.Test;
import org.mage.test.serverside.base.CardTestPlayerBase;

import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.function.Consumer;

import static org.junit.Assert.*;

public final class SpellbenchPublicChoicesTest extends CardTestPlayerBase {
    @SuppressWarnings("unchecked")
    private void checkBoth(Game game, String card, Consumer<Map<String, Object>> check) {
        ObservationBuilder builder = new ObservationBuilder(game, new ObjectIds(new byte[32]),
                EngineProfile.observationFlags(), playerA.getId(), playerB.getId());
        for (String seat : Arrays.asList("p0", "p1")) {
            try {
                Map<String, Object> view = builder.build(seat, "p0", Collections.emptyList()).json();
                List<Map<String, Object>> players = (List<Map<String, Object>>) view.get("players");
                assertNull(players.get("p0".equals(seat) ? 1 : 0).get("hand"));
                List<Map<String, Object>> board = (List<Map<String, Object>>) players.get(0).get("battlefield");
                Map<String, Object> found = board.stream().filter(r -> card.equals(r.get("card_name")))
                        .findFirst().orElseThrow(() -> new AssertionError("missing " + card + " for " + seat));
                check.accept((Map<String, Object>) found.get("permanent"));
            } catch (ObservationException e) {
                throw new AssertionError(e);
            }
        }
    }

    @SuppressWarnings("unchecked")
    private void checkChoice(String name, String kind, String value) {
        runCode(name + " " + value, 1, PhaseStep.PRECOMBAT_MAIN, playerA, (info, player, game) ->
                checkBoth(game, name, record -> {
                    List<Map<String, String>> choices = (List<Map<String, String>>) record.get("chosen");
                    assertEquals(1, choices.size());
                    assertEquals(kind, choices.get(0).get("kind"));
                    assertEquals(value, choices.get(0).get("value"));
                    assertNotNull(record.get("statuses"));
                    assertNull(record.get("class_level"));
                }));
    }

    private void runFixture() {
        setStrictChooseMode(true);
        setStopAt(1, PhaseStep.BEGIN_COMBAT);
        execute();
    }

    @Test
    public void newGollumReplacesPublicParityForBothSeats() {
        String name = "Gollum, Riddle Master";
        addCard(Zone.HAND, playerA, name);
        addCard(Zone.HAND, playerA, "Cloudshift");
        addCard(Zone.BATTLEFIELD, playerA, "Swamp", 2);
        addCard(Zone.BATTLEFIELD, playerA, "Plains", 2);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, name, true);
        setChoice(playerA, "odd");
        checkChoice(name, "other", "odd");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Cloudshift", name, true);
        setChoice(playerA, "even");
        checkChoice(name, "other", "even");
        runFixture();
    }

    @Test
    public void publicCreatureType() {
        addCard(Zone.HAND, playerA, "Cavern of Souls");
        playLand(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Cavern of Souls");
        setChoice(playerA, "Human");
        checkChoice("Cavern of Souls", "creature_type", "human");
        runFixture();
    }

    @Test
    public void publicLandType() {
        addCard(Zone.HAND, playerA, "Multiversal Passage");
        playLand(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Multiversal Passage");
        setChoice(playerA, "Swamp");
        setChoice(playerA, true);
        checkChoice("Multiversal Passage", "land_type", "swamp");
        runFixture();
    }

    @Test
    public void preparedAndClassDetailsArePublic() {
        addCard(Zone.BATTLEFIELD, playerA, "Builder's Talent");
        addCard(Zone.HAND, playerA, "Emeritus of Ideation");
        addCard(Zone.BATTLEFIELD, playerA, "Island", 5);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Emeritus of Ideation", true);
        runCode("details", 1, PhaseStep.PRECOMBAT_MAIN, playerA, (info, player, game) -> {
            checkBoth(game, "Emeritus of Ideation", record -> {
                assertTrue(((List<?>) record.get("statuses")).contains("prepared"));
                assertEquals(Collections.emptyList(), record.get("chosen"));
            });
            checkBoth(game, "Builder's Talent", record -> assertEquals(1L, record.get("class_level")));
        });
        runFixture();
    }

    @Test
    public void publicColor() {
        addCard(Zone.HAND, playerA, "Valgavoth's Lair");
        playLand(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Valgavoth's Lair");
        setChoice(playerA, "Blue");
        checkChoice("Valgavoth's Lair", "color", "blue");
        runFixture();
    }

    @Test
    public void publicMode() {
        addCard(Zone.HAND, playerA, "Frostcliff Siege");
        addCard(Zone.BATTLEFIELD, playerA, "Island", 2);
        addCard(Zone.BATTLEFIELD, playerA, "Mountain");
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Frostcliff Siege", true);
        setChoice(playerA, "Temur");
        checkChoice("Frostcliff Siege", "mode", "Temur");
        runFixture();
    }

    @Test
    public void unlockedDoorsArePublic() {
        String room = "Unholy Annex // Ritual Chamber";
        addCard(Zone.HAND, playerA, room);
        addCard(Zone.BATTLEFIELD, playerA, "Swamp", 8);
        castSpell(1, PhaseStep.PRECOMBAT_MAIN, playerA, "Unholy Annex", true);
        activateAbility(1, PhaseStep.PRECOMBAT_MAIN, playerA, "{3}{B}{B}: Unlock the right half.");
        waitStackResolved(1, PhaseStep.PRECOMBAT_MAIN);
        runCode("doors", 1, PhaseStep.PRECOMBAT_MAIN, playerA, (info, player, game) ->
                checkBoth(game, room, record -> assertEquals(
                        Arrays.asList("unlocked_left", "unlocked_right"), record.get("statuses"))));
        runFixture();
    }
}
