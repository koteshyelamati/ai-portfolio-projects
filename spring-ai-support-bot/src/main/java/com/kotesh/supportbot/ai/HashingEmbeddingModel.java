package com.kotesh.supportbot.ai;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collection;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.zip.CRC32;
import com.kotesh.supportbot.knowledge.MarkdownSectionSplitter;
import org.springframework.ai.document.Document;
import org.springframework.ai.embedding.Embedding;
import org.springframework.ai.embedding.EmbeddingModel;
import org.springframework.ai.embedding.EmbeddingRequest;
import org.springframework.ai.embedding.EmbeddingResponse;

/**
 * An offline {@link EmbeddingModel}: stemmed words and word pairs hashed into a fixed number
 * of dimensions (signed, so collisions cancel out rather than pile up), weighted by
 * {@code 1 + log(tf)} and, once {@link #fit} has seen the corpus, by inverse document
 * frequency. Vectors are L2-normalised, so cosine similarity is a dot product.
 *
 * <p>It knows nothing about meaning ("remove" and "delete" don't meet), which is what the
 * eval is for: it measures how far plain word overlap gets on the help articles.
 */
public class HashingEmbeddingModel implements EmbeddingModel {

    private static final double BIGRAM_WEIGHT = 0.5;

    private final int dimensions;
    private volatile Map<String, Double> idf = Map.of();

    public HashingEmbeddingModel(int dimensions) {
        if (dimensions < 64) {
            throw new IllegalArgumentException("dimensions must be at least 64");
        }
        this.dimensions = dimensions;
    }

    /**
     * Learns inverse document frequencies from the texts that will be stored. Terms found in
     * every text (like "task" in these articles) then count for little, and words the corpus
     * doesn't contain are left out of later vectors. Call it before embedding the corpus; vectors embedded before a
     * fit are not comparable with vectors embedded after it.
     */
    public void fit(Collection<String> corpus) {
        var documentFrequency = new HashMap<String, Integer>();
        for (String text : corpus) {
            for (String feature : new HashSet<>(features(text).keySet())) {
                documentFrequency.merge(feature, 1, Integer::sum);
            }
        }
        int n = corpus.size();
        var weights = new HashMap<String, Double>();
        documentFrequency.forEach((feature, df) -> weights.put(feature, Math.log(1.0 + (double) n / df)));
        this.idf = Map.copyOf(weights);
    }

    @Override
    public EmbeddingResponse call(EmbeddingRequest request) {
        var embeddings = new ArrayList<Embedding>();
        List<String> inputs = request.getInstructions();
        for (int i = 0; i < inputs.size(); i++) {
            embeddings.add(new Embedding(vector(inputs.get(i)), i));
        }
        return new EmbeddingResponse(embeddings);
    }

    /**
     * Embeds the document's text plus its section heading once more, so the heading counts
     * double. Other metadata, such as the file name, is not content and is left out.
     */
    @Override
    public float[] embed(Document document) {
        Object section = document.getMetadata().get(MarkdownSectionSplitter.SECTION);
        return vector(section == null ? document.getText() : document.getText() + "\n" + section);
    }

    @Override
    public int dimensions() {
        return dimensions;
    }

    float[] vector(String text) {
        var vector = new double[dimensions];
        Map<String, Double> weights = idf;
        for (Map.Entry<String, Integer> feature : features(text).entrySet()) {
            String key = feature.getKey();
            if (!weights.isEmpty() && !weights.containsKey(key)) {
                // Never seen in the corpus: it can't match any stored vector, and keeping it
                // would only shrink every score and make the similarity threshold mean less.
                continue;
            }
            double weight = (1.0 + Math.log(feature.getValue())) * weights.getOrDefault(key, 1.0);
            if (key.indexOf(' ') > 0) {
                weight *= BIGRAM_WEIGHT;
            }
            long hash = hash(key);
            int index = (int) ((hash & 0xffffffffL) % (dimensions - 1));
            vector[index] += ((hash >>> 32) & 1) == 0 ? weight : -weight;
        }
        double norm = 0;
        for (double v : vector) {
            norm += v * v;
        }
        norm = Math.sqrt(norm);
        var result = new float[dimensions];
        if (norm == 0) {
            // Nothing the corpus knows (or an empty text). The last dimension is kept for this
            // case and no feature hashes into it, so the vector is unit length, as vector
            // stores require, and has similarity 0 with every stored vector.
            result[dimensions - 1] = 1f;
            return result;
        }
        for (int i = 0; i < dimensions; i++) {
            result[i] = (float) (vector[i] / norm);
        }
        return result;
    }

    /** Term counts: every stemmed word, and every pair of neighbouring words ("due date"). */
    static Map<String, Integer> features(String text) {
        List<String> terms = TextFeatures.terms(text);
        var counts = new HashMap<String, Integer>();
        for (int i = 0; i < terms.size(); i++) {
            counts.merge(terms.get(i), 1, Integer::sum);
            if (i > 0) {
                counts.merge(terms.get(i - 1) + " " + terms.get(i), 1, Integer::sum);
            }
        }
        return counts;
    }

    private static long hash(String feature) {
        var crc = new CRC32();
        crc.update(feature.getBytes(StandardCharsets.UTF_8));
        long low = crc.getValue();
        crc.update(0x5f);
        return (crc.getValue() << 32) | low;
    }
}
