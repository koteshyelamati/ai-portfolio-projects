package com.kotesh.supportbot.chat;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.kotesh.supportbot.board.BoardAgent;
import com.kotesh.supportbot.board.PendingActions.PendingAction;
import com.kotesh.supportbot.chat.ChatService.Mode;
import java.time.Instant;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.support.StaticListableBeanFactory;

class ChatServiceTest {

    final SupportService support = mock(SupportService.class);
    final BoardAgent agent = mock(BoardAgent.class);

    private static ObjectProvider<BoardAgent> provider(BoardAgent agent) {
        var factory = new StaticListableBeanFactory();
        if (agent != null) {
            factory.addBean("boardAgent", agent);
        }
        return factory.getBeanProvider(BoardAgent.class);
    }

    @Test
    void questionsGoToTheArticles() {
        when(support.answer(anyString(), anyList())).thenReturn(new SupportService.Answer("Use New task [1].", true, List.of(), List.of()));
        var reply = new ChatService(support, provider(agent)).reply("How do I create a task?", List.of());
        assertThat(reply.mode()).isEqualTo(Mode.ANSWER);
        assertThat(reply.grounded()).isTrue();
        assertThat(reply.actions()).isEmpty();
        verify(agent, never()).act(anyString(), anyList());
    }

    @Test
    void commandsGoToTheBoard() {
        var pending = new PendingAction("a1", "delete_task", 4, "Old", Instant.parse("2027-01-02T10:15:00Z"));
        when(agent.act(anyString(), anyList())).thenReturn(new BoardAgent.Result("Task 4 will be deleted once you confirm.", List.of(), pending));
        var reply = new ChatService(support, provider(agent)).reply("delete task 4", List.of());
        assertThat(reply.mode()).isEqualTo(Mode.ACTION);
        assertThat(reply.grounded()).isFalse();
        assertThat(reply.pending().id()).isEqualTo("a1");
        assertThat(reply.pending().taskId()).isEqualTo(4);
        verify(support, never()).answer(anyString(), any());
    }

    @Test
    void withoutABoardCommandsAreExplained() {
        var service = new ChatService(support, provider(null));
        var reply = service.reply("delete task 4", List.of());
        assertThat(reply.mode()).isEqualTo(Mode.ACTION);
        assertThat(reply.answer()).isEqualTo(ChatService.NO_BOARD);
        assertThat(service.boardConnected()).isFalse();
    }
}
