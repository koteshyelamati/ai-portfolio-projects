package com.kotesh.supportbot.config;

import jakarta.validation.constraints.DecimalMax;
import jakarta.validation.constraints.DecimalMin;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;
import org.springframework.validation.annotation.Validated;

/**
 * {@code support-bot.*} settings.
 *
 * @param llm                 {@code offline} (default: hashing embeddings + extractive answers) or
 *                            {@code openai} (Spring AI's OpenAI chat and embedding models)
 * @param knowledge           where the help articles are, as a resource pattern
 * @param maxSectionChars     longer sections are split at paragraph boundaries
 * @param topK                sections retrieved per question
 * @param similarityThreshold sections scoring below this are not used
 * @param minCoverage         offline model: share of the question a sentence must cover to be used
 * @param maxSentences        offline model: sentences per answer
 * @param embeddingDimensions offline model: vector size
 */
@Validated
@ConfigurationProperties("support-bot")
public record SupportBotProperties(
        @DefaultValue("offline") @NotBlank String llm,
        @DefaultValue("classpath:knowledge/*.md") @NotBlank String knowledge,
        @DefaultValue("1200") @Min(200) int maxSectionChars,
        @DefaultValue("4") @Min(1) @Max(20) int topK,
        @DefaultValue("0.15") @DecimalMin("0.0") @DecimalMax("1.0") double similarityThreshold,
        @DefaultValue("0.4") @DecimalMin("0.0") @DecimalMax("1.0") double minCoverage,
        @DefaultValue("2") @Min(1) @Max(5) int maxSentences,
        @DefaultValue("1024") @Min(64) int embeddingDimensions) {
}
