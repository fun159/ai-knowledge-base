# 智答库 Pro 单机部署与演示

## 启动

在项目根目录运行 PowerShell。发布配置使用独立的 Compose 项目和数据卷，默认开启 API Key 鉴权。应用端口绑定在本机回环地址，MySQL 通过容器网络访问。Docker 在 MySQL 健康检查通过后启动应用。 [Docker Compose 启动顺序](https://docs.docker.com/compose/how-tos/startup-order/)

```powershell
Copy-Item .env.release.example .env.release
```

在 `.env.release` 填入两个不同的强随机数据库密码、管理员密钥 `BOOTSTRAP_ADMIN_API_KEY` 和自己的 `DEEPSEEK_API_KEY`。若 8000 已占用，修改 `APP_PORT`。发布镜像使用 CPU 版 PyTorch，第一次构建需要下载依赖，首次使用混合检索、重排或 Docling 时还需下载相应模型。 [PyTorch 安装说明](https://pytorch.org/get-started/locally/)

```powershell
docker compose --env-file .env.release -f compose.release.yml config --quiet
docker compose --env-file .env.release -f compose.release.yml up -d --build --wait
docker compose --env-file .env.release -f compose.release.yml ps
```

访问 [智答库 UI](http://127.0.0.1:8000/ui/)，在页面顶部填管理员密钥并点击「应用密钥」。部署到服务器时，由配置好的 HTTPS 反向代理转发到回环端口，并为上传大小与超时留出空间。队列恢复依赖单应用实例，同一组数据库和暂存卷应保持一个 Worker。

新数据卷会自动运行 `init.sql`。对既有数据库升级时，先备份数据库和磁盘暂存文件，按顺序应用尚未执行的迁移，再上线新版。发布卷包括 MySQL、Chroma、待处理原件的 Spool 和模型缓存。MySQL 和 Spool 在停接入上传并暂停应用的情况下配套备份，便于一起恢复待处理任务。停止应用可以执行 `docker compose --env-file .env.release -f compose.release.yml stop`，保留全部数据卷。

## 健康检查和队列

| 路径 | 检查内容 |
| --- | --- |
| `GET /live` | 应用进程能返回 HTTP 请求 |
| `GET /ready` | MySQL、队列表结构、Worker 就绪时返回 200，否则 503 |
| `GET /health` | 查看数据库、检索配置、Worker 状态；数据库不可用时返回 503 |
| `GET /ops/ingestion` | 管理员可查看各状态的任务数；发布配置下未认证返回 401，普通成员返回 403 |
| `GET /ingestion-jobs/{job_id}` | 在对应知识库内查看单任务的失败文件、处理阶段和尝试次数 |

```powershell
Invoke-RestMethod http://127.0.0.1:8000/ready
docker compose --env-file .env.release -f compose.release.yml logs --tail 80 app db
```

依赖出错时先看 `/ready` 的原因。失败任务可在当前知识库的上传页重试。模型可用性需要实际检索或问答验收，`/ready` 只检查提供服务所需的本地依赖。队列状态统计是当前快照，历史趋势需要部署方定时采集。

## 演示数据与操作

仓库包含两份虚构企业手册。首次导入会单独创建「智答库 Pro · 星桥演示」知识库。上传完成后再次运行会复用同名演示库、文档和已标注的问题。若上一轮超时，先按任务编号确认任务已结束再运行。

```powershell
.\.venv\Scripts\python.exe -m tools.seed_demo --base-url http://127.0.0.1:8000 --prompt-api-key
```

1. 在 UI 切换到演示库，展示两份文档、文档版本和评测条目。
2. 问「星桥服务的回滚观察窗口为多少分钟？」预期回答 20 分钟，点击引用查看手册中的「灰度发布与回滚」证据。
3. 问「星桥服务的备用机房监控网址是什么？」预期提示证据不足。
4. 演示库的两道题用于走通界面。正式讲解实验时，引用[冻结集协议](../evaluation/PROTOCOL.md)和[答案性实验](../evaluation/results/answerability_optimization_20261104.md)中的独立口径。

默认导入命令会校验实际检索结果。配置可用的模型 API 后，可为同一命令加 `--ask`，额外验收 20 分钟、引用来源和拒答。首次拉取模型时可增大 `--timeout`，并等上传任务结束后再提问。

实际演示页面已留存两张截图，分别为[系统首页](../demo/ui-overview.jpg)和[已导入的检索评测题](../demo/ui-evaluation.jpg)。

### 本机验收记录

2026-11-30 在独立 MySQL 数据卷上构建并启动了发布镜像，数据库与应用健康检查通过。未认证的队列统计请求返回 401。重复导入后演示库保持两份文档和两道题，两个文档均建成 Chroma 索引。使用默认混合检索与 CrossEncoder 时，正例返回了「20 分钟」原文，负例触发了拒答且生成 Token 为 0。正例的 DeepSeek 生成和引用展示可通过配置正式密钥后执行 `--ask` 验收。自动化测试结果为 84 项测试及 9 个子测试通过。

## 简历和面试

**智答库 Pro｜可评测的企业文档 RAG 平台（个人项目）**

- 使用 FastAPI、Docling 和 MySQL 实现 PDF/DOCX 等文档的异步入库，按页码及章节保留证据元数据。通过持久化任务队列支持状态查询、失败重试和中断恢复。
- 结合关键词与 Chroma 向量召回，采用 RRF 融合和 CrossEncoder 重排序。通过证据不足拒答、回答引用校验和可点击证据卡，支持生成结果溯源。
- 构建 40 题分层评测集与 20 题冻结测试集，用 Hit@5、Recall@5、MRR 和拒答准确率对比检索策略。在 20 题冻结集 v1 的 15 道可回答题上，重排相对 RRF 的 Hit@5 从 40.0% 提升至 80.0%。
- 实现知识库级 RBAC 和文档版本回滚，提供 Docker Compose 单机部署、就绪检查和管理员队列状态查询。

面试时可展开两个取舍。第一，重排改善冻结集 Hit@5，但关键词基线取得了更高的 MRR，说明不同指标关注的结果不同。第二，15 题验证集中的拒答准确率来自 2 道负例，独立冻结集 v1 中对应结果是 20%。介绍每组结果时带上实验日期、语料、样本量及对比对象。
