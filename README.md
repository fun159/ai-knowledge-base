# 智答库 Pro

一个可评测的企业文档 RAG 平台。当前版本支持多知识库空间、API Key 认证、RBAC 权限隔离，以及 PDF、DOCX 和文本文档批量入库、文档版本管理、混合检索、CrossEncoder 重排序、可校验页码引用和离线评测。

## 当前架构

```text
PDF / DOCX / TXT / Markdown（可批量）
      |
      v
上传任务 -> 磁盘 Spool + MySQL 队列 -> 可恢复 Worker -> Docling/文本解析 -> 分块 -> MySQL 文档库 -> 关键词召回 ----+
                                              |                              |
                                              +-> Embedding -> Chroma 召回 --+-> RRF 融合
                                                                                   |
                                                                                   v
                                                                          CrossEncoder 重排序
                                                                                   |
                                                                                   v
                                                                    答案性阈值 / 证据不足拒答
                                                                                   |
                                                                                   v
                                                         引用编号校验 / 不合规重试 / 安全拒答
                                                                                    |
                                                                                    v
                                                               DeepSeek 受约束回答 + 页码证据卡
```

检索能力隐藏在 `KnowledgeBase` 模块后面。分块与重排序分别通过小型接口隔离，调用方不需要知道标题继承、关键词打分、向量数据库、融合算法或 CrossEncoder 的实现，因此后续可以替换 Embedding、Reranker 或向量数据库，而不改问答接口和评测代码。

## 已实现

- 多知识库空间；文档及版本、上传任务、问答历史、检索评测和回答评测均按知识库强制隔离
- API Key 身份认证，区分平台 `admin/member` 与知识库 `owner/editor/viewer` 两层角色
- `viewer` 可检索和问答，`editor` 可上传文档和维护评测，`owner` 可管理成员，平台管理员可管理全部知识库与用户
- 页面顶部可创建和切换知识库，并为全部请求自动携带当前知识库与 API Key
- PDF、DOCX、TXT、Markdown 多文件上传；结构化文档由 Docling 转换为 Markdown
- Markdown 标题层级与 Docling 页分隔符感知分块，每个分块保留页码和章节路径
- 上传接口立即返回任务编号，页面轮询排队、解析、入库、向量索引及完成状态
- 上传原文件先持久化到磁盘 Spool，再由数据库队列驱动后台 Worker；应用重启后自动恢复中断任务
- 临时故障按指数退避自动重试，默认最多 3 次；永久失败可在页面或接口中手动重新入队
- 文档入库与任务 `document_id` 在同一事务提交，重启恢复时不会重复创建已经落库的文档
- 文档版本链、版本说明、当前版切换与无损回滚；主问答只检索每组当前版本，历史版继续服务既有评测集
- 批次逐份处理并隔离单文件错误，一份解析失败不会中断其余文件
- 文件大小、页数、扩展名校验及安全文件名处理
- 文本文档支持 UTF-8/GB18030/GBK 解码
- 按段落和句子分块，并保留上下文重叠
- 中文关键词召回
- Sentence Transformers 本地 Embedding
- Chroma 持久化向量索引
- 关键词与向量结果的 Reciprocal Rank Fusion（RRF）
- 基于 IDF 的关键词降噪、可关闭的确定性同义词扩展和相邻文本块候选扩展
- 多语言 CrossEncoder 对 RRF 候选进行逐问题相关性重排序；失败时自动降级到 RRF
- 可配置答案性策略根据关键词、向量或 CrossEncoder 相关性分数拒绝弱证据，并跳过大模型调用
- 两层答案性判断区分“资料相关”与“资料包含具体答案”，可识别型号、品牌、温度、电压、电阻、网址等困难负例
- 线程安全的有界 LRU 分数缓存；重复问题复用相同“问题—候选块”得分，并返回缓存命中诊断
- 向量检索异常时自动降级到关键词检索，并返回明确警告
- 回答中的 `[资料 n]` 引用经过编号校验，可点击定位到文件、页码、章节和分块证据
- 模型漏引或引用越界时自动重试一次，仍不合规则安全拒答
- 问答历史保存引用快照、校验状态、拒答状态和检索模式
- 自动记录检索/生成/总耗时、Prompt/Completion Token、模型名称和引用重试次数
- 回答质量面板支持人工标注忠实度、完整性、引用正确性和幻觉，并聚合引用合规率、安全响应率、P95 延迟及 Token
- 版本化的 40 题真实文档评测集，覆盖事实、方法、多跳、总结与不可回答问题
- Hit Rate、Recall@K、MRR 与拒答准确率离线评测
- 网页端人工标注评测集，并对比关键词/RRF/Reranker 的质量、拒答能力、平均延迟与 P95 延迟
- Docker Compose 部署

