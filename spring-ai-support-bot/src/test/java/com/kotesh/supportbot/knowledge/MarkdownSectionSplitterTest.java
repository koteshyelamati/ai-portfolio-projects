package com.kotesh.supportbot.knowledge;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.ai.document.Document;

class MarkdownSectionSplitterTest {

    private final MarkdownSectionSplitter splitter = new MarkdownSectionSplitter(200);

    @Test
    void oneDocumentPerSectionWithTitleAndHeadingInTheText() {
        List<Document> docs = splitter.split("guide.md", """
                # The guide

                Some intro text.

                ## First step
                Do this
                and that.

                ## Second step

                Then this.
                """);

        assertThat(docs).extracting(d -> d.getMetadata().get("section"))
                .containsExactly("Overview", "First step", "Second step");
        assertThat(docs).allSatisfy(d -> {
            assertThat(d.getMetadata()).containsEntry("source", "guide.md").containsEntry("title", "The guide");
        });
        assertThat(docs.get(1).getText()).isEqualTo("The guide — First step\n\nDo this and that.");
        assertThat(docs.get(2).getMetadata()).containsEntry("anchor", "second-step");
    }

    @Test
    void noIntroMeansNoOverviewAndAMissingTitleComesFromTheFileName() {
        List<Document> docs = splitter.split("due-dates.md", "## Only section\nText.\n");

        assertThat(docs).hasSize(1);
        assertThat(docs.getFirst().getMetadata()).containsEntry("title", "due dates").containsEntry("section", "Only section");
    }

    @Test
    void longSectionsAreSplitAtParagraphs() {
        String paragraph = "word ".repeat(30).strip() + ".";
        List<Document> docs = splitter.split("long.md", "# Long\n\n## Big\n\n" + paragraph + "\n\n" + paragraph + "\n\n" + paragraph);

        assertThat(docs).extracting(d -> d.getMetadata().get("section"))
                .containsExactly("Big (part 1)", "Big (part 2)", "Big (part 3)");
        assertThat(docs).extracting(d -> d.getMetadata().get("anchor")).containsExactly("big-1", "big-2", "big-3");
        assertThat(docs).allSatisfy(d -> assertThat(d.getText()).startsWith("Long — Big (part "));
    }

    @Test
    void idsAreStableAcrossRunsAndDifferBetweenSections() {
        String md = "# T\n\n## A\nx\n\n## B\ny\n";
        List<Document> first = splitter.split("t.md", md);
        List<Document> second = splitter.split("t.md", md);

        assertThat(first).extracting(Document::getId).isEqualTo(second.stream().map(Document::getId).toList());
        assertThat(first.get(0).getId()).isNotEqualTo(first.get(1).getId());
        assertThat(splitter.split("other.md", md).getFirst().getId()).isNotEqualTo(first.getFirst().getId());
    }

    @Test
    void emptySectionsAreDropped() {
        assertThat(splitter.split("e.md", "# E\n\n## Empty\n\n## Full\ntext\n"))
                .extracting(d -> d.getMetadata().get("section")).containsExactly("Full");
    }

    @Test
    void slugsAreLowerCaseAsciiWithDashes() {
        assertThat(MarkdownSectionSplitter.slug("409 Conflict")).isEqualTo("409-conflict");
        assertThat(MarkdownSectionSplitter.slug("  Priorities, due dates & café ")).isEqualTo("priorities-due-dates-cafe");
    }

    @Test
    void rejectsATinyChunkSize() {
        assertThatThrownBy(() -> new MarkdownSectionSplitter(50)).isInstanceOf(IllegalArgumentException.class);
    }
}
