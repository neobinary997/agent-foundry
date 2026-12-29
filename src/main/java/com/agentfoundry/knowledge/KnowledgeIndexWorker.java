package com.agentfoundry.knowledge;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.knowledge.document.DocumentChunk;
import com.agentfoundry.knowledge.document.DocumentChunker;
import com.agentfoundry.knowledge.document.DocumentSource;
import com.agentfoundry.knowledge.storage.FileStorage;
import com.agentfoundry.llm.EmbeddingService;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.runtime.api.CancellationToken;
import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionTemplate;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ConcurrentHashMap;

@Component
public class KnowledgeIndexWorker {
    private static final Logger log = LoggerFactory.getLogger(KnowledgeIndexWorker.class);
    private static final int BATCH_SIZE = 16;
    private final KnowledgeMapper bases;
    private final KnowledgeIndexMapper jobs;
    private final LlmModelDirectory models;
    private final DocumentSource source;
    private final DocumentChunker chunker;
    private final EmbeddingService embeddings;
    private final VectorStore vectors;
    private final FileStorage storage;
    private final TransactionTemplate transactions;
    private final List<Thread> workers = new ArrayList<>();
    private final List<Long> busyBases = new ArrayList<>();
    private final ConcurrentHashMap<Thread, CancellationToken> current = new ConcurrentHashMap<>();
    private volatile boolean stopping;

    public KnowledgeIndexWorker(KnowledgeMapper bases, KnowledgeIndexMapper jobs, LlmModelDirectory models,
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
    public synchronized void start() {
        if (stopping || !workers.isEmpty()) return;
        workers.add(Thread.ofVirtual().name("knowledge-index-1").start(this::recoverAndStart));
    }

    @PreDestroy
    public synchronized void stop() {
        stopping = true;
        workers.forEach(Thread::interrupt);
        current.values().forEach(CancellationToken::cancel);
    }

    private void recoverAndStart() {
        while (!stopping && !Thread.currentThread().isInterrupted()) {
            try {
                jobs.recover();
                synchronized (this) {
                    if (stopping) return;
                    workers.add(Thread.ofVirtual().name("knowledge-index-2").start(this::run));
                }
                break;
            } catch (RuntimeException e) {
                log.warn("知识库任务恢复失败，将重试：{}", e.getClass().getSimpleName());
                pause(5000);
            }
        }
        run();
    }

    private void run() {
        while (!stopping && !Thread.currentThread().isInterrupted()) {
            KnowledgeIndexJob job = null;
            try {
                job = claim();
                if (job == null) {
                    pause(1000);
                } else if (job.storageKey() != null) {
                    deleteFile(job);
                } else {
                    process(job);
                }
            } catch (RuntimeException e) {
                log.warn("知识库任务调度失败，将重试：{}", e.getClass().getSimpleName());
                if (job != null) requeue(job.id());
                pause(5000);
            } finally {
                if (job != null) {
                    synchronized (busyBases) {
                        busyBases.remove(Long.valueOf(job.knowledgeBaseId()));
                    }
                }
            }
        }
    }

    // 同一实例内串行领取。即使任务被删除，也要等旧消费者退出后才领取同库的后续任务。
    private KnowledgeIndexJob claim() {
        synchronized (busyBases) {
            var job = jobs.claimAvailable(busyBases);
            if (job != null) busyBases.add(job.knowledgeBaseId());
            return job;
        }
    }

    private void requeue(long id) {
        while (!stopping && !Thread.currentThread().isInterrupted()) {
            try {
                jobs.requeue(id);
                return;
            } catch (RuntimeException e) {
                log.warn("知识库任务 {} 重新入队失败，将重试：{}", id, e.getClass().getSimpleName());
                pause(5000);
            }
        }
    }

    private static void pause(long millis) {
        try {
            Thread.sleep(millis);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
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
            var model = models.findModel(job.modelId()).orElse(null);
            if (model == null || !model.enabled() || !model.providerEnabled()
                    || model.maxInputTokens() == null) {
                throw new BizException(ErrorCode.CONFIGURATION_ERROR, "向量模型不可用");
            }
            // 任务排队后模型的输入限制可能变更，切分边界以提交时的快照为准。
            var config = job.chunkingConfig();
            for (int i = 0; i < sources.size(); i++) {
                var item = sources.get(i);
                var document = source.load(new DocumentSource.Input(item.sourceId(), item.sourceVersion(),
                        item.sourceUpdatedAt(), item.storageKey(), item.fileName()));
                var chunks = chunker.split(document, config, job.maxInputTokens());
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
        current.put(Thread.currentThread(), token);
        try {
            if (stopping || Thread.currentThread().isInterrupted()) return false;
            results = embeddings.embed(job.modelId(), chunks.stream().map(DocumentChunk::content).toList(), token, 60);
        } finally {
            current.remove(Thread.currentThread());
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
            if (bases.lockBase(job.knowledgeBaseId()) == null || !jobs.running(job.id())) return false;
            action.run();
            return true;
        }));
    }

    private void clearVersion(KnowledgeIndexJob job, boolean keepCurrent) {
        vectors.delete(job.knowledgeBaseId(), job.documentId(), job.id(), keepCurrent);
        jobs.deleteChunks(job.knowledgeBaseId(), job.documentId(), job.id(), keepCurrent);
    }
}
