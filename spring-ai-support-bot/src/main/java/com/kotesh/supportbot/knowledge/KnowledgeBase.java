package com.kotesh.supportbot.knowledge;

import com.kotesh.supportbot.ai.HashingEmbeddingModel;
import com.kotesh.supportbot.config.SupportBotProperties;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.ai.document.Document;
import org.springframework.ai.embedding.EmbeddingModel;
import org.springframework.ai.vectorstore.VectorStore;
import org.springframework.core.io.Resource;
import org.springframework.core.io.support.ResourcePatternResolver;
import org.springframework.stereotype.Component;

/**
 * Loads the help articles, splits them into sections and puts the sections in the vector
 * store. Runs once when the bean is created, so the app only takes traffic with every
 * article indexed; a missing or empty knowledge folder fails start-up.
 */
@Component
public class KnowledgeBase {

    private static final Logger log = LoggerFactory.getLogger(KnowledgeBase.class);

    public record Article(String source, String title, List<String> sections) {
    }

    private final List<Article> articles;
    private final int sectionCount;

    public KnowledgeBase(SupportBotProperties properties, ResourcePatternResolver resources,
                         EmbeddingModel embeddingModel, VectorStore vectorStore) {
        var splitter = new MarkdownSectionSplitter(properties.maxSectionChars());
        var documents = new ArrayList<Document>();
        var byArticle = new LinkedHashMap<String, Article>();
        for (Resource resource : load(properties.knowledge(), resources)) {
            String source = resource.getFilename();
            List<Document> sections = splitter.split(source, read(resource));
            if (sections.isEmpty()) {
                continue;
            }
            documents.addAll(sections);
            Map<String, Object> first = sections.getFirst().getMetadata();
            byArticle.put(source, new Article(source, (String) first.get(MarkdownSectionSplitter.TITLE),
                    sections.stream().map(d -> (String) d.getMetadata().get(MarkdownSectionSplitter.SECTION)).toList()));
        }
        if (documents.isEmpty()) {
            throw new IllegalStateException("No help articles found at " + properties.knowledge());
        }
        if (embeddingModel instanceof HashingEmbeddingModel hashing) {
            hashing.fit(documents.stream().map(Document::getText).toList());
        }
        vectorStore.add(documents);
        this.articles = List.copyOf(byArticle.values());
        this.sectionCount = documents.size();
        log.info("Indexed {} sections from {} help articles", sectionCount, articles.size());
    }

    public List<Article> articles() {
        return articles;
    }

    public int sectionCount() {
        return sectionCount;
    }

    private static List<Resource> load(String pattern, ResourcePatternResolver resources) {
        try {
            return Arrays.stream(resources.getResources(pattern))
                    .filter(Resource::isReadable)
                    .sorted(Comparator.comparing(Resource::getFilename))
                    .toList();
        } catch (IOException e) {
            throw new UncheckedIOException("Can't list help articles at " + pattern, e);
        }
    }

    private static String read(Resource resource) {
        try {
            return resource.getContentAsString(StandardCharsets.UTF_8);
        } catch (IOException e) {
            throw new UncheckedIOException("Can't read " + resource.getFilename(), e);
        }
    }
}
