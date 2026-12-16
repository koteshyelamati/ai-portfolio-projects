package com.kotesh.tasks;

import java.time.Clock;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
class ClockConfig {

    /** Injected so "overdue" logic can be tested against a fixed date. */
    @Bean
    Clock clock() {
        return Clock.systemDefaultZone();
    }
}
