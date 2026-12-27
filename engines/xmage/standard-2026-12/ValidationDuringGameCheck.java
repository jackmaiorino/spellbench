package mage.player.spellbench.server;

import mage.cards.repository.CardScanner;
import mage.player.spellbench.ManaCostCache;
import mage.player.spellbench.Warmup;
import mage.player.spellbench.rng.GameRandom;
import mage.util.RandomUtil;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.List;
import java.util.Map;

/** Protocol 9.6 permits a host to ask about other lists while a decision is pending. */
public final class ValidationDuringGameCheck {
    private static void expect(EngineServer server, String json, String expected) throws Exception {
        byte[] reply = server.handle(json.getBytes(StandardCharsets.UTF_8));
        Map<String, Object> response = StrictJson.parseObject(reply);
        Object result = response.get("response_type");
        if ("error".equals(result)) {
            result = ((Map<?, ?>) response.get("error")).get("code");
        }
        if (!expected.equals(result)) {
            throw new AssertionError("expected " + expected + ", got " + response);
        }
    }

    private static void check(String path) throws Exception {
        GameRandom.installBoot();
        Warmup.framework();
        CardScanner.scan();
        EngineProfile profile = EngineProfile.load();
        EngineServer server = new EngineServer(profile, profile.board.resolver);
        ManaCostCache.snapshot();
        List<String> lines = Files.readAllLines(Paths.get(path), StandardCharsets.UTF_8);
        expect(server, lines.get(0), "unsupported_rule");  // visible list
        expect(server, lines.get(1), "unsupported_rule");  // wrong domain, valid digest
        expect(server, lines.get(2), "unsupported_rule");  // no mulligan
        expect(server, lines.get(3), "decision");

        GameRandom game = (GameRandom) RandomUtil.getSource();
        Map<String, Long> before = game.usage();
        if (before.getOrDefault("shared:object_id", 0L) == 0) {
            throw new AssertionError("no game IDs issued");
        }
        expect(server, lines.get(4), "deck_ok");
        expect(server, lines.get(5), "unsupported_deck");
        if (game != RandomUtil.getSource() || !before.equals(game.usage())) {
            throw new AssertionError("deck validation changed the game RNG");
        }
    }

    public static void main(String[] args) {
        try {
            check(args[0]);
        } catch (Throwable e) {
            e.printStackTrace();
            System.exit(1);
        }
        System.exit(0);  // the game is intentionally paused on an unanswered decision
    }
}
