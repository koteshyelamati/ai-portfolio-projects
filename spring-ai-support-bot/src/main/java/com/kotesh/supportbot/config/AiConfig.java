package com.kotesh.supportbot.config;

import com.kotesh.supportbot.ai.ExtractiveChatModel;
import com.kotesh.supportbot.ai.HashingEmbeddingModel;
import org.springframework.ai.chat.client.ChatClient;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.embedding.EmbeddingModel;
import org.springframework.ai.vectorstore.SimpleVectorStore;
import org.springframework.ai.vectorstore.VectorStore;
import org.springframework.boot.autoconfigure.condition.ConditionalOnMissingBean;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * Models and the vector store. With {@code support-bot.llm=offline} (the default) the app
 * brings its own models and needs no key; with {@code openai} the {@code openai} profile turns
 * on Spring AI's OpenAI auto-configuration, which supplies both.
 */
@Configuration(proxyBeanMethods = false)
class AiConfig {

    @Configuration(proxyBeanMethods = false)
    @ConditionalOnProperty(name = "support-bot.llm", havingValue = "offline", matchIfMissing = true)
    static class Offline {

        @Bean
        HashingEmbeddingModel hashingEmbeddingModel(SupportBotProperties properties) {
            return new HashingEmbeddingModel(properties.embeddingDimensions());
        }

        @Bean
        ExtractiveChatModel extractiveChatModel(SupportBotProperties properties) {
            return new ExtractiveChatModel(properties.minCoverage(), properties.maxSentences());
        }
    }

    /** In memory; rebuilt from the articles at every start. */
    @Bean
    @ConditionalOnMissingBean(VectorStore.class)
    SimpleVectorStore vectorStore(EmbeddingModel embeddingModel) {
        return SimpleVectorStore.builder(embeddingModel).build();
    }

    @Bean
    ChatClient chatClient(ChatModel chatModel) {
        return ChatClient.builder(chatModel).build();
    }
}
