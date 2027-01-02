package com.kotesh.supportbot.config;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.kotesh.supportbot.board.InMemoryTaskBoard;
import com.kotesh.supportbot.board.RestTaskBoard;
import com.kotesh.supportbot.board.TaskBoard;
import java.time.Clock;
import org.springframework.boot.autoconfigure.condition.ConditionalOnMissingBean;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.boot.http.client.ClientHttpRequestFactoryBuilder;
import org.springframework.boot.http.client.ClientHttpRequestFactorySettings;
import org.springframework.web.client.RestClient;

/** The {@link TaskBoard} for {@code support-bot.board.mode}; none is created for {@code none}. */
@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties(BoardProperties.class)
class BoardConfig {

    @Bean
    @ConditionalOnMissingBean
    Clock clock() {
        return Clock.systemDefaultZone();
    }

    @Bean
    @ConditionalOnProperty(name = "support-bot.board.mode", havingValue = "memory")
    InMemoryTaskBoard inMemoryTaskBoard(Clock clock) {
        return new InMemoryTaskBoard(clock);
    }

    @Bean
    @ConditionalOnProperty(name = "support-bot.board.mode", havingValue = "rest")
    RestTaskBoard restTaskBoard(BoardProperties properties, RestClient.Builder builder, ObjectMapper mapper) {
        if (properties.url() == null) {
            throw new IllegalStateException("support-bot.board.url is required when support-bot.board.mode=rest");
        }
        var settings = ClientHttpRequestFactorySettings.defaults()
                .withConnectTimeout(properties.connectTimeout())
                .withReadTimeout(properties.readTimeout());
        return new RestTaskBoard(builder.clone()
                .baseUrl(properties.url().toString())
                .requestFactory(ClientHttpRequestFactoryBuilder.detect().build(settings)), mapper);
    }
}
