package com.agentfoundry.knowledge.indexing;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.gateway.CancellationToken;
import com.agentfoundry.knowledge.EmbeddingService;
import com.agentfoundry.knowledge.document.DocumentChunk;
import com.agentfoundry.knowledge.document.DocumentChunker;
import com.agentfoundry.knowledge.document.DocumentSource;
import com.agentfoundry.knowledge.storage.FileStorage;
import com.agentfoundry.knowledge.store.VectorStore;
import com.agentfoundry.persistence.entity.KnowledgeIndexJob;
import com.agentfoundry.persistence.mapper.KnowledgeIndexMapper;
import com.agentfoundry.persistence.mapper.KnowledgeMapper;
import com.agentfoundry.persistence.mapper.LlmModelMapper;
import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionTemplate;

import java.util.List;

@Component
public class KnowledgeIndexWorker {
    private static final Logger log = LoggerFactory.getLogger(KnowledgeIndexWorker.class);
    private static final int BATCH_SIZE = 16;
    private final KnowledgeMapper bases;
    private final KnowledgeIndexMapper jobs;
    private final LlmModelMapper models;
    private final DocumentSource source;
    private final DocumentChunker chunker;
    private final EmbeddingService embeddings;
    private final VectorStore vectors;
    private final FileStorage storage;
    private final TransactionTemplate transactions;
    private volatile Thread worker;
    private volatile CancellationToken current;

    public KnowledgeIndexWorker(KnowledgeMapper bases, KnowledgeIndexMapper jobs, LlmModelMapper models,
                                DocumentSource source, DocumentChunker chunker, EmbeddingService embeddings,
                                VectorStore vectors, FileStorage storage, TransactionTemplate transactions) {
        this.bases = bases;
        this.jobs = jobs;
        this.models = models;
        this.source = source;
        this.chunker = chunker;
        this.embeddings = embeddings;
        this.vectors = vectors;
        this.storage = storage;
        this.transactions = transactions;
    }

    @EventListener(ApplicationReadyEvent.class)
    public void start() {
        // 单实例、单消费者。中断的任务复用原版本号重建，数据库中间结果在发布前始终不可见。
        worker = Thread.ofVirtual().name("knowledge-index").start(this::run);
    }

    @PreDestroy
    public void stop() {
        Thread thread = worker;
        if (thread != null) thread.interrupt();
        CancellationToken token = current;
        if (token != null) token.cancel();
    }

    private void run() {
        boolean recovering = true;
        while (!Thread.currentThread().isInterrupted()) {
            try {
                if (recovering) {
                    jobs.recover();
                    recovering = false;
                }
                KnowledgeIndexJob job = jobs.claim();
                if (job != null) {
                    if (job.storageKey() != null) deleteFile(job);
                    else process(job);
                    continue;
                }
            } catch (RuntimeException e) {
                recovering = true;
                log.warn("知识库任务调度失败，将重试：{}", e.getClass().getSimpleName());
            }
            try {
                Thread.sleep(recovering ? 5000 : 1000);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        }
    }

    private void deleteFile(KnowledgeIndexJob job) {
        try {
            storage.delete(job.storageKey());
            jobs.finishCleanup(job.id());
        } catch (RuntimeException e) {
            log.warn("原件清理任务 {} 失败，将重试：{}", job.id(), e.getClass().getSimpleName());
            jobs.retryCleanup(job.id());
        }
    }

    void process(KnowledgeIndexJob job) {
        try {
            if (!updateCurrent(job, () -> clearVersion(job, false))) return;
            var sources = jobs.sources(job);
            var model = models.findById(job.modelId());
            if (model == null || !Boolean.TRUE.equals(model.getEnabled()) || !Boolean.TRUE.equals(model.getProviderEnabled())
                    || model.getMaxInputTokens() == null) {
                throw new BizException(ErrorCode.CONFIGURATION_ERROR, "向量模型不可用");
            }
            // 不同厂商的 tokenizer 不同，先以码点限制分片，超出实际模型限制时整批失败，绝不静默截断。
            int size = Math.min(job.chunkSize(), model.getMaxInputTokens());
            for (int i = 0; i < sources.size(); i++) {
                var item = sources.get(i);
                var document = source.load(new DocumentSource.Input(item.sourceId(), item.sourceVersion(),
                        item.sourceUpdatedAt(), item.storageKey(), item.fileName()));
                var chunks = chunker.split(document, size, job.chunkOverlap());
                for (int start = 0; start < chunks.size(); start += BATCH_SIZE) {
                    if (Thread.currentThread().isInterrupted() || !jobs.running(job.id())) return;
                    int end = Math.min(start + BATCH_SIZE, chunks.size());
                    int progress = (int) (99.0 * (i + (double) end / chunks.size()) / sources.size());
                    if (!indexBatch(job, item.documentId(), start, chunks.subList(start, end), progress)) return;
                }
            }
            updateCurrent(job, () -> {
                jobs.publishDocuments(job);
                if (job.wholeBase()) jobs.finishRebuild(job, null);
                jobs.finish(job.id(), null);
                clearVersion(job, true);
            });
        } catch (RuntimeException e) {
            if (Thread.currentThread().isInterrupted()) return;
            log.warn("索引任务 {} 失败：{}", job.id(), e.getClass().getSimpleName());
            String message = e instanceof BizException b ? b.getMessage() : "索引构建失败，请检查模型配置与文档后重试";
            updateCurrent(job, () -> {
                clearVersion(job, false);
                jobs.finish(job.id(), message);
                if (job.wholeBase()) jobs.finishRebuild(job, message);
            });
        }
    }

    private boolean indexBatch(KnowledgeIndexJob job, long docId, int start, List<DocumentChunk> chunks, int progress) {
        List<float[]> results;
        var token = new CancellationToken();
        current = token;
        try {
            if (Thread.currentThread().isInterrupted()) return false;
            results = embeddings.embed(job.modelId(), chunks.stream().map(DocumentChunk::content).toList(), token, 60);
        } finally {
            current = null;
        }
        return updateCurrent(job, () -> {
            var inserted = jobs.insertChunks(job, docId, start, chunks);
            List<VectorStore.Point> points = inserted.stream()
                    .map(c -> new VectorStore.Point(c.id(), results.get(c.chunkIndex() - start))).toList();
            vectors.upsert(job.knowledgeBaseId(), docId, job.id(), job.modelId(), points);
            jobs.progress(job.id(), progress);
        });
    }

    // 发布、分批写入和删除使用相同的知识库行锁。外部文件和模型请求在事务外完成。
    private boolean updateCurrent(KnowledgeIndexJob job, Runnable action) {
        return Boolean.TRUE.equals(transactions.execute(tx -> {
            if (bases.base(job.knowledgeBaseId(), true) == null || !jobs.running(job.id())) return false;
            action.run();
            return true;
        }));
    }

    private void clearVersion(KnowledgeIndexJob job, boolean keepCurrent) {
        vectors.delete(job.knowledgeBaseId(), job.documentId(), job.id(), keepCurrent);
        jobs.deleteChunks(job.knowledgeBaseId(), job.documentId(), job.id(), keepCurrent);
    }
}
