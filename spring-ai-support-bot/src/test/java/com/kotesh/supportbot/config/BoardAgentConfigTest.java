package com.kotesh.supportbot.config;

import static org.assertj.core.api.Assertions.assertThat;

import com.kotesh.supportbot.ai.BoardCommandModel;
import com.kotesh.supportbot.board.BoardAgent;
import com.kotesh.supportbot.board.BoardTools;
import com.kotesh.supportbot.board.PendingActions;
import java.time.Clock;
import org.junit.jupiter.api.Test;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.model.openai.autoconfigure.OpenAiChatAutoConfiguration;
import org.springframework.ai.model.openai.autoconfigure.OpenAiEmbeddingAutoConfiguration;
import org.springframework.ai.model.tool.ToolCallingManager;
import org.springframework.ai.model.tool.autoconfigure.ToolCallingAutoConfiguration;
import org.springframework.ai.openai.OpenAiChatModel;
import org.springframework.ai.retry.autoconfigure.SpringAiRetryAutoConfiguration;
import org.springframework.boot.autoconfigure.AutoConfigurations;
import org.springframework.boot.autoconfigure.jackson.JacksonAutoConfiguration;
import org.springframework.boot.autoconfigure.web.client.RestClientAutoConfiguration;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.context.ApplicationContext;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Import;

/** Which model the board agent gets, and that nothing board-related exists without a board. */
class BoardAgentConfigTest {

    @Configuration(proxyBeanMethods = false)
    @Import({AiConfig.class, BoardConfig.class, BoardAgentConfig.class})
    @EnableConfigurationProperties(SupportBotProperties.class)
    static class App {
    }

    private final ApplicationContextRunner runner = new ApplicationContextRunner()
            .withConfiguration(AutoConfigurations.of(OpenAiChatAutoConfiguration.class, OpenAiEmbeddingAutoConfiguration.class,
                    JacksonAutoConfiguration.class, RestClientAutoConfiguration.class, ToolCallingAutoConfiguration.class,
                    SpringAiRetryAutoConfiguration.class))
            .withUserConfiguration(App.class);

    private static ChatModel boardModel(ApplicationContext ctx) {
        return BoardAgentConfig.boardModel(ctx.getBean(SupportBotProperties.class), ctx.getBeanProvider(ChatModel.class),
                ctx.getBeanProvider(ToolCallingManager.class), ctx.getBean(Clock.class));
    }

    @Test
    void noBoardNoAgent() {
        runner.withPropertyValues("spring.ai.model.chat=none", "spring.ai.model.embedding=none").run(ctx -> {
            assertThat(ctx).hasNotFailed();
            assertThat(ctx).doesNotHaveBean(BoardAgent.class).doesNotHaveBean(BoardTools.class)
                    .doesNotHaveBean(PendingActions.class);
        });
    }

    @Test
    void offlineAgentUsesTheCommandModel() {
        runner.withPropertyValues("spring.ai.model.chat=none", "spring.ai.model.embedding=none", "support-bot.board.mode=memory")
                .run(ctx -> {
                    assertThat(ctx).hasNotFailed().hasSingleBean(BoardAgent.class);
                    assertThat(boardModel(ctx)).isInstanceOf(BoardCommandModel.class);
                });
    }

    @Test
    void openAiAgentUsesTheOpenAiModel() {
        runner.withPropertyValues("support-bot.llm=openai", "spring.ai.model.chat=openai", "spring.ai.model.embedding=openai",
                "spring.ai.openai.api-key=test-key", "support-bot.board.mode=rest", "support-bot.board.url=http://localhost:8080")
                .run(ctx -> {
                    assertThat(ctx).hasNotFailed().hasSingleBean(BoardAgent.class);
                    assertThat(boardModel(ctx)).isInstanceOf(OpenAiChatModel.class);
                });
    }
}
