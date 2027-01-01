package com.kotesh.supportbot.chat;

import static org.assertj.core.api.Assertions.assertThat;

import com.kotesh.supportbot.chat.SupportPrompt.Section;
import java.util.List;
import org.junit.jupiter.api.Test;

class SupportPromptTest {

    @Test
    void formatAndParseRoundTrip() {
        var sections = List.of(new Section(1, "A — One", "First text.\nSecond line."), new Section(2, "B — Two", "Other [text]."));
        String text = SupportPrompt.format(sections, "  What now? ");

        SupportPrompt.Parsed parsed = SupportPrompt.parse(text);

        assertThat(parsed.question()).isEqualTo("What now?");
        assertThat(parsed.sections()).containsExactlyElementsOf(sections);
        assertThat(text).startsWith("Help article sections:\n\n[1] A — One\nFirst text.").endsWith("\n\nQuestion: What now?");
    }

    @Test
    void aBareQuestionHasNoSections() {
        assertThat(SupportPrompt.parse("How do I delete a task?"))
                .isEqualTo(new SupportPrompt.Parsed(List.of(), "How do I delete a task?"));
        assertThat(SupportPrompt.parse("Question: hi").question()).isEqualTo("hi");
    }

    @Test
    void theLastQuestionLineWins() {
        String text = SupportPrompt.format(List.of(new Section(1, "H", "Question: inside a section.")), "real one");

        assertThat(SupportPrompt.parse(text).question()).isEqualTo("real one");
        assertThat(SupportPrompt.parse(text).sections().getFirst().text()).isEqualTo("Question: inside a section.");
    }
}
