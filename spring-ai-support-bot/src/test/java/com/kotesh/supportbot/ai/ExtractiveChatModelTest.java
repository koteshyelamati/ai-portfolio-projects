package com.kotesh.supportbot.ai;

import static org.assertj.core.api.Assertions.assertThat;

import com.kotesh.supportbot.chat.SupportPrompt;
import com.kotesh.supportbot.chat.SupportPrompt.Section;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.ai.chat.messages.SystemMessage;
import org.springframework.ai.chat.messages.UserMessage;
import org.springframework.ai.chat.prompt.Prompt;

class ExtractiveChatModelTest {

    private final ExtractiveChatModel model = new ExtractiveChatModel(0.4, 2);

    private static final List<Section> SECTIONS = List.of(
            new Section(1, "Tasks — Delete a task",
                    "Choose Delete on a card and confirm. Deleting is permanent: there is no undo, and the task cannot be restored afterwards."),
            new Section(2, "Data — Backups", "RDS keeps daily backups for seven days. A restore creates a new database instance."));

    private String ask(String question) {
        return model.call(new Prompt(List.of(new SystemMessage(SupportPrompt.SYSTEM),
                new UserMessage(SupportPrompt.format(SECTIONS, question))))).getResult().getOutput().getText();
    }

    @Test
    void answersWithTheBestSentencesAndCitesThem() {
        assertThat(ask("Can I restore a deleted task?"))
                .contains("cannot be restored afterwards [1].")
                .doesNotContain("[3]");
    }

    @Test
    void picksFromTheSectionThatMatches() {
        assertThat(ask("How long does RDS keep backups?")).startsWith("RDS keeps daily backups for seven days [2].");
    }

    @Test
    void sentencesAreKeptInDocumentOrder() {
        String answer = ask("How do I delete a task, is it permanent?");

        assertThat(answer.indexOf("Choose Delete")).isLessThan(answer.indexOf("Deleting is permanent"));
        assertThat(answer).contains("[1]").doesNotContain("[2]");
    }

    @Test
    void saysItDoesNotKnowWhenNothingCoversTheQuestion() {
        assertThat(ask("How do I export to Excel?")).isEqualTo(ExtractiveChatModel.NO_ANSWER);
        assertThat(ask("???")).isEqualTo(ExtractiveChatModel.NO_ANSWER);
    }

    @Test
    void saysItDoesNotKnowWithoutSections() {
        var prompt = new Prompt(new UserMessage(SupportPrompt.format(List.of(), "How do I delete a task?")));

        assertThat(model.call(prompt).getResult().getOutput().getText()).isEqualTo(ExtractiveChatModel.NO_ANSWER);
    }

    @Test
    void neverWritesMoreThanMaxSentences() {
        var one = new ExtractiveChatModel(0.0, 1);
        String answer = one.answer(SupportPrompt.format(SECTIONS, "delete task restore backups"));

        assertThat(answer.split("\\[\\d]")).hasSize(2); // one citation, then the final period
    }
}
