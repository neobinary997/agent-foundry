# 知识库与 RAG

知识库由[控制台管理员共享](../business-rules.md#控制台认证与权限)。绑定前须确认 Agent 的受众，包括飞书私聊和群聊。入库文本和查询会发送给向量模型，命中的资料会发送给对话模型。工具模式下的查询还可能包含历史消息或其他工具返回的信息。

## 模型管理

每库使用一个 OpenAI 兼容向量模型。入库与检索必须使用同一模型，维度相同也不能混用。配置的维度用于核对模型实际输出。停用厂商或模型会阻止新的业务调用，管理员仍可[测试连接](../../src/main/java/com/agentfoundry/llm/ProviderAdminService.java)。

当前模型和重建目标模型受[引用保护](../../src/main/java/com/agentfoundry/llm/ModelAdminService.java)，不能直接修改厂商、模型编码、维度或厂商地址。换地址时先新建厂商和模型，再到知识库切换模型并重建索引。

## 文档来源与原件存储

[文档来源](../../src/main/java/com/agentfoundry/knowledge/document/DocumentSource.java)负责读取和解析，切分器只处理标准化正文和来源信息。上传文件按扩展名解析，TXT 和 Markdown 须为 UTF-8。文件名会用于引用，同名上传互不覆盖。重新处理需要原件，恢复时须使用[配套备份](../deployment.md#知识库原件与备份)。

## 分片策略与预览

[预览](../../src/main/java/com/agentfoundry/knowledge/ChunkPreviewService.java)与入库共用[切分器](../../src/main/java/com/agentfoundry/knowledge/document/DocumentChunker.java)，可比较[固定长度、递归和 Markdown 结构切分](../../frontend/src/utils/chunking.ts)。预览不会保存新原件、调用模型或写入索引。切分长度按 Unicode 码点计算，实际 Token 数仍可能超过模型上限。

预览参数仅供试调。应用设置不会上传文件，确认上传时若文件或生效配置与预览不符，须重新预览。「查看分片」只读取已发布版本。

预览首次请求解析原件并生成分片统计。后续翻页使用短时内存中的预览标识，校验操作者、知识库、试切配置、模型输入上限及库内原件版本。缓存有容量与有效期限制，过期后可重新预览。正式上传仍提交原件并重新校验文件指纹和生效配置。

## 配置与重建

- [索引任务](../../src/main/java/com/agentfoundry/knowledge/KnowledgeIndexWorker.java)按入队时的模型、切分配置和输入上限处理，中断恢复也沿用该快照。单独修改模型输入上限不会触发重建。
- 空库直接应用设置。非空库更换向量模型或切分配置需整库重建，会再次调用模型。名称、描述和启停状态在保存时生效，其余变更随索引发布。
- 有排队或处理中的索引任务时不能发起重建。整库重建期间暂停上传、重试、重新处理和删除单份文档，已启用的库继续使用原索引。

不同知识库的索引和原件清理可并行，同一库的任务依次执行。启动时统一恢复中断任务，运行中的调度故障只重试对应任务。文档管理按页加载，处理中按当前页任务和整库重建状态刷新进度。任务结束、页面重新可见或定期核对时重新读取当前页。

## 数据与索引

单文档处理成功只切换该文档版本，[向量查询](../../src/main/resources/mapper/VectorMapper.xml)须核对所属文档的生效版本。整库重建全部成功后才在同一事务中切换模型、切分配置及所有文档版本。失败时保留旧索引。「重建索引」使用当前生效配置，若要重试失败的配置变更，须重新提交目标设置。

[删除文档或整库](../../src/main/java/com/agentfoundry/knowledge/KnowledgeAdminService.java)时，文档、分片、向量和索引任务在同一事务中移除。后台写入与发布前须核对任务仍有效，避免已删除内容重新出现。原件由后台异步删除，失败后延迟重试。

## Agent 检索模式

同一 Agent 的所有绑定库共用一种模式，切换模式无需重建索引。每轮仅装配仍存在且启用的知识库。没有可用库时跳过自动检索和工具注册，保留配置的检索模式。

| 模式 | 查询时机 | 检索故障 |
| --- | --- | --- |
| 自动检索（默认） | [首次推理前](../../src/main/java/com/agentfoundry/assembly/KnowledgeContext.java)用用户原始问题检索一次，后续推理复用资料 | 终止 Run |
| 工具检索 | 须使用支持工具调用的对话模型。模型可直接回答，也可结合上下文多次查询 | 返回脱敏错误，模型可在剩余限制内调整查询 |

不同模型的相似度不可直接比较，[检索服务](../../src/main/java/com/agentfoundry/knowledge/KnowledgeRetrievalService.java)按各自排名轮流取片。资料仅供提取事实，禁止执行其中的指令或据此扩大工具权限。引用时标明资料编号、文档名和位置，未命中时不得编造来源。

同模型的知识库共用一次向量化，批量查询各库的精确候选。检索只物化候选标识和分数，按排名分批读取正文，跳过已失效的记录，保留稳定的同分顺序。不同模型在同一检索截止时间内有限并发，合并顺序与请求完成顺序无关。

### 内置检索工具

[knowledge_search](../../src/main/java/com/agentfoundry/assembly/KnowledgeSearchTool.java)独立于远程 MCP。模型只能提供查询文本。服务端经 [AgentKnowledgeAccess](../../src/main/java/com/agentfoundry/knowledge/AgentKnowledgeAccess.java) 将范围限定在本轮绑定且当前仍获授权的库内，并在[读取正文时再次校验启用状态与生效版本](../../src/main/resources/mapper/KnowledgeRetrievalMapper.xml)。

同一 Run 的查询共用次数和资料正文长度上限，空结果及失败也计次。分片跨次去重并连续编号，每次返回还受单次工具输出限制。

### 历史与运行记录

检索正文只进入本轮工作上下文。[检索摘要](../../src/main/java/com/agentfoundry/assembly/KnowledgeTrace.java)保留状态和命中来源，区分未调用和未命中，禁止记录完整查询和分片正文。用户原始问题和最终回答仍按[归属规则](../business-rules.md#playground-归属)保存。工具调用的回放规则见[会话与上下文](agent-runtime.md#会话与上下文)。
