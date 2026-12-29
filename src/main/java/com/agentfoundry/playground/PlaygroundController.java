package com.agentfoundry.playground;

import com.agentfoundry.session.PlaygroundHistory;
import com.agentfoundry.auth.CurrentUser;
import com.agentfoundry.common.api.ApiResponse;
import jakarta.validation.Valid;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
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
            @AuthenticationPrincipal CurrentUser user,
            @RequestParam(name = "agentId", required = false) Long agentId,
            @RequestParam(name = "limit", defaultValue = "20") int limit
    ) {
        return ApiResponse.ok(playgroundService.listSessions(user, agentId, limit));
    }

    @PostMapping("/sessions")
    public ApiResponse<PlaygroundSessionView> createSession(
            @AuthenticationPrincipal CurrentUser user,
            @Valid @RequestBody CreatePlaygroundSessionRequest request
    ) {
        return ApiResponse.ok(playgroundService.createSession(user, request));
    }

    @GetMapping("/sessions/{sessionKey}/messages")
    public ApiResponse<PlaygroundHistory> listMessages(
            @AuthenticationPrincipal CurrentUser user,
            @PathVariable("sessionKey") String sessionKey,
            @RequestParam(defaultValue = "20") int limit,
            @RequestParam(required = false) Long beforeId,
            @RequestParam(required = false) Long afterId) {
        return ApiResponse.ok(playgroundService.history(user, sessionKey, limit, beforeId, afterId));
    }

    @DeleteMapping("/sessions/{sessionKey}/messages")
    public ApiResponse<Void> clearMessages(
            @AuthenticationPrincipal CurrentUser user,
            @PathVariable("sessionKey") String sessionKey) {
        playgroundService.clearMessages(user, sessionKey);
        return ApiResponse.ok();
    }

    @DeleteMapping("/sessions/{sessionKey}")
    public ApiResponse<Void> deleteSession(
            @AuthenticationPrincipal CurrentUser user,
            @PathVariable("sessionKey") String sessionKey) {
        playgroundService.deleteSession(user, sessionKey);
        return ApiResponse.ok();
    }

    @PostMapping("/chat/stream")
    public SseEmitter streamChat(
            @AuthenticationPrincipal CurrentUser user,
            @Valid @RequestBody PlaygroundChatRequest request) {
        return playgroundService.streamChat(user, request);
    }

    @PostMapping("/runs/{runId}/cancel")
    public ApiResponse<PlaygroundCancelResponse> cancelRun(
            @AuthenticationPrincipal CurrentUser user,
            @PathVariable("runId") Long runId) {
        return ApiResponse.ok(playgroundService.cancelRun(user, runId));
    }
}
