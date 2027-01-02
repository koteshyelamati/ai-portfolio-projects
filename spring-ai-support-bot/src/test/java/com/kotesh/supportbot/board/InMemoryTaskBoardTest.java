package com.kotesh.supportbot.board;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.kotesh.supportbot.board.TaskBoard.NewTask;
import com.kotesh.supportbot.board.TaskBoard.Priority;
import com.kotesh.supportbot.board.TaskBoard.Status;
import com.kotesh.supportbot.board.TaskBoard.TaskBoardException;
import com.kotesh.supportbot.board.TaskBoard.TaskNotFoundException;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import org.junit.jupiter.api.Test;

class InMemoryTaskBoardTest {

    static final Clock CLOCK = Clock.fixed(Instant.parse("2027-01-02T10:00:00Z"), ZoneOffset.UTC);
    final InMemoryTaskBoard board = new InMemoryTaskBoard(CLOCK);

    @Test
    void newTasksStartInTodoWithMediumPriority() {
        var task = board.create(new NewTask("  Write release notes ", null, null, null));
        assertThat(task.id()).isEqualTo(1);
        assertThat(task.title()).isEqualTo("Write release notes");
        assertThat(task.status()).isEqualTo(Status.TODO);
        assertThat(task.priority()).isEqualTo(Priority.MEDIUM);
        assertThat(task.createdAt()).isEqualTo(CLOCK.instant());
        assertThat(board.create(new NewTask("Second", null, Priority.HIGH, null)).id()).isEqualTo(2);
    }

    @Test
    void overdueMeansDueBeforeTodayAndNotDone() {
        long yesterday = board.create(new NewTask("a", null, null, LocalDate.of(2027, 1, 1))).id();
        board.create(new NewTask("b", null, null, LocalDate.of(2027, 1, 2)));
        board.create(new NewTask("c", null, null, null));
        long doneLate = board.create(new NewTask("d", null, null, LocalDate.of(2026, 12, 1))).id();
        board.move(doneLate, Status.DONE);

        assertThat(board.list(null, true)).extracting(TaskBoard.Task::id).containsExactly(yesterday);
        assertThat(board.get(doneLate).overdue()).isFalse();
    }

    @Test
    void listFiltersByStatusInIdOrder() {
        board.create(new NewTask("a", null, null, null));
        long b = board.create(new NewTask("b", null, null, null)).id();
        board.create(new NewTask("c", null, null, null));
        board.move(b, Status.IN_PROGRESS);
        assertThat(board.list(null, false)).extracting(TaskBoard.Task::title).containsExactly("a", "b", "c");
        assertThat(board.list(Status.IN_PROGRESS, false)).extracting(TaskBoard.Task::title).containsExactly("b");
        assertThat(board.list(Status.DONE, false)).isEmpty();
    }

    @Test
    void unknownIdsAreNotFound() {
        assertThatThrownBy(() -> board.get(9)).isInstanceOf(TaskNotFoundException.class).hasMessageContaining("no task 9");
        assertThatThrownBy(() -> board.move(9, Status.DONE)).isInstanceOf(TaskNotFoundException.class);
        assertThatThrownBy(() -> board.delete(9)).isInstanceOf(TaskNotFoundException.class);
    }

    @Test
    void deleteRemovesTheTask() {
        long id = board.create(new NewTask("a", null, null, null)).id();
        board.delete(id);
        assertThat(board.list(null, false)).isEmpty();
        assertThatThrownBy(() -> board.delete(id)).isInstanceOf(TaskNotFoundException.class);
    }

    @Test
    void validatesLikeTheApi() {
        assertThatThrownBy(() -> board.create(new NewTask(" ", null, null, null)))
                .isInstanceOf(TaskBoardException.class).hasMessage("title: must not be blank");
        assertThatThrownBy(() -> board.create(new NewTask("x".repeat(121), null, null, null)))
                .isInstanceOf(TaskBoardException.class).hasMessageContaining("title: size");
        assertThatThrownBy(() -> board.create(new NewTask("ok", "x".repeat(2001), null, null)))
                .isInstanceOf(TaskBoardException.class).hasMessageContaining("description: size");
    }

    @Test
    void clearRestartsIds() {
        board.create(new NewTask("a", null, null, null));
        board.clear();
        assertThat(board.create(new NewTask("b", null, null, null)).id()).isEqualTo(1);
    }
}
