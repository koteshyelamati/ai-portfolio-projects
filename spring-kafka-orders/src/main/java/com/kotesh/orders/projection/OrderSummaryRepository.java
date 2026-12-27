package com.kotesh.orders.projection;

import jakarta.persistence.LockModeType;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface OrderSummaryRepository extends JpaRepository<OrderSummary, UUID> {

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select s from OrderSummary s where s.orderId = :id")
    Optional<OrderSummary> lockById(@Param("id") UUID id);

    List<OrderSummary> findByCustomerIdOrderByOccurredAtDesc(String customerId, Pageable page);

    interface StatusCount {
        String getStatus();

        long getOrders();
    }

    @Query("select s.status as status, count(s) as orders from OrderSummary s where s.customerId = :customerId group by s.status")
    List<StatusCount> countByStatus(@Param("customerId") String customerId);
}
