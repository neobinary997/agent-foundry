package com.agentfoundry.knowledge.storage;

import org.springframework.web.multipart.MultipartFile;

public interface FileStorage {
    String save(MultipartFile file);
    byte[] read(String key);
    void delete(String key);
}