## 本地启动

用于单机发布、监控验收和求职演示时，见[交付与演示指南](docs/release.md)。

### 1. 配置环境

```powershell
Copy-Item .env.example .env
```

编辑 `.env`，至少填写 `DEEPSEEK_API_KEY`，并确认 MySQL 连接信息正确。首次建立向量索引时，Sentence Transformers 需要下载默认模型。

本地开发默认 `AUTH_REQUIRED=false`，未提供密钥时使用初始化的 `local-admin`。部署到共享环境时必须改为 `AUTH_REQUIRED=true`，并设置高强度的 `BOOTSTRAP_ADMIN_API_KEY`；页面顶部可以保存该密钥到当前浏览器会话。

默认单文件最大 20 MB、每批最多 10 份、每批总计最大 100 MB、最大文档页数为 200。可通过 `MAX_UPLOAD_BYTES`、`MAX_BATCH_FILES`、`MAX_BATCH_BYTES` 与 `MAX_DOCUMENT_PAGES` 调整。Docling、Embedding 或 CrossEncoder 首次运行时可能需要加载模型，因此第一次上传或查询会明显慢于后续请求；页面会持续显示当前处理阶段。

持久化队列默认把待处理文件写入 `./data/ingestion-spool`。`INGESTION_MAX_ATTEMPTS` 控制自动尝试次数，`INGESTION_RETRY_DELAY_SECONDS` 控制第一次重试等待时间，后续失败按指数退避；Docker Compose 已为 Spool 配置独立持久卷。

`RERANKER_MODE=cross_encoder` 启用重排序，`RERANKER_MODE=off` 可关闭。默认模型为 `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`，默认使用 PyTorch、15 个候选和 2048 对内存 LRU 缓存，可通过 `RERANKER_BACKEND`、`RERANKER_MAX_CANDIDATES` 与 `RERANKER_CACHE_SIZE` 调整。`RAG_CANDIDATE_MULTIPLIER=4` 扩大廉价召回池，`KEYWORD_IDF_ENABLED`、`QUERY_EXPANSION_ENABLED` 和 `NEIGHBOR_EXPANSION_RADIUS` 控制本地查询与候选扩展。结构感知分块从本版本起用于新上传文件；已有文档不会被自动破坏性重建，需要重新上传或使用版本化重建工具后才会获得页码与章节路径。

`ANSWERABILITY_GUARD_ENABLED=true` 启用证据不足拒答。关键词、RRF 和重排序链路分别使用 `ANSWERABILITY_KEYWORD_THRESHOLD`、`ANSWERABILITY_VECTOR_THRESHOLD` 与 `ANSWERABILITY_RERANKER_THRESHOLD`；低于阈值时检索层直接返回空证据，不再调用回答模型。重排序链路默认使用 CrossEncoder 分数和开发集校准阈值 `-1.6499609351158142`。`EVIDENCE_SUFFICIENCY_ENABLED=true` 进一步检查相关证据是否包含所问的具体答案形态。默认阈值以保留 100% 开发集已命中答案为约束；换文档领域后应重新校准并扩充困难负例。

`DOCLING_FORMULA_ENRICHMENT=true` 为 PDF 启用 CodeFormulaV2 公式识别，模型可通过 `DOCLING_FORMULA_MODEL` 切换。上传响应和文档列表会返回 `unresolved_formula_count`；非零时任务仍会保存文档，但同时给出公式未完全解码的质量警告。公式模型首次下载和 CPU 推理可能较慢，生产环境应使用支持 CUDA 的 PyTorch。

