package com.kotesh.supportbot.web;

import com.kotesh.supportbot.chat.ChatService;
import com.kotesh.supportbot.chat.SupportService;
import com.kotesh.supportbot.knowledge.KnowledgeBase;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import java.util.List;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api")
class ChatController {

    record TurnDto(@NotNull SupportService.Role role, @NotBlank @Size(max = 4000) String content) {
    }

    record ChatRequest(@NotBlank @Size(max = 500) String question, @Size(max = 10) List<@Valid @NotNull TurnDto> history) {
    }

    record KnowledgeBaseResponse(int sections, List<KnowledgeBase.Article> articles, boolean boardConnected) {
    }

    private final ChatService chatService;
    private final KnowledgeBase knowledgeBase;

    ChatController(ChatService chatService, KnowledgeBase knowledgeBase) {
        this.chatService = chatService;
        this.knowledgeBase = knowledgeBase;
    }

    /** A question (answered from the articles, with citations) or a command (run on the board). */
    @PostMapping("/chat")
    ChatService.Reply chat(@Valid @RequestBody ChatRequest request) {
        List<SupportService.Turn> history = request.history() == null ? List.of()
                : request.history().stream().map(t -> new SupportService.Turn(t.role(), t.content())).toList();
        return chatService.reply(request.question(), history);
    }

    @GetMapping("/articles")
    KnowledgeBaseResponse articles() {
        return new KnowledgeBaseResponse(knowledgeBase.sectionCount(), knowledgeBase.articles(), chatService.boardConnected());
    }
}
