package com.kotesh.supportbot.config;

import com.kotesh.supportbot.ai.BoardCommandModel;
import com.kotesh.supportbot.ai.BoardCommandParser;
import com.kotesh.supportbot.board.BoardAgent;
import com.kotesh.supportbot.board.BoardTools;
import com.kotesh.supportbot.board.PendingActions;
import com.kotesh.supportbot.board.TaskBoard;
import java.time.Clock;
import java.time.LocalDate;
import org.springframework.ai.chat.client.ChatClient;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.model.tool.ToolCallingManager;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.boot.autoconfigure.condition.ConditionalOnExpression;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * The board tools and agent, when there is a board. The agent's model is the offline
 * {@link BoardCommandModel} with {@code support-bot.llm=offline}, and otherwise the app's
 * {@link ChatModel} (OpenAI), which runs the tools itself.
 */
@Configuration(proxyBeanMethods = false)
@ConditionalOnExpression("!'${support-bot.board.mode:none}'.equalsIgnoreCase('none')")
class BoardAgentConfig {

    @Bean
    PendingActions pendingActions(Clock clock, BoardProperties properties) {
        return new PendingActions(clock, properties.confirmTtl());
    }

    @Bean
    BoardTools boardTools(TaskBoard board, PendingActions pending) {
        return new BoardTools(board, pending);
    }

    @Bean
    BoardAgent boardAgent(TaskBoard board, BoardTools tools, PendingActions pending, Clock clock,
                          SupportBotProperties properties, ObjectProvider<ChatModel> chatModel,
                          ObjectProvider<ToolCallingManager> toolCallingManager) {
        ChatModel model = boardModel(properties, chatModel, toolCallingManager, clock);
        return new BoardAgent(ChatClient.builder(model).build(), tools, pending, board, clock);
    }

    static ChatModel boardModel(SupportBotProperties properties, ObjectProvider<ChatModel> chatModel,
                                ObjectProvider<ToolCallingManager> toolCallingManager, Clock clock) {
        if ("offline".equalsIgnoreCase(properties.llm())) {
            return new BoardCommandModel(new BoardCommandParser(() -> LocalDate.now(clock)),
                    toolCallingManager.getIfAvailable(() -> ToolCallingManager.builder().build()));
        }
        return chatModel.getObject();
    }
}