### 2. 安装依赖

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
```

### 3. 启动 MySQL 与应用

```powershell
docker compose up -d db
uvicorn app.main:app --reload
```

访问：

- Web 页面：<http://localhost:8000/ui/>
- OpenAPI 文档：<http://localhost:8000/docs>
- 健康检查：<http://localhost:8000/health>

也可以使用 `docker compose up --build` 同时启动应用和数据库。

从旧版本数据库升级时，需按顺序执行 `migrations/` 中尚未应用的 SQL。当前迁移包括 `001_document_ingestion_metadata.sql` 至 `011_persistent_ingestion_queue.sql`；第 010 号迁移会把现有数据归入“默认知识库”，第 011 号迁移增加持久化载荷、尝试次数和重试时间元数据。

### 多知识库与权限接口

除创建知识库和用户外，业务接口通过 `X-Knowledge-Base-ID` 指定当前知识库；启用认证后还需发送 `X-API-Key`。

```text
GET  /auth/me
GET  /knowledge-bases
POST /knowledge-bases
POST /users
GET  /knowledge-bases/{knowledge_base_id}/members
PUT  /knowledge-bases/{knowledge_base_id}/members
```

`POST /users` 仅平台管理员可调用，返回的 API Key 只在创建时展示一次。成员管理仅限知识库 owner 或平台管理员。

批量上传使用以下接口：

```text
POST /documents/upload-batch
GET  /ingestion-jobs/{job_id}
POST /ingestion-jobs/{job_id}/retry
```

上传新版本和回滚当前检索版本使用：

```text
POST /documents/{document_id}/versions
PUT  /documents/{document_id}/current
GET  /documents
```

新版本与基础版本共享 `document_group_id`，版本号自动递增，并立即成为该组唯一的当前版本。切换当前版本不会删除历史文档、文本块或评测标注。

当前后台执行器运行在单个应用进程内，但任务状态、重试元数据和待处理文件均已持久化，进程重启后会自动恢复。单机及 Docker Compose 部署无需 Redis；若要横向扩展多个 Worker，下一步应把认领租约升级为 Redis/Celery，并把 Spool 换成 S3/MinIO 等共享对象存储。

## 检索模式

`.env` 中的 `RAG_RETRIEVAL_MODE` 控制检索方式：

- `hybrid`：关键词召回 + 向量召回 + RRF 融合，默认模式。
- `keyword`：仅关键词召回，用作基线和故障排查。

如果上传时模型或向量索引暂时不可用，文档仍会保存，响应中的 `index_status` 会是 `failed`。修复配置后调用：

```text
POST /documents/{document_id}/index
```

即可重建该文档的向量索引。

## PDF 公式保真与安全重建

已有 PDF 不会被原地覆盖。下面的命令会识别公式、把解析结果写入带源文件 SHA-256 校验的缓存，并以新文件名创建新版本；通过 `--supersedes-document-id` 将其接入已有版本链：

```powershell
python -m tools.rebuild_document_with_formulas `
  "D:\path\to\document.pdf" `
  --filename document-formula-v2.pdf `
  --supersedes-document-id 16 `
  --cache .formula-cache\document-formula-v2.json `
  --commit
```

如需基于同一份源 PDF 重新入库，可增加 `--reuse-cache` 跳过昂贵的公式推理；源文件内容发生变化时，SHA-256 校验会拒绝复用旧缓存。不加 `--commit` 时只做质量干跑，不写数据库。

在 `ACM2604396.pdf` 上的公式保真干跑识别出 77 个 LaTeX 公式，`formula-not-decoded` 剩余数为 0，生成 135 个结构化分块。当前本地环境为 CPU 版 PyTorch，整篇干跑约 49 分钟；这是后续 CUDA 推理优化的基准。

## 可追溯问答

问答链路只把最终展示的前三条证据发送给回答模型，并使用同一组 `[资料 1]` 至 `[资料 3]` 编号，避免提示词资料与页面证据错位。回答返回后会校验引用：引用缺失或越界时自动要求模型改写一次；第二次仍不合规时转为“资料中没有足够信息”，不会返回无法验证的答案。

页面中的引用可点击定位到证据卡，卡片展示文件名、PDF 页码、章节路径和分块编号。问答历史同时持久化引用快照、引用校验状态、拒答状态和检索模式，便于复盘回答依据。

