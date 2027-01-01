package com.kotesh.supportbot.config;

import static org.assertj.core.api.Assertions.assertThat;

import com.kotesh.supportbot.ai.ExtractiveChatModel;
import com.kotesh.supportbot.ai.HashingEmbeddingModel;
import org.junit.jupiter.api.Test;
import org.springframework.ai.chat.client.ChatClient;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.embedding.EmbeddingModel;
import org.springframework.ai.model.openai.autoconfigure.OpenAiChatAutoConfiguration;
import org.springframework.ai.model.openai.autoconfigure.OpenAiEmbeddingAutoConfiguration;
import org.springframework.ai.model.tool.autoconfigure.ToolCallingAutoConfiguration;
import org.springframework.ai.openai.OpenAiChatModel;
import org.springframework.ai.openai.OpenAiEmbeddingModel;
import org.springframework.ai.retry.autoconfigure.SpringAiRetryAutoConfiguration;
import org.springframework.ai.vectorstore.VectorStore;
import org.springframework.boot.autoconfigure.AutoConfigurations;
import org.springframework.boot.autoconfigure.web.client.RestClientAutoConfiguration;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Import;

/**
 * Which models are wired for each {@code support-bot.llm}, without starting the whole app
 * (with openai it would embed the articles through the API at start-up, and CI has no key).
 * The property values are the ones application.yml and application-openai.yml set.
 */
class AiConfigTest {

    @Configuration(proxyBeanMethods = false)
    @Import(AiConfig.class)
    @EnableConfigurationProperties(SupportBotProperties.class)
    static class Models {
    }

    private final ApplicationContextRunner runner = new ApplicationContextRunner()
            .withConfiguration(AutoConfigurations.of(OpenAiChatAutoConfiguration.class, OpenAiEmbeddingAutoConfiguration.class,
                    RestClientAutoConfiguration.class, ToolCallingAutoConfiguration.class, SpringAiRetryAutoConfiguration.class))
            .withUserConfiguration(Models.class);

    @Test
    void offlineByDefault() {
        runner.withPropertyValues("spring.ai.model.chat=none", "spring.ai.model.embedding=none").run(context -> {
            assertThat(context).hasNotFailed();
            assertThat(context.getBean(ChatModel.class)).isInstanceOf(ExtractiveChatModel.class);
            assertThat(context.getBean(EmbeddingModel.class)).isInstanceOf(HashingEmbeddingModel.class);
            assertThat(context).hasSingleBean(VectorStore.class).hasSingleBean(ChatClient.class);
        });
    }

    @Test
    void openAiWhenSelected() {
        runner.withPropertyValues("support-bot.llm=openai", "spring.ai.model.chat=openai", "spring.ai.model.embedding=openai",
                "spring.ai.openai.api-key=test-key").run(context -> {
            assertThat(context).hasNotFailed();
            assertThat(context.getBean(ChatModel.class)).isInstanceOf(OpenAiChatModel.class);
            assertThat(context.getBean(EmbeddingModel.class)).isInstanceOf(OpenAiEmbeddingModel.class);
            assertThat(context).doesNotHaveBean(HashingEmbeddingModel.class).doesNotHaveBean(ExtractiveChatModel.class);
        });
    }
}
