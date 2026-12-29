package com.agentfoundry.knowledge;

import com.agentfoundry.common.api.PageResult;
import com.agentfoundry.common.api.ToggleEnabledRequest;
import com.agentfoundry.common.api.ApiResponse;
import jakarta.validation.Valid;
import jakarta.validation.constraints.DecimalMax;
import jakarta.validation.constraints.DecimalMin;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;

import java.util.List;
import java.util.concurrent.TimeUnit;

@RestController
@RequestMapping("/api/admin/knowledge-bases")
public class KnowledgeAdminController {
    public record SearchRequest(@NotBlank @Size(max = 4000) String query,
                                @Min(1) @Max(20) int topK, @DecimalMin("-1") @DecimalMax("1") double minScore) {}
    public record SearchResult(List<KnowledgeHit> hits, long durationMs) {}

    private final KnowledgeAdminService service;
    private final ChunkPreviewService previews;

    public KnowledgeAdminController(KnowledgeAdminService service, ChunkPreviewService previews) {
        this.previews = previews;
        this.service = service;
    }

    @GetMapping
    public ApiResponse<List<KnowledgeBaseView>> list(@RequestParam(required = false) String keyword,
                                                      @RequestParam(required = false) Boolean enabled) {
        return ApiResponse.ok(service.list(keyword, enabled));
    }

    @GetMapping("/{id}")
    public ApiResponse<KnowledgeBaseView> get(@PathVariable long id) {
        return ApiResponse.ok(service.get(id));
    }

    @PostMapping
    public ApiResponse<KnowledgeBaseView> create(@Valid @RequestBody SaveKnowledgeBaseRequest data) {
        return ApiResponse.ok(service.save(null, data));
    }

    @PutMapping("/{id}")
    public ApiResponse<KnowledgeBaseView> update(@PathVariable long id, @Valid @RequestBody SaveKnowledgeBaseRequest data) {
        return ApiResponse.ok(service.save(id, data));
    }

    @PatchMapping("/{id}/enabled")
    public ApiResponse<KnowledgeBaseView> toggle(@PathVariable long id, @Valid @RequestBody ToggleEnabledRequest data) {
        return ApiResponse.ok(service.toggle(id, data.enabled()));
    }

    @DeleteMapping("/{id}")
    public ApiResponse<Void> delete(@PathVariable long id) {
        service.delete(id);
        return ApiResponse.ok();
    }

    @PostMapping("/{id}/rebuild")
    public ApiResponse<KnowledgeBaseView> rebuild(@PathVariable long id) {
        return ApiResponse.ok(service.rebuild(id));
    }

    @GetMapping(value = "/{id}/documents", params = "!watch")
    public ApiResponse<PageResult<KnowledgeDocument>> documents(@PathVariable long id,
            @RequestParam(defaultValue = "1") int page, @RequestParam(defaultValue = "20") int pageSize) {
        return ApiResponse.ok(service.documents(id, page, pageSize));
    }

    @GetMapping(value = "/{id}/documents", params = "watch=true")
    public ApiResponse<KnowledgeProgress> progress(@PathVariable long id,
            @RequestParam(required = false) List<Long> jobIds) {
        return ApiResponse.ok(service.progress(id, jobIds == null ? List.of() : jobIds));
    }

    @PostMapping("/{id}/preview")
    public ApiResponse<ChunkPreview> preview(@PathVariable long id,
                                            @AuthenticationPrincipal(expression = "id") Long userId,
                                            @RequestParam(required = false) String previewId,
                                            @RequestParam(required = false) MultipartFile file,
                                            @RequestParam(required = false) Long documentId,
                                            @RequestParam String config,
                                            @RequestParam(defaultValue = "1") int page,
                                            @RequestParam(defaultValue = "10") int pageSize) {
        return ApiResponse.ok(previews.preview(userId, id, documentId, file, previewId, config, page, pageSize));
    }

    @PostMapping("/{id}/documents")
    public ApiResponse<KnowledgeDocument> upload(@PathVariable long id, @RequestParam("file") MultipartFile file,
                                                @RequestParam(required = false) String previewToken) {
        return ApiResponse.ok(previewToken == null ? service.upload(id, file)
                : service.upload(id, file, previews.verifyUpload(file, previewToken)));
    }

    @PostMapping("/{id}/documents/{docId}/retry")
    public ApiResponse<KnowledgeDocument> retry(@PathVariable long id, @PathVariable long docId) {
        return ApiResponse.ok(service.retry(id, docId));
    }

    @DeleteMapping("/{id}/documents/{docId}")
    public ApiResponse<Void> deleteDocument(@PathVariable long id, @PathVariable long docId) {
        service.deleteDocument(id, docId);
        return ApiResponse.ok();
    }

    @GetMapping("/{id}/documents/{docId}/chunks")
    public ApiResponse<PageResult<KnowledgeChunk>> chunks(
            @PathVariable long id, @PathVariable long docId, @RequestParam(defaultValue = "1") int page,
            @RequestParam(defaultValue = "20") int pageSize) {
        return ApiResponse.ok(service.chunks(id, docId, page, pageSize));
    }

    @PostMapping("/{id}/search")
    public ApiResponse<SearchResult> search(@PathVariable long id, @Valid @RequestBody SearchRequest data) {
        long start = System.nanoTime();
        var hits = service.search(id, data.query(), data.topK(), data.minScore());
        return ApiResponse.ok(new SearchResult(hits, TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start)));
    }
}
