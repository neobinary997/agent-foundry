package com.agentfoundry.skill;

import com.agentfoundry.common.api.ApiResponse;
import com.agentfoundry.skill.SkillAdminService.Detail;
import com.agentfoundry.skill.SkillAdminService.Save;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotNull;
import org.springframework.http.ContentDisposition;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;

import java.nio.charset.StandardCharsets;
import java.util.List;

@RestController
@RequestMapping("/api/admin/skills")
public class SkillAdminController {
    private final SkillAdminService skills;

    public SkillAdminController(SkillAdminService skills) {
        this.skills = skills;
    }

    @GetMapping
    public ApiResponse<List<SkillDirectory.Summary>> list(@RequestParam(required = false) String keyword,
                                                           @RequestParam(required = false) Boolean enabled) {
        return ApiResponse.ok(skills.list(keyword, enabled));
    }

    @GetMapping("/{id}")
    public ApiResponse<Detail> detail(@PathVariable long id) {
        return ApiResponse.ok(skills.detail(id));
    }

    @PostMapping
    public ApiResponse<Detail> create(@Valid @RequestBody Save request) {
        return ApiResponse.ok(skills.save(null, request));
    }

    @PutMapping("/{id}")
    public ApiResponse<Detail> update(@PathVariable long id, @Valid @RequestBody Save request) {
        return ApiResponse.ok(skills.save(id, request));
    }

    @PostMapping("/import")
    public ApiResponse<Detail> upload(@RequestParam(value = "file", required = false) MultipartFile file) {
        return ApiResponse.ok(skills.importPackage(SkillArchive.read(file)));
    }

    @GetMapping("/{id}/export")
    public ResponseEntity<byte[]> download(@PathVariable long id) {
        var file = skills.export(id);
        var disposition = ContentDisposition.attachment().filename(file.name() + ".zip", StandardCharsets.UTF_8).build();
        return ResponseEntity.ok().contentType(MediaType.parseMediaType("application/zip"))
                .header(HttpHeaders.CONTENT_DISPOSITION, disposition.toString()).body(file.bytes());
    }

    public record Toggle(@NotNull Boolean enabled, @NotNull Integer version) {}

    @PatchMapping("/{id}/enabled")
    public ApiResponse<Void> toggle(@PathVariable long id, @Valid @RequestBody Toggle request) {
        skills.toggle(id, request.enabled(), request.version());
        return ApiResponse.ok();
    }

    @GetMapping("/{id}/binding-count")
    public ApiResponse<Long> count(@PathVariable long id) {
        return ApiResponse.ok(skills.bindingCount(id));
    }

    @DeleteMapping("/{id}")
    public ApiResponse<Void> delete(@PathVariable long id) {
        skills.delete(id);
        return ApiResponse.ok();
    }
}
