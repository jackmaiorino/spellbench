package spellbench.kit.xmage;

import mage.choices.Choice;
import mage.choices.ChoiceImpl;
import spellbench.kit.core.Json;

import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.Map;

/** A copied choice needs at least two options and the same count as the offered candidates. */
public final class GnnNamedChoiceCheck {
    static Map<String, Object> option(String label) {
        return Json.map("semantic", Json.map("kind", "choose_option", "option_label", label));
    }

    static void check(boolean recoverable, String second, String... copied) {
        Choice choice = new ChoiceImpl(true);
        choice.setChoices(new LinkedHashSet<>(Arrays.asList(copied)));
        Map<String, Object> decision = Json.map("candidates", second == null
                ? Arrays.asList(option("A")) : Arrays.asList(option("A"), option(second)));
        try {
            MageZeroSearchReplay.bindChoices(choice, decision);
            throw new AssertionError("a mismatched or ambiguous choice was rebound");
        } catch (IllegalArgumentException ex) {
            String refusal = GnnBridgeMain.unsupported(ex);
            if (recoverable ? !"named callback options differ from the offered root".equals(refusal) : refusal != null) {
                throw new AssertionError("unexpected graph refusal", ex);
            }
        }
    }

    public static void main(String[] args) {
        // A locally answered singleton can be in the replay prefix of a later callback.
        check(true, null, "A");
        check(true, "B", "A");
        check(true, "B", "A", "B", "C");
        check(false, "B", "A", "C");
        check(false, "A", "A", "B");
        if (GnnBridgeMain.unsupported(new IllegalStateException("named callback options differ from the offered root")) != null) {
            throw new AssertionError("unrelated exception type accepted");
        }
    }
}
