package com.agentfoundry.playground;

import com.agentfoundry.admin.dto.ChatMessageView;
import com.agentfoundry.common.api.ApiResponse;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

import java.util.List;

@RestController
@RequestMapping("/api/playground")
public class PlaygroundController {

    private final PlaygroundService playgroundService;

    public PlaygroundController(PlaygroundService playgroundService) {
        this.playgroundService = playgroundService;
    }

    @GetMapping("/sessions")
    public ApiResponse<List<PlaygroundSessionView>> listSessions(
            @RequestParam(required = false) Long agentId,
            @RequestParam(defaultValue = "20") int limit
    ) {
        return ApiResponse.ok(playgroundService.listSessions(agentId, limit));
    }

    @PostMapping("/sessions")
    public ApiResponse<PlaygroundSessionView> createSession(
            @Valid @RequestBody CreatePlaygroundSessionRequest request
    ) {
        return ApiResponse.ok(playgroundService.createSession(request));
    }

    @GetMapping("/sessions/{sessionKey}/messages")
    public ApiResponse<List<ChatMessageView>> listMessages(@PathVariable String sessionKey) {
        return ApiResponse.ok(playgroundService.listMessages(sessionKey));
    }

    @DeleteMapping("/sessions/{sessionKey}/messages")
    public ApiResponse<Void> clearMessages(@PathVariable String sessionKey) {
        playgroundService.clearMessages(sessionKey);
        return ApiResponse.ok();
    }

    @DeleteMapping("/sessions/{sessionKey}")
    public ApiResponse<Void> deleteSession(@PathVariable String sessionKey) {
        playgroundService.deleteSession(sessionKey);
        return ApiResponse.ok();
    }

    @PostMapping("/chat/stream")
    public SseEmitter streamChat(@Valid @RequestBody PlaygroundChatRequest request) {
        return playgroundService.streamChat(request);
    }

    @PostMapping("/runs/{runId}/cancel")
    public ApiResponse<PlaygroundCancelResponse> cancelRun(@PathVariable Long runId) {
        return ApiResponse.ok(playgroundService.cancelRun(runId));
    }
}
