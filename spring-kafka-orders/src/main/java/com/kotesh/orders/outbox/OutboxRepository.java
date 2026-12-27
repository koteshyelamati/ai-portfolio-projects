package com.kotesh.orders.outbox;

import jakarta.persistence.LockModeType;
import java.time.Instant;
import java.util.Collection;
import java.util.List;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface OutboxRepository extends JpaRepository<OutboxEvent, Long> {

    /**
     * Oldest unsent rows, locked {@code FOR UPDATE} (no SKIP LOCKED): a second relay instance
     * waits for the first one's batch and then re-checks {@code sent_at}, so rows are neither
     * sent twice nor sent out of order across instances.
     */
    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select e from OutboxEvent e where e.sentAt is null order by e.id")
    List<OutboxEvent> lockUnsent(Pageable page);

    long countBySentAtIsNull();

    @Query("select min(e.createdAt) from OutboxEvent e where e.sentAt is null")
    Instant findOldestUnsentCreatedAt();

    List<OutboxEvent> findByAggregateIdOrderByIdAsc(java.util.UUID aggregateId);

    /** Ids of rows sent before {@code cutoff}, oldest first; unsent rows are never returned. */
    @Query("select e.id from OutboxEvent e where e.sentAt is not null and e.sentAt < :cutoff order by e.id")
    List<Long> findSentBefore(@Param("cutoff") Instant cutoff, Pageable page);

    @Modifying
    @Query("delete from OutboxEvent e where e.id in :ids and e.sentAt is not null")
    int deleteSentByIds(@Param("ids") Collection<Long> ids);
}
