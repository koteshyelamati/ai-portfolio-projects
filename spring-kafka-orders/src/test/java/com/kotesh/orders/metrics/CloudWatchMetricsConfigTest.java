package com.kotesh.orders.metrics;

import static org.assertj.core.api.Assertions.assertThat;

import io.micrometer.cloudwatch2.CloudWatchMeterRegistry;
import io.micrometer.core.instrument.MockClock;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.stream.Collectors;
import org.junit.jupiter.api.Test;
import org.springframework.boot.autoconfigure.AutoConfigurations;
import org.springframework.boot.autoconfigure.context.ConfigurationPropertiesAutoConfiguration;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import software.amazon.awssdk.services.cloudwatch.CloudWatchAsyncClient;
import software.amazon.awssdk.services.cloudwatch.model.Dimension;
import software.amazon.awssdk.services.cloudwatch.model.MetricDatum;
import software.amazon.awssdk.services.cloudwatch.model.PutMetricDataRequest;
import software.amazon.awssdk.services.cloudwatch.model.PutMetricDataResponse;

/**
 * What actually reaches PutMetricData. The outbox-lag alarm in deploy/template.yaml uses the
 * name, unit and namespace asserted here (deploy/tests/test_template.py reads LAG_METRIC from this file).
 */
class CloudWatchMetricsConfigTest {

    /** Micrometer's CloudWatch registry appends the statistic: gauges become {@code <name>.value}. */
    static final String LAG_METRIC = "orders.outbox.oldest.unsent.age.value";

    /** Records requests instead of calling AWS. */
    static final class RecordingClient implements CloudWatchAsyncClient {
        final List<PutMetricDataRequest> requests = new CopyOnWriteArrayList<>();

        @Override
        public CompletableFuture<PutMetricDataResponse> putMetricData(PutMetricDataRequest request) {
            requests.add(request);
            return CompletableFuture.completedFuture(PutMetricDataResponse.builder().build());
        }

        @Override
        public String serviceName() {
            return "cloudwatch";
        }

        @Override
        public void close() {
        }

        List<MetricDatum> data() {
            return requests.stream().flatMap(r -> r.metricData().stream()).toList();
        }
    }

    private final RecordingClient client = new RecordingClient();
    private final MockClock clock = new MockClock();
    private final CloudWatchMeterRegistry registry = CloudWatchMetricsConfig.registry(
            new CloudWatchMetricsConfig.Settings(true, "orders-test", Duration.ofMinutes(1)), client, clock);

    private List<MetricDatum> publish() {
        clock.add(Duration.ofMinutes(1));
        registry.close(); // publishes once more on close
        return client.data();
    }

    @Test
    void outboxLagIsPublishedInMillisecondsUnderTheConfiguredNamespace() {
        OrdersMetrics metrics = new OrdersMetrics(registry);
        metrics.outboxLag(4, 90_000);

        List<MetricDatum> data = publish();

        assertThat(client.requests).allSatisfy(r -> assertThat(r.namespace()).isEqualTo("orders-test"));
        MetricDatum lag = data.stream().filter(d -> d.metricName().equals(LAG_METRIC)).findFirst().orElseThrow();
        // The registry's base time unit, not the seconds Prometheus shows.
        assertThat(lag.unitAsString()).isEqualTo("Milliseconds");
        assertThat(lag.value()).isEqualTo(90_000.0);
        assertThat(lag.dimensions()).isEmpty(); // the alarm names no dimensions
        MetricDatum unsent = data.stream().filter(d -> d.metricName().equals("orders.outbox.unsent.value")).findFirst().orElseThrow();
        assertThat(unsent.value()).isEqualTo(4.0);
    }

    @Test
    void tagsBecomeDimensionsAndCountersReportTheStepCount() {
        OrdersMetrics metrics = new OrdersMetrics(registry);
        metrics.paymentOutcome("CONFIRMED");
        metrics.paymentOutcome("CONFIRMED");
        metrics.paymentOutcome("DECLINED");

        Map<String, Double> byOutcome = publish().stream()
                .filter(d -> d.metricName().equals("orders.payments.count"))
                .filter(d -> d.value() > 0)
                .collect(Collectors.toMap(
                        d -> d.dimensions().stream().filter(x -> x.name().equals("outcome")).map(Dimension::value).findFirst().orElseThrow(),
                        MetricDatum::value, Double::sum));

        assertThat(byOutcome).containsExactlyInAnyOrderEntriesOf(Map.of("CONFIRMED", 2.0, "DECLINED", 1.0));
    }

    @Test
    void onlyTheServicesOwnMetersArePushed() {
        new OrdersMetrics(registry);
        registry.counter("http.server.requests").increment();
        registry.gauge("jvm.memory.used", 123);

        assertThat(publish()).isNotEmpty().allSatisfy(d -> assertThat(d.metricName()).startsWith("orders."));
    }

    @Test
    void registryExistsOnlyWhenEnabled() {
        ApplicationContextRunner runner = new ApplicationContextRunner()
                .withConfiguration(AutoConfigurations.of(ConfigurationPropertiesAutoConfiguration.class))
                .withUserConfiguration(CloudWatchMetricsConfig.class)
                .withBean(CloudWatchAsyncClient.class, RecordingClient::new);

        runner.run(context -> assertThat(context).doesNotHaveBean(CloudWatchMeterRegistry.class));
        runner.withPropertyValues("orders.cloudwatch.enabled=true", "orders.cloudwatch.namespace=stack-ns")
                .run(context -> {
                    assertThat(context).hasSingleBean(CloudWatchMeterRegistry.class);
                    assertThat(context.getBean(CloudWatchMetricsConfig.Settings.class).namespace()).isEqualTo("stack-ns");
                });
    }
}