基于公式解析缓存重建的 `ACM2604396-citation-v3.pdf` 生成 142 个分块，142 个分块全部带页码，覆盖原文第 1–35 页；向量索引状态为 `ready`。

## 回答质量评测

每次新问答都会持久化检索耗时、生成耗时、端到端耗时、Prompt/Completion Token、引用重试次数和模型名称。回答质量面板自动汇总：引用合规率、安全响应率、拒答率、平均/P95 总延迟、累计/平均 Token；迁移前的历史记录标记为 `legacy`，不会混入自动指标。

忠实度、完整性、引用正确性和幻觉需要结合原始证据判断，因此采用本地人工评分，而不是在未授权情况下把论文和回答再次发送给外部 Judge。评分支持覆盖更新，面板聚合平均忠实度、平均完整性、人工引用准确率和幻觉率。

自动指标与人工指标分开统计：没有人工评分时显示 `—`，不会把空样本伪装成 0 分或 100%。

## 离线评测

Web 页面底部的“RAG 检索评测”可以标注事实题、方法题、多跳题、总结题和不可回答题，并运行 Top-5 对比评测。可回答题使用 Hit Rate、Recall 和 MRR；不可回答题不混入这些指标，而是单独统计拒答准确率。

`evaluation/acm2604396_v1.json` 是基于真实上传论文构建的 v1 数据集，共 40 题，其中 35 道可回答题、5 道不可回答题。系统使用固定种子 `20261027` 按题型和可回答性分层切分为 25 题校准集和 15 题验证集。

2026-10-27 在验证集上的冷进程对照如下：

| 检索方式 | 答案性策略 | Hit@5 | Recall@5 | MRR | 拒答准确率 |
| --- | --- | ---: | ---: | ---: | ---: |
| 关键词 | 关闭 | 46.2% | 46.2% | 0.291 | 0% |
| RRF 混合检索 | 关闭 | 61.5% | 57.7% | 0.400 | 0% |
| RRF + CrossEncoder | 关闭 | 61.5% | 57.7% | 0.362 | 0% |
| RRF + CrossEncoder | 候选池向量阈值 | 61.5% | 57.7% | 0.362 | 50% |

第一版 CrossEncoder 分数阈值在校准集上保留了全部原始命中，但在首次验证时把 Reranker Hit@5 从 61.5% 降到 46.2%，因此被否决。候选池向量阈值保持 Hit@5、Recall 和 MRR 不变，并把拒答准确率从 0% 提升到 50%。关键词阈值同样因损伤验证集命中而默认关闭。

由于该验证集已经参与“CrossEncoder 信号还是向量信号”的模型选择，它不能继续作为最终独立测试集。完整规则、失败试验与结果边界见 `evaluation/PROTOCOL.md`。简历可以描述“建立确定性分层切分、阈值校准与安全回退流程”，但不应把 50% 写成最终泛化性能。

### 冻结测试集

2026-10-28 新增了与原 40 题零重复的冻结集：15 道可回答题和 5 道困难负例。数据集带有 `frozen: true` 标记，校准工具会直接拒绝读取；运行前仅检查结构和证据编号。第一次 Top-5 结果如下，观察后没有修改阈值、问题或标签：

| 检索方式 | Hit@5 | Recall@5 | MRR | 拒答准确率 |
| --- | ---: | ---: | ---: | ---: |
| 关键词 | 66.7% | 63.3% | 0.539 | 0% |
| RRF 混合检索 | 40.0% | 40.0% | 0.172 | 20% |
| RRF + CrossEncoder | 80.0% | 76.7% | 0.402 | 20% |

在这批真正未参与设计的问题上，CrossEncoder 将 Hit@5 相比 RRF 提升 40.0 个百分点，MRR 提高 0.230，证明重排序对候选顺序具有实际价值；但关键词基线 MRR 仍然更高，且拒答准确率仅 20%，不能声称系统已经解决无答案问题。冻结文件哈希和机器可读结果见 `evaluation/PROTOCOL.md` 与 `evaluation/results/`。

性能试验记录：将候选数从 15 裁到 8 或 12 时 MRR 降至 0.80；截断输入和本机 ONNX 试验也未通过质量/延迟门槛，因此默认配置保持完整候选与 PyTorch。失败试验没有被包装成优化收益。

