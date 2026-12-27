package com.kotesh.orders.consumer;

import java.time.Instant;
import java.util.Collection;
import java.util.List;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface ProcessedEventRepository extends JpaRepository<ProcessedEvent, ProcessedEvent.Key> {

    @Query("select p.id from ProcessedEvent p where p.processedAt < :cutoff order by p.processedAt")
    List<ProcessedEvent.Key> findProcessedBefore(@Param("cutoff") Instant cutoff, Pageable page);

    @Modifying
    @Query("delete from ProcessedEvent p where p.id in :ids")
    int deleteByIds(@Param("ids") Collection<ProcessedEvent.Key> ids);
}
