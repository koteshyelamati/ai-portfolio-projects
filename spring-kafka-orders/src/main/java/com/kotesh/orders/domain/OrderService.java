package com.kotesh.orders.domain;

import com.kotesh.orders.outbox.EventType;
import com.kotesh.orders.outbox.OutboxWriter;
import java.time.Clock;
import java.util.Optional;
import java.util.UUID;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * Every state change and its outbox event are written in one transaction: either both are
 * committed or neither is, so no event is lost and none is published for a rolled-back change.
 */
@Service
public class OrderService {

    /** @param replayed true when an earlier request with the same Idempotency-Key created it */
    public record PlaceResult(Order order, boolean replayed) {
    }

    private final OrderRepository orders;
    private final OutboxWriter outbox;
    private final Clock clock;
    private final TransactionTemplate tx;
    private final TransactionTemplate readOnlyTx;

    public OrderService(OrderRepository orders, OutboxWriter outbox, Clock clock, PlatformTransactionManager txManager) {
        this.orders = orders;
        this.outbox = outbox;
        this.clock = clock;
        this.tx = new TransactionTemplate(txManager);
        this.readOnlyTx = new TransactionTemplate(txManager);
        this.readOnlyTx.setReadOnly(true);
    }

    public PlaceResult place(PlaceOrderCommand command, String idempotencyKey) {
        if (idempotencyKey == null) {
            return tx.execute(status -> new PlaceResult(insert(command, null, null), false));
        }
        String fingerprint = command.fingerprint();
        Optional<PlaceResult> earlier = findReplay(idempotencyKey, fingerprint);
        if (earlier.isPresent()) {
            return earlier.get();
        }
        try {
            return tx.execute(status -> new PlaceResult(insert(command, idempotencyKey, fingerprint), false));
        } catch (DataIntegrityViolationException e) {
            // A concurrent request with the same key committed first.
            return findReplay(idempotencyKey, fingerprint).orElseThrow(() -> e);
        }
    }

    private Optional<PlaceResult> findReplay(String key, String fingerprint) {
        return readOnlyTx.execute(status -> orders.findByIdempotencyKey(key).map(existing -> {
            if (!fingerprint.equals(existing.getRequestHash())) {
                throw new IdempotencyKeyReusedException(key);
            }
            return new PlaceResult(existing, true);
        }));
    }

    private Order insert(PlaceOrderCommand command, String key, String fingerprint) {
        Order order = Order.place(command.customerId(), command.currency(), command.toOrderLines(), clock.instant());
        if (key != null) {
            order.recordIdempotencyKey(key, fingerprint);
        }
        orders.saveAndFlush(order);
        outbox.append(EventType.ORDER_PLACED, order, order.getVersion());
        return order;
    }

    public Order get(UUID id) {
        return readOnlyTx.execute(status -> orders.findById(id).orElseThrow(() -> new OrderNotFoundException(id)));
    }

    public Page<Order> list(OrderStatus status, Pageable page) {
        return readOnlyTx.execute(s -> status == null ? orders.findAll(page) : orders.findByStatus(status, page));
    }

    public Order cancel(UUID id, String reason) {
        return tx.execute(status -> {
            Order order = orders.findById(id).orElseThrow(() -> new OrderNotFoundException(id));
            order.cancel(reason, clock.instant());
            return changed(order, EventType.ORDER_CANCELLED);
        });
    }

    public Order confirm(UUID id) {
        return tx.execute(status -> {
            Order order = orders.findById(id).orElseThrow(() -> new OrderNotFoundException(id));
            order.confirm(clock.instant());
            return changed(order, EventType.ORDER_CONFIRMED);
        });
    }

    private Order changed(Order order, EventType type) {
        Order saved = orders.saveAndFlush(order);
        outbox.append(type, saved, saved.getVersion());
        return saved;
    }
}
