package com.kotesh.orders.metrics;

import io.micrometer.cloudwatch2.CloudWatchConfig;
import io.micrometer.cloudwatch2.CloudWatchMeterRegistry;
import io.micrometer.core.instrument.Clock;
import io.micrometer.core.instrument.config.MeterFilter;
import java.time.Duration;
import org.springframework.boot.autoconfigure.condition.ConditionalOnMissingBean;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import software.amazon.awssdk.services.cloudwatch.CloudWatchAsyncClient;

/**
 * Pushes the service's own {@code orders.*} meters to CloudWatch (on in the aws profile), so the
 * outbox lag can drive a CloudWatch alarm. Prometheus keeps getting everything. JVM, HTTP and
 * Kafka client meters are not sent: every CloudWatch metric is billed.
 */
@Configuration(proxyBeanMethods = false)
@ConditionalOnProperty(prefix = "orders.cloudwatch", name = "enabled", havingValue = "true")
@EnableConfigurationProperties(CloudWatchMetricsConfig.Settings.class)
public class CloudWatchMetricsConfig {

    /** Only meters with this prefix are pushed. */
    static final String PREFIX = "orders.";

    @ConfigurationProperties(prefix = "orders.cloudwatch")
    public record Settings(
            boolean enabled,
            @DefaultValue("spring-kafka-orders") String namespace,
            @DefaultValue("1m") Duration step) {
    }

    /** Region and credentials from the default AWS chain (AWS_REGION + the ECS task role). */
    @Bean(destroyMethod = "close")
    @ConditionalOnMissingBean
    CloudWatchAsyncClient cloudWatchAsyncClient() {
        return CloudWatchAsyncClient.create();
    }

    @Bean
    CloudWatchMeterRegistry cloudWatchMeterRegistry(Settings settings, CloudWatchAsyncClient client) {
        return registry(settings, client, Clock.SYSTEM);
    }

    static CloudWatchMeterRegistry registry(Settings settings, CloudWatchAsyncClient client, Clock clock) {
        CloudWatchConfig config = new CloudWatchConfig() {
            @Override
            public String get(String key) {
                return null;
            }

            @Override
            public String namespace() {
                return settings.namespace();
            }

            @Override
            public Duration step() {
                return settings.step();
            }
        };
        CloudWatchMeterRegistry registry = new CloudWatchMeterRegistry(config, clock, client);
        registry.config().meterFilter(MeterFilter.denyUnless(id -> id.getName().startsWith(PREFIX)));
        return registry;
    }
}
