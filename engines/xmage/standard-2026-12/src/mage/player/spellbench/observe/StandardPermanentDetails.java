package mage.player.spellbench.observe;

import mage.MageObjectReference;
import mage.ObjectColor;
import mage.abilities.effects.common.ChooseBasicLandTypeEffect;
import mage.abilities.effects.common.ChooseCreatureTypeEffect;
import mage.cards.g.GollumRiddleMaster;
import mage.constants.SubType;
import mage.game.Game;
import mage.game.permanent.Permanent;
import mage.watchers.common.SaddledMountWatcher;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

/** Protocol 6.9. Only read public state, never parse a tooltip, game log or a player's choices. */
final class StandardPermanentDetails {
    private StandardPermanentDetails() {
    }

    static void fill(Map<String, Object> record, Permanent permanent, Game game) throws ObservationException {
        List<String> statuses = new ArrayList<>();
        if (!permanent.getGoadingPlayers().isEmpty()) {
            statuses.add("goaded");
        }
        if (permanent.isSuspected()) {
            statuses.add("suspected");
        }
        if (permanent.isMonstrous()) {
            statuses.add("monstrous");
        }
        if (permanent.isRenowned()) {
            statuses.add("renowned");
        }
        if (SaddledMountWatcher.hasBeenSaddledThisTurn(new MageObjectReference(permanent, game), game)) {
            statuses.add("saddled");
        }
        if (permanent.isSolved()) {
            statuses.add("solved");
        }
        if (permanent.isLeftDoorUnlocked()) {
            statuses.add("unlocked_left");
        }
        if (permanent.isRightDoorUnlocked()) {
            statuses.add("unlocked_right");
        }
        if (permanent.isFlipped()) {
            statuses.add("flipped");
        }
        if (permanent.isPrepared()) {
            statuses.add("prepared");
        }
        record.put("statuses", statuses);
        record.put("class_level", permanent.hasSubtype(SubType.CLASS, game) ? (long) permanent.getClassLevel() : null);
        List<Map<String, String>> chosen = new ArrayList<>();
        record.put("chosen", chosen);
        if (permanent.isFaceDown(game)) {
            return;
        }

        // Gollum stores its choice by incarnation. The legacy XMage effects below use
        // unversioned keys. Only read them for the specific face-up card that made the choice.
        UUID id = permanent.getId();
        String parity = GollumRiddleMaster.chosenQuality(permanent, game);
        if (parity != null) {
            add(chosen, "other", parity);
        }
        switch (permanent.getName()) {
            case "Cavern of Souls":
            case "Secluded Courtyard":
                SubType type = ChooseCreatureTypeEffect.getChosenCreatureType(id, game);
                if (type != null) {
                    add(chosen, "creature_type", Vocabulary.normalizeName(type.getDescription(), "creature type"));
                }
                break;
            case "Multiversal Passage":
                Object land = game.getState().getValue(id + ChooseBasicLandTypeEffect.VALUE_KEY);
                if (land instanceof String) {
                    add(chosen, "land_type", Vocabulary.normalizeName((String) land, "land type"));
                }
                break;
            case "Valgavoth's Lair":
                Object color = game.getState().getValue(id + "_color");
                if (color instanceof ObjectColor) {
                    for (Object name : Vocabulary.colors((ObjectColor) color)) {
                        add(chosen, "color", (String) name);
                    }
                }
                break;
            case "Frostcliff Siege":
                Object mode = game.getState().getValue(id + "_modeChoice");
                if (mode instanceof String) {
                    add(chosen, "mode", (String) mode);
                }
                break;
            default:
                break;
        }
    }

    private static void add(List<Map<String, String>> choices, String kind, String value) {
        Map<String, String> entry = new LinkedHashMap<>();
        entry.put("kind", kind);
        entry.put("value", value);
        choices.add(entry);
    }
}
