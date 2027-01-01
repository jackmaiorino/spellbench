package mage.player.spellbench.decide;

import mage.constants.Zone;
import mage.game.events.GameEvent;
import mage.game.events.ZoneChangeEvent;
import mage.player.spellbench.observe.Observation;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.UUID;

/**
 * What the December engine tells a seat in the two prompts that are about an event: {@code order_pick} for triggers and
 * {@code choose_replacement} (protocol v2, Section 7.3). Patch 0008 makes XMage keep and pass on the events.
 */
final class StandardPrompts {

    private StandardPrompts() {
    }

    /** The trigger items of one decision. They are built together, since {@code instance} compares them. */
    static final class Triggers {

        private final List<Object[]> rows = new ArrayList<>(); // {source or null, its name, ability index, event objects}
        private Observation seen;
        private List<Map<String, Object>> items;

        /** {@code sourceName} is shown when the seat has no reference to the source; a negative index is unknown. */
        void add(UUID source, String sourceName, long abilityIndex, Collection<UUID> eventObjects) {
            rows.add(new Object[]{source, sourceName, abilityIndex < 0 ? null : abilityIndex, eventObjects});
        }

        Map<String, Object> item(int row, Observation o) {
            if (o != seen) {
                items = items(o);
                seen = o;
            }
            return items.get(row);
        }

        private List<Map<String, Object>> items(Observation o) {
            Map<String, Integer> places = Exchange.positions(o.json());
            Map<List<Object>, Long> instances = new HashMap<>();
            List<Map<String, Object>> out = new ArrayList<>();
            for (Object[] row : rows) {
                Map<String, Object> source = row[0] == null ? null : o.reference((UUID) row[0]);
                Object name = source != null ? source.get("card_name") : row[1];
                List<Object> objects = eventObjects(castIds(row[3]), o, places);
                Map<String, Object> trigger = new LinkedHashMap<>();
                trigger.put("source", source);
                trigger.put("source_name", name);
                trigger.put("ability_index", row[2]);
                trigger.put("event_objects", objects);
                trigger.put("instance", instances.merge(Arrays.asList(source, name, row[2], objects), 1L, Long::sum) - 1);
                trigger.put("label", null);
                out.add(trigger);
            }
            return out;
        }

        /** What the seat can see of them now, once each and in the observation's order, which tells it nothing new. */
        private static List<Object> eventObjects(Collection<UUID> ids, Observation o, Map<String, Integer> places) {
            TreeMap<Integer, Object> out = new TreeMap<>();
            for (UUID id : ids) {
                Map<String, Object> reference = o.reference(id);
                if (reference != null) {
                    out.put(places.get((String) reference.get("object_id")), reference);
                }
            }
            return new ArrayList<>(out.values());
        }

        @SuppressWarnings("unchecked")
        private static Collection<UUID> castIds(Object ids) {
            return (Collection<UUID>) ids;
        }
    }

    /**
     * {@code choose_replacement.affected}. The choosing seat stands in where the seat has nothing to refer to: a token
     * that does not exist yet, or a card still hidden in a library. {@code event} says what happens to it even then.
     */
    static Map<String, Object> affected(GameEvent event, String chooser, Observation o) {
        Map<String, Object> target = event == null || event.getTargetId() == null ? null : o.target(event.getTargetId());
        if (target == null) {
            target = new LinkedHashMap<>();
            target.put("player", chooser);
        }
        return target;
    }

    /** {@code choose_replacement.event} (Section 7.4). */
    static String event(GameEvent event) {
        if (event == null) {
            return "other";
        }
        switch (event.getType()) {
            case ZONE_CHANGE:
                return ((ZoneChangeEvent) event).getToZone() == Zone.BATTLEFIELD ? "enter_battlefield" : "zone_change";
            case ENTERS_THE_BATTLEFIELD:
            case ENTERS_THE_BATTLEFIELD_SELF:
            case ENTERS_THE_BATTLEFIELD_CONTROL:
            case ENTERS_THE_BATTLEFIELD_COPY:
                return "enter_battlefield";
            case DAMAGE_PLAYER:
            case DAMAGE_PERMANENT:
            case DAMAGE_CAUSES_LIFE_LOSS:
            case PREVENT_DAMAGE:
                return "damage";
            case DRAW_CARD:
            case DRAW_TWO_OR_MORE_CARDS:
                return "draw";
            case ADD_COUNTER:
            case ADD_COUNTERS:
            case REMOVE_COUNTER:
            case REMOVE_COUNTERS:
                return "counters";
            case GAIN_LIFE:
            case LOSE_LIFE:
            case PAY_LIFE:
                return "life";
            default:
                return "other";
        }
    }
}
