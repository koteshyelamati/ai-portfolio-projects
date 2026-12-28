package com.kotesh.orders.config;

import static org.assertj.core.api.Assertions.assertThat;

import java.io.IOException;
import java.util.List;
import java.util.Map;
import javax.security.auth.spi.LoginModule;
import org.apache.kafka.common.security.auth.AuthenticateCallbackHandler;
import org.junit.jupiter.api.Test;
import org.springframework.boot.autoconfigure.kafka.KafkaProperties;
import org.springframework.boot.context.properties.bind.Binder;
import org.springframework.boot.env.YamlPropertySourceLoader;
import org.springframework.core.env.StandardEnvironment;
import org.springframework.core.io.ClassPathResource;

/** The aws profile must turn on MSK IAM auth for every Kafka client the service creates. */
class AwsProfileTest {

    private static final Map<String, String> IAM = Map.of(
            "security.protocol", "SASL_SSL",
            "sasl.mechanism", "AWS_MSK_IAM",
            "sasl.client.callback.handler.class", "software.amazon.msk.auth.iam.IAMClientCallbackHandler");

    private static KafkaProperties bind(String... files) throws IOException {
        StandardEnvironment env = new StandardEnvironment();
        YamlPropertySourceLoader loader = new YamlPropertySourceLoader();
        for (String file : files) {
            // Later files win, as with profile-specific files in Spring Boot.
            loader.load(file, new ClassPathResource(file)).forEach(env.getPropertySources()::addFirst);
        }
        return Binder.get(env).bind("spring.kafka", KafkaProperties.class).get();
    }

    @Test
    void producerConsumerAndAdminUseIamAuth() throws IOException {
        KafkaProperties kafka = bind("application.yml", "application-aws.yml");

        List<Map<String, Object>> clients = List.of(
                kafka.buildProducerProperties(null), kafka.buildConsumerProperties(null), kafka.buildAdminProperties(null));
        for (Map<String, Object> client : clients) {
            assertThat(client).containsAllEntriesOf(IAM);
            assertThat((String) client.get("sasl.jaas.config"))
                    .startsWith("software.amazon.msk.auth.iam.IAMLoginModule required");
        }
        // The base settings still apply on top of the profile.
        assertThat(kafka.buildProducerProperties(null))
                .containsEntry("acks", "all")
                .containsEntry("enable.idempotence", "true");
    }

    @Test
    void defaultProfileStaysPlaintext() throws IOException {
        KafkaProperties kafka = bind("application.yml");

        assertThat(kafka.buildProducerProperties(null)).doesNotContainKeys("security.protocol", "sasl.mechanism");
    }

    @Test
    void callbackHandlerAndLoginModuleAreOnTheClasspath() throws Exception {
        // Kafka only loads these when it first connects, so a typo would pass every other test.
        Class<?> handler = Class.forName(IAM.get("sasl.client.callback.handler.class"));
        assertThat(AuthenticateCallbackHandler.class).isAssignableFrom(handler);

        String jaas = bind("application.yml", "application-aws.yml").getProperties().get("sasl.jaas.config");
        assertThat(jaas).endsWith(" required;");
        String module = jaas.substring(0, jaas.indexOf(' '));
        assertThat(LoginModule.class).isAssignableFrom(Class.forName(module));
    }
}
