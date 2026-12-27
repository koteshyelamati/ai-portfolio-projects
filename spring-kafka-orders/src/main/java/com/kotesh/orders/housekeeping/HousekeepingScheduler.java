package com.kotesh.orders.housekeeping;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
@ConditionalOnProperty(prefix = "orders.housekeeping", name = "enabled", havingValue = "true", matchIfMissing = true)
public class HousekeepingScheduler {

    private static final Logger log = LoggerFactory.getLogger(HousekeepingScheduler.class);

    private final Housekeeper housekeeper;

    public HousekeepingScheduler(Housekeeper housekeeper) {
        this.housekeeper = housekeeper;
    }

    @Scheduled(initialDelayString = "${orders.housekeeping.initial-delay:1m}",
               fixedDelayString = "${orders.housekeeping.interval:1h}")
    public void run() {
        try {
            housekeeper.run();
        } catch (RuntimeException e) {
            log.warn("Housekeeping run failed: {}", e.toString());
        }
    }
}
