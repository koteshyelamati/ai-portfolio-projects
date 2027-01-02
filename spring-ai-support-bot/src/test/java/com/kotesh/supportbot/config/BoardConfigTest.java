package com.kotesh.supportbot.config;

import static org.assertj.core.api.Assertions.assertThat;

import com.kotesh.supportbot.board.InMemoryTaskBoard;
import com.kotesh.supportbot.board.RestTaskBoard;
import com.kotesh.supportbot.board.TaskBoard;
import java.time.Duration;
import org.junit.jupiter.api.Test;
import org.springframework.boot.autoconfigure.AutoConfigurations;
import org.springframework.boot.autoconfigure.jackson.JacksonAutoConfiguration;
import org.springframework.boot.autoconfigure.web.client.RestClientAutoConfiguration;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;

class BoardConfigTest {

    private final ApplicationContextRunner runner = new ApplicationContextRunner()
            .withConfiguration(AutoConfigurations.of(JacksonAutoConfiguration.class, RestClientAutoConfiguration.class))
            .withUserConfiguration(BoardConfig.class);

    @Test
    void noBoardByDefault() {
        runner.run(ctx -> {
            assertThat(ctx).hasNotFailed().doesNotHaveBean(TaskBoard.class);
            assertThat(ctx.getBean(BoardProperties.class).mode()).isEqualTo(BoardProperties.Mode.NONE);
            assertThat(ctx.getBean(BoardProperties.class).confirmTtl()).isEqualTo(Duration.ofMinutes(15));
        });
    }

    @Test
    void memoryBoard() {
        runner.withPropertyValues("support-bot.board.mode=memory")
                .run(ctx -> assertThat(ctx).getBean(TaskBoard.class).isInstanceOf(InMemoryTaskBoard.class));
    }

    @Test
    void restBoardNeedsAUrl() {
        runner.withPropertyValues("support-bot.board.mode=rest")
                .run(ctx -> assertThat(ctx).hasFailed().getFailure()
                        .rootCause().hasMessageContaining("support-bot.board.url is required"));
        runner.withPropertyValues("support-bot.board.mode=rest", "support-bot.board.url=http://localhost:8080")
                .run(ctx -> assertThat(ctx).getBean(TaskBoard.class).isInstanceOf(RestTaskBoard.class));
    }

    @Test
    void modeIsCaseInsensitive() {
        runner.withPropertyValues("support-bot.board.mode=MEMORY")
                .run(ctx -> assertThat(ctx.getBean(BoardProperties.class).mode()).isEqualTo(BoardProperties.Mode.MEMORY));
    }
}