命令行评测仍可用于版本化的数据集：

1. 上传并完成文档索引。
2. 复制 `evaluation/retrieval_cases.example.json`，或使用 `evaluation/acm2604396_v1.json` 的版本化格式编写问题和相关分块标签。
3. 可通过 `GET /documents/{document_id}/chunks` 查看稳定的分块编号。
4. 将数据集导入网页评测库（重复执行会跳过相同问题）：

```powershell
python -m tools.import_evaluation_dataset evaluation/acm2604396_v1.json
```

5. 运行：

```powershell
python -m tools.evaluate_retrieval evaluation/acm2604396_v1.json --k 5 --mode compare --skip-reindex --split test --split-seed 20261027 --summary-only
```

阈值校准命令会忽略原本未命中的可回答题，并以保留全部原始命中为约束寻找阈值：

```powershell
python -m tools.calibrate_answerability evaluation/acm2604396_v1.json --mode compare --k 5 --min-hit-preservation 1.0 --split calibration --split-seed 20261027 --summary-only
```

需要对照关闭拒答的原始指标时，在评测命令后增加 `--disable-answerability-guard`。

冻结测试集只能用于评测，不能传给校准工具：

```powershell
python -m tools.evaluate_retrieval evaluation/acm2604396_frozen_test_v1.json --k 5 --mode compare --skip-reindex --summary-only
```

使用 `--profile baseline|idf|expanded|optimized` 可以复现检索消融。2026-11-03 的完整实验协议与结果见 [`evaluation/results/retrieval_optimization_20261103.md`](evaluation/results/retrieval_optimization_20261103.md)。

困难负例与两层答案性判断的实验结果见 [`evaluation/results/answerability_optimization_20261104.md`](evaluation/results/answerability_optimization_20261104.md)。

输出示例：

```json
{
  "keyword": {
    "case_count": 40,
    "answerable_case_count": 35,
    "no_answer_case_count": 5,
    "hit_rate": 0.72,
    "recall": 0.65,
    "mean_reciprocal_rank": 0.58,
    "no_answer_accuracy": 0.4
  },
  "hybrid": {
    "case_count": 40,
    "answerable_case_count": 35,
    "no_answer_case_count": 5,
    "hit_rate": 0.82,
    "recall": 0.76,
    "mean_reciprocal_rank": 0.68,
    "no_answer_accuracy": 0.6
  }
}
```

示例数字仅说明输出格式，不能作为项目结果。简历中的所有指标必须使用自己的标注集实测。`--mode compare` 会用同一批问题分别运行关键词、RRF 和 RRF + CrossEncoder，便于形成可信的基线对比。

## 测试

```powershell
python -m pytest -q
```

核心测试不依赖 MySQL、Chroma 或模型下载，覆盖分块、关键词召回、混合排名、故障降级、索引生命周期、评测指标、跨知识库数据隔离和 RBAC 权限边界。

服务运行时可以额外执行一次真实 DOCX 上传验收；脚本会使用浏览器标准 MIME 类型上传、检查解析与索引状态，并自动删除测试数据：

```powershell
python -m tools.smoke_docx_upload
```

批量上传与后台进度验收：

```powershell
python -m tools.smoke_batch_upload
```

## 下一阶段

- 为公式模型启用 CUDA 推理，并补充页面端公式质量与处理耗时展示
- 新建从未查看结果的冻结 v2 评测集，验证检索优化的跨问题泛化能力
- 将证据充分性类型改为可配置行业模板，并增加管理页面
- 为“相关但未提供具体答案”的困难负例增加语义答案性判定
- 增加表格类型、图片说明和更细粒度的版面元数据
- 比较更小的多语言 Reranker，并探索持久化 Redis 分数缓存
- 引入 BGE 中文 Embedding，与当前多语言 MiniLM 建立可重复对比
- 增加文档级细粒度授权，并把单机持久队列扩展为 Redis/Celery + S3/MinIO 多 Worker 架构
- 将当前 40 题 v1 数据集扩展到 100 条以上，对比关键词、向量和混合检索
- 记录检索延迟、模型耗时、Token 消耗与失败率
