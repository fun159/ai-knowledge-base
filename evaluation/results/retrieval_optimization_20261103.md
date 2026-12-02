# 检索优化消融报告（2026-11-03）

## 结论

最终采用：候选池倍数 4、关键词 IDF、确定性同义词扩展、相邻块半径 1、CrossEncoder 重排预算 15。

该配置把开发集的 Top-5 Hit Rate 从 77.3% 提升到 90.9%，Recall 从 72.7% 提升到 86.4%，MRR 从 0.610 提升到 0.706。验证集的 Hit Rate、Recall 与拒答准确率保持不变，MRR 从 0.526 小幅提升到 0.532。

20 候选配置没有带来额外质量提升，却增加了 CPU 重排成本，因此未采用。

## 实验协议

- 数据集：`evaluation/acm2604396_v1.json`
- 固定分层种子：`20261027`
- 开发集：25 题，其中 22 道可回答、3 道不可回答
- 验证集：15 题，其中 13 道可回答、2 道不可回答
- 指标：Top-5 Hit Rate、Recall、MRR、拒答准确率
- 模型：`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`
- 评测语料锁定到标签对应的 PDF v1，避免 v2–v4 重复内容污染排名

## CrossEncoder 结果

| 切分 | 配置 | Hit Rate | Recall | MRR | 拒答准确率 |
|---|---|---:|---:|---:|---:|
| 开发集 | baseline，15 候选 | 77.3% | 72.7% | 0.610 | 未启用拒答 |
| 开发集 | optimized，15 候选 | 90.9% | 86.4% | 0.706 | 未启用拒答 |
| 验证集 | baseline，15 候选 | 76.9% | 73.1% | 0.526 | 50.0% |
| 验证集 | optimized，15 候选 | 76.9% | 73.1% | 0.532 | 50.0% |

开发集命中提升 13.6 个百分点；验证集质量没有退化。CPU 延迟受首次 Hugging Face 检查、模型冷启动和缓存影响较大，因此本报告不把跨进程的单次延迟差异作为结论。相同候选预算下，优化不会增加 CrossEncoder 的最大推理对数。

## 候选覆盖诊断

旧关键词检索 Top-5 Hit Rate 为 72.7%，Top-20 候选覆盖率为 95.5%。唯一仍未覆盖的问题，其正确答案块紧邻已召回的第一名块。相邻块扩展正是针对这一结构性缺口，而不是针对测试题硬编码答案。

混合检索在不使用 CrossEncoder 时，优化前后 Hit Rate 均为 72.7%，但 Recall 从 68.2% 提升到 70.5%，MRR 从 0.380 提升到 0.490。

## 冻结集说明

`acm2604396_frozen_test_v1` 的结果在 2026-10-28 已经被观察过，因此本轮没有把它当作无偏调参集，也没有根据其题目修改同义词或参数。后续若需要新的最终泛化结论，应重新标注一份从未查看结果的冻结 v2 数据集。

## 复现命令

```powershell
python -m tools.evaluate_retrieval evaluation/acm2604396_v1.json --k 5 --mode reranked --split calibration --disable-answerability-guard --skip-reindex --summary-only --profile baseline
python -m tools.evaluate_retrieval evaluation/acm2604396_v1.json --k 5 --mode reranked --split calibration --disable-answerability-guard --skip-reindex --summary-only --profile optimized
python -m tools.evaluate_retrieval evaluation/acm2604396_v1.json --k 5 --mode reranked --split test --skip-reindex --summary-only --profile baseline
python -m tools.evaluate_retrieval evaluation/acm2604396_v1.json --k 5 --mode reranked --split test --skip-reindex --summary-only --profile optimized
```
