package com.kotesh.orders.dlt;

import java.util.Collection;
import java.util.List;
import org.springframework.data.jpa.repository.JpaRepository;

public interface DltReplayRepository extends JpaRepository<DltReplay, DltReplay.Position> {

    List<DltReplay> findByIdIn(Collection<DltReplay.Position> positions);
}
