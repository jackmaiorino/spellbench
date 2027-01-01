package mage.player.spellbench.decide;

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
 * What the December engine tells a seat that orders triggers: {@code order_pick} (protocol v2, Section 7.3). Patch 0008
 * makes XMage keep the objects of the event each ability triggered on.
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

        /**
         * What the seat can see of them now, once each and in the observation's order. Patch 0008 leaves out a card whose
         * part in the event is hidden from the seat; it can't be told here, as the card may be in plain view by now.
         */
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
}
