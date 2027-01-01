package com.kotesh.supportbot.chat;

import static org.assertj.core.api.Assertions.assertThat;

import com.kotesh.supportbot.ai.HashingEmbeddingModel;
import com.kotesh.supportbot.chat.SupportService.Answer;
import com.kotesh.supportbot.chat.SupportService.Citation;
import com.kotesh.supportbot.chat.SupportService.Role;
import com.kotesh.supportbot.chat.SupportService.Turn;
import com.kotesh.supportbot.config.SupportBotProperties;
import com.kotesh.supportbot.knowledge.MarkdownSectionSplitter;
import java.util.ArrayList;
import java.util.List;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.ai.chat.client.ChatClient;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.messages.Message;
import org.springframework.ai.chat.messages.MessageType;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.model.Generation;
import org.springframework.ai.chat.prompt.Prompt;
import org.springframework.ai.document.Document;
import org.springframework.ai.vectorstore.SimpleVectorStore;

class SupportServiceTest {

    /** Replies with a fixed text and keeps the prompts it was sent. */
    static class ScriptedModel implements ChatModel {
        String reply = "";
        final List<Prompt> prompts = new ArrayList<>();

        @Override
        public ChatResponse call(Prompt prompt) {
            prompts.add(prompt);
            return new ChatResponse(List.of(new Generation(new AssistantMessage(reply))));
        }
    }

    private final ScriptedModel model = new ScriptedModel();
    private SupportService service;

    @BeforeEach
    void setUp() {
        var embedding = new HashingEmbeddingModel(512);
        var store = SimpleVectorStore.builder(embedding).build();
        List<Document> docs = new MarkdownSectionSplitter(1200).split("help.md", """
                # Help

                ## Delete a task
                Deleting a task is permanent and it cannot be restored.

                ## Backups
                Backups are kept for seven days.

                ## Due dates
                A due date is optional.
                """);
        embedding.fit(docs.stream().map(Document::getText).toList());
        store.add(docs);
        var properties = new SupportBotProperties("offline", "classpath:knowledge/*.md", 1200, 2, 0.1, 0.4, 2, 512);
        service = new SupportService(ChatClient.builder(model).build(), store, properties);
    }

    @Test
    void sendsTheRetrievedSectionsNumberedWithTheQuestionAndCitesWhatTheModelUsed() {
        model.reply = "It is permanent [1].";

        Answer answer = service.answer("Can a deleted task be restored?", List.of());

        assertThat(answer.grounded()).isTrue();
        assertThat(answer.answer()).isEqualTo("It is permanent [1].");
        assertThat(answer.citations()).singleElement().satisfies(c -> {
            assertThat(c.section()).isEqualTo("Delete a task");
            assertThat(c.anchor()).isEqualTo("delete-a-task");
            assertThat(c.source()).isEqualTo("help.md");
            assertThat(c.score()).isPositive();
        });
        String user = model.prompts.getFirst().getUserMessage().getText();
        assertThat(user).contains("[1] Help — Delete a task\nDeleting a task is permanent")
                .endsWith("Question: Can a deleted task be restored?");
        assertThat(model.prompts.getFirst().getSystemMessage().getText()).isEqualTo(SupportPrompt.SYSTEM);
    }

    @Test
    void passesHistoryAsMessagesBeforeTheQuestion() {
        model.reply = "Seven days [1].";

        service.answer("and how long are backups kept?",
                List.of(new Turn(Role.USER, "hi"), new Turn(Role.ASSISTANT, "Hello! Ask me about the board.")));

        List<Message> messages = model.prompts.getFirst().getInstructions();
        assertThat(messages).extracting(Message::getMessageType)
                .containsExactly(MessageType.SYSTEM, MessageType.USER, MessageType.ASSISTANT, MessageType.USER);
    }

    @Test
    void doesNotCallTheModelWhenNothingIsRetrieved() {
        Answer answer = service.answer("weather in Paris", List.of());

        assertThat(answer).isEqualTo(new Answer(SupportService.NOTHING_FOUND, false, List.of(), List.of()));
        assertThat(model.prompts).isEmpty();
    }

    @Test
    void aReplyWithoutCitationsIsNotGrounded() {
        model.reply = "I couldn't find that in the help articles.";

        Answer answer = service.answer("Can a deleted task be restored?", List.of());

        assertThat(answer.grounded()).isFalse();
        assertThat(answer.citations()).isEmpty();
        assertThat(answer.retrieved()).isNotEmpty();
    }

    @Test
    void retrieveRanksBestFirst() {
        List<Citation> results = service.retrieve("how long are backups kept");

        assertThat(results.getFirst().section()).isEqualTo("Backups");
        assertThat(results.getFirst().number()).isEqualTo(1);
    }

    private static Citation citation(int n) {
        return new Citation(n, "s.md", "S", "Section " + n, "section-" + n, 0.5);
    }

    @Test
    void unknownCitationsAreRemovedAndKnownOnesKeptInOrderOfFirstUse() {
        Answer answer = SupportService.withCitations("B [2]. Made up [7]. A [1]. B again [2]. Zero [0].",
                List.of(citation(1), citation(2)));

        assertThat(answer.answer()).isEqualTo("B [2]. Made up. A [1]. B again [2]. Zero.");
        assertThat(answer.citations()).extracting(Citation::number).containsExactly(2, 1);
        assertThat(answer.grounded()).isTrue();
    }

    @Test
    void anEmptyReplyBecomesNothingFound() {
        Answer answer = SupportService.withCitations(" [9] ", List.of(citation(1)));

        assertThat(answer.answer()).isEqualTo(SupportService.NOTHING_FOUND);
        assertThat(answer.grounded()).isFalse();
    }

    @Test
    void followUpsAreSearchedWithThePreviousQuestion() {
        List<Turn> history = List.of(new Turn(Role.USER, "How do I delete a task?"), new Turn(Role.ASSISTANT, "Choose Delete [1]."));

        assertThat(SupportService.searchQuery("Can I undo it?", history)).isEqualTo("How do I delete a task? Can I undo it?");
        assertThat(SupportService.searchQuery("what about backups?", history)).isEqualTo("How do I delete a task? what about backups?");
        assertThat(SupportService.searchQuery("How long are database backups kept?", history))
                .isEqualTo("How long are database backups kept?");
        assertThat(SupportService.searchQuery("Can I undo it?", List.of())).isEqualTo("Can I undo it?");
    }
}
