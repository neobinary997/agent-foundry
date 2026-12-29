package com.agentfoundry.llm;

import com.agentfoundry.common.api.ToggleEnabledRequest;
import com.agentfoundry.common.api.ApiResponse;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

@RestController
@RequestMapping("/api/admin/models")
public class ModelAdminController {

    private final ModelAdminService modelAdminService;

    public ModelAdminController(ModelAdminService modelAdminService) {
        this.modelAdminService = modelAdminService;
    }

    @GetMapping(params = "summary=true")
    public ApiResponse<List<ModelAdminService.Summary>> summaries(
            @RequestParam(name = "providerId", required = false) Long providerId,
            @RequestParam(name = "keyword", required = false) String keyword,
            @RequestParam(name = "enabled", required = false) Boolean enabled,
            @RequestParam(name = "modelType", required = false) String modelType
    ) {
        return ApiResponse.ok(modelAdminService.summaries(providerId, keyword, enabled, modelType));
    }

    @GetMapping
    public ApiResponse<List<ModelView>> list(
            @RequestParam(name = "providerId", required = false) Long providerId,
            @RequestParam(name = "keyword", required = false) String keyword,
            @RequestParam(name = "enabled", required = false) Boolean enabled,
            @RequestParam(name = "modelType", required = false) String modelType
    ) {
        return ApiResponse.ok(modelAdminService.list(providerId, keyword, enabled, modelType));
    }

    @GetMapping("/{id}")
    public ApiResponse<ModelView> getById(@PathVariable("id") Long id) {
        return ApiResponse.ok(modelAdminService.getById(id));
    }

    @PostMapping
    public ApiResponse<ModelView> create(@Valid @RequestBody SaveModelRequest request) {
        return ApiResponse.ok(modelAdminService.create(request));
    }

    @PutMapping("/{id}")
    public ApiResponse<ModelView> update(
            @PathVariable("id") Long id,
            @Valid @RequestBody SaveModelRequest request
    ) {
        return ApiResponse.ok(modelAdminService.update(id, request));
    }

    @PatchMapping("/{id}/enabled")
    public ApiResponse<ModelView> toggleEnabled(
            @PathVariable("id") Long id,
            @Valid @RequestBody ToggleEnabledRequest request
    ) {
        return ApiResponse.ok(modelAdminService.toggleEnabled(id, request.enabled()));
    }

    @DeleteMapping("/{id}")
    public ApiResponse<Void> delete(@PathVariable("id") Long id) {
        modelAdminService.delete(id);
        return ApiResponse.ok();
    }
}
