package com.kotesh.supportbot.ai;

import static org.assertj.core.api.Assertions.assertThat;

import com.kotesh.supportbot.ai.BoardCommandParser.Command;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

class BoardCommandParserTest {

    final BoardCommandParser parser = new BoardCommandParser(() -> LocalDate.of(2027, 1, 2));

    private Command one(String message) {
        List<Command> commands = parser.parse(message);
        assertThat(commands).as(message).hasSize(1);
        return commands.getFirst();
    }

    @Test
    void lists() {
        assertThat(one("show overdue tasks")).isEqualTo(new Command("list_tasks", Map.of("overdueOnly", true)));
        assertThat(one("List my tasks")).isEqualTo(new Command("list_tasks", Map.of()));
        assertThat(one("What tasks are in progress?")).isEqualTo(new Command("list_tasks", Map.of("status", "IN_PROGRESS")));
        assertThat(one("which tasks are done")).isEqualTo(new Command("list_tasks", Map.of("status", "DONE")));
        assertThat(one("show the to do tasks that are overdue"))
                .isEqualTo(new Command("list_tasks", Map.of("status", "TODO", "overdueOnly", true)));
        assertThat(one("what's on the board")).isEqualTo(new Command("list_tasks", Map.of()));
    }

    @Test
    void showsOneTask() {
        assertThat(one("show task 3")).isEqualTo(new Command("get_task", Map.of("id", 3L)));
        assertThat(one("What is task #12?")).isEqualTo(new Command("get_task", Map.of("id", 12L)));
    }

    @Test
    void moves() {
        assertThat(one("move task 3 to done")).isEqualTo(new Command("move_task", Map.of("id", 3L, "status", "DONE")));
        assertThat(one("Move #3 into the in progress column"))
                .isEqualTo(new Command("move_task", Map.of("id", 3L, "status", "IN_PROGRESS")));
        assertThat(one("mark task 7 as done.")).isEqualTo(new Command("move_task", Map.of("id", 7L, "status", "DONE")));
        assertThat(one("mark task 7 completed")).isEqualTo(new Command("move_task", Map.of("id", 7L, "status", "DONE")));
        assertThat(one("set task 4 to to-do")).isEqualTo(new Command("move_task", Map.of("id", 4L, "status", "TODO")));
        assertThat(one("start task 2")).isEqualTo(new Command("move_task", Map.of("id", 2L, "status", "IN_PROGRESS")));
        assertThat(one("please finish task 2")).isEqualTo(new Command("move_task", Map.of("id", 2L, "status", "DONE")));
        assertThat(one("reopen card 2")).isEqualTo(new Command("move_task", Map.of("id", 2L, "status", "TODO")));
    }

    @Test
    void deletes() {
        assertThat(one("Can you delete task 4?")).isEqualTo(new Command("delete_task", Map.of("id", 4L)));
        assertThat(one("remove #9")).isEqualTo(new Command("delete_task", Map.of("id", 9L)));
        assertThat(parser.parse("delete the old one")).isEmpty();
    }

    @Test
    void createsWithTitlePriorityAndDueDate() {
        assertThat(one("Add a task called \"Write release notes\" due 2027-01-10 with high priority"))
                .isEqualTo(new Command("create_task", Map.of("title", "Write release notes", "priority", "HIGH",
                        "dueDate", "2027-01-10")));
        assertThat(one("create a new task: Update the runbook"))
                .isEqualTo(new Command("create_task", Map.of("title", "Update the runbook")));
        assertThat(one("add task Renew the TLS certificate, low priority, due tomorrow"))
                .isEqualTo(new Command("create_task", Map.of("title", "Renew the TLS certificate", "priority", "LOW",
                        "dueDate", "2027-01-03")));
        assertThat(one("new task titled Plan the offsite due in 2 weeks"))
                .isEqualTo(new Command("create_task", Map.of("title", "Plan the offsite", "dueDate", "2027-01-16")));
        assertThat(one("make a task to call the vendor by today"))
                .isEqualTo(new Command("create_task", Map.of("title", "call the vendor", "dueDate", "2027-01-02")));
        assertThat(parser.parse("create a task")).isEmpty();
    }

    @Test
    void severalCommandsInOneMessage() {
        assertThat(parser.parse("start task 2 and delete task 5")).containsExactly(
                new Command("move_task", Map.of("id", 2L, "status", "IN_PROGRESS")),
                new Command("delete_task", Map.of("id", 5L)));
        assertThat(parser.parse("move task 1 to done; then show overdue tasks")).extracting(Command::tool)
                .containsExactly("move_task", "list_tasks");
    }

    @Test
    void aQuotedTitleKeepsItsAnd() {
        assertThat(parser.parse("add a task called \"Fix login and add tests\" due today"))
                .containsExactly(new Command("create_task", Map.of("title", "Fix login and add tests", "dueDate", "2027-01-02")));
    }

    @Test
    void questionsAreNotCommands() {
        assertThat(parser.parse("How do I delete a task?")).isEmpty();
        assertThat(parser.parse("hello there")).isEmpty();
    }
}
