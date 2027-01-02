package com.kotesh.supportbot.config;

import jakarta.validation.constraints.NotNull;
import java.net.URI;
import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;
import org.springframework.validation.annotation.Validated;

/**
 * {@code support-bot.board.*}: which task board the bot can act on.
 *
 * @param mode           {@code none} (default: the bot only answers from the articles),
 *                       {@code memory} (a board kept in the bot's memory, for demos and the smoke
 *                       test) or {@code rest} (springboot-angular-tasks at {@code url})
 * @param url            the board's base URL, for {@code rest}
 * @param connectTimeout for {@code rest}
 * @param readTimeout    for {@code rest}
 * @param confirmTtl     how long a delete waits for a yes before it's dropped
 */
@Validated
@ConfigurationProperties("support-bot.board")
public record BoardProperties(
        @DefaultValue("none") @NotNull Mode mode,
        URI url,
        @DefaultValue("2s") Duration connectTimeout,
        @DefaultValue("5s") Duration readTimeout,
        @DefaultValue("15m") Duration confirmTtl) {

    public enum Mode { NONE, MEMORY, REST }
}
