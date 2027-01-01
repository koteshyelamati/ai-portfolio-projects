package com.kotesh.supportbot.knowledge;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.kotesh.supportbot.ai.HashingEmbeddingModel;
import com.kotesh.supportbot.config.SupportBotProperties;
import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.ai.vectorstore.SearchRequest;
import org.springframework.ai.vectorstore.SimpleVectorStore;
import org.springframework.core.io.support.PathMatchingResourcePatternResolver;

class KnowledgeBaseTest {

    private static SupportBotProperties properties(String pattern) {
        return new SupportBotProperties("offline", pattern, 1200, 4, 0.1, 0.4, 2, 512);
    }

    @Test
    void indexesEveryArticleInFileNameOrder(@TempDir Path dir) throws Exception {
        Files.writeString(dir.resolve("b-backups.md"), "# Backups\n\n## Retention\nBackups are kept for seven days.\n");
        Files.writeString(dir.resolve("a-tasks.md"), "# Tasks\n\n## Delete\nDeleting is permanent.\n\n## Edit\nSaving replaces every field.\n");
        Files.writeString(dir.resolve("notes.txt"), "not an article");
        var embedding = new HashingEmbeddingModel(512);
        var store = SimpleVectorStore.builder(embedding).build();

        var kb = new KnowledgeBase(properties("file:" + dir + "/*.md"), new PathMatchingResourcePatternResolver(), embedding, store);

        assertThat(kb.sectionCount()).isEqualTo(3);
        assertThat(kb.articles()).extracting(KnowledgeBase.Article::source).containsExactly("a-tasks.md", "b-backups.md");
        assertThat(kb.articles().getFirst().sections()).containsExactly("Delete", "Edit");
        assertThat(store.similaritySearch(SearchRequest.builder().query("how long are backups kept").topK(1).build()))
                .singleElement().satisfies(d -> assertThat(d.getMetadata()).containsEntry("section", "Retention"));
    }

    @Test
    void failsWithoutArticles(@TempDir Path dir) {
        var embedding = new HashingEmbeddingModel(512);
        var store = SimpleVectorStore.builder(embedding).build();

        assertThatThrownBy(() -> new KnowledgeBase(properties("file:" + dir + "/*.md"), new PathMatchingResourcePatternResolver(), embedding, store))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("No help articles");
    }

    @Test
    void theBundledArticlesAllHaveATitleAndSections() {
        var embedding = new HashingEmbeddingModel(512);
        var kb = new KnowledgeBase(properties("classpath:knowledge/*.md"), new PathMatchingResourcePatternResolver(), embedding,
                SimpleVectorStore.builder(embedding).build());

        assertThat(kb.articles()).hasSize(6);
        assertThat(kb.articles()).allSatisfy(a -> {
            assertThat(a.title()).isNotBlank().doesNotContain(".md");
            assertThat(a.sections()).isNotEmpty().doesNotHaveDuplicates();
        });
    }
}
