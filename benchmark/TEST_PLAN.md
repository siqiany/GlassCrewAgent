# GlassCrewAgent 公开基准测试计划

## 1. 目标

评测分成三个层次，避免用单一平均分掩盖系统问题：

1. 材料科学知识：MaScQA，以及带参考答案的 MatTools QA。
2. 材料工具能力：MatTools real-world tool-usage 子集，重点关注 pymatgen、结构和性质计算。
3. GlassCrewAgent 端到端能力：玻璃检索、Materials Project、CVAE、Meep、VASP 和 reviewer 工作流。

## 2. 推荐测试矩阵

| 阶段 | 数据 | 样本数 | 重复次数 | 用途 |
|---|---:|---:|---:|---|
| 冒烟测试 | `benchmark/data/smoke.jsonl` | 2 | 1 | 验证接口、日志和绘图 |
| 小规模开发 | MatTools QA | 100 | 1 | 快速发现提示词和解析错误 |
| 正式知识评测 | MatTools QA | 分层抽取 1,000 | 3 | 比较材料知识与工具理解 |
| 补充专家评测 | MaScQA | 650 | 3 | 材料推理；需答案键或盲审 |
| 工具评测 | MatTools real-world | 49题/138子任务 | 3 | 工具选择与可执行性 |
| 项目专项 | 玻璃端到端集 | 至少100 | 5 | 评价真实研究流程 |

## 3. 对比模型

至少包含以下四组，并固定温度、最大输出长度和题目顺序：

- GlassCrewAgent 完整版；
- GlassCrewAgent 去掉 reviewer 的消融版；
- 一个通用闭源 LLM；
- 一个可公开复现的开源通用 LLM；
- 一个材料/科学领域模型。

所有模型必须使用同一数据版本和同一参考答案。领域模型可以通过任意 OpenAI 兼容服务接入，配置示例见 `config/models.example.yaml`。

## 4. 指标

- 多选题：选择准确率；
- 数值题：相对误差，以及截断到 `[0,1]` 的 `1-relative_error`；
- 自由回答：Exact Match 与 token F1；
- 系统指标：执行成功率、可评分覆盖率、每题延迟、输入/输出 token；
- 正式结果：均值和题目级 bootstrap 95% 置信区间；
- 多次重复：报告均值、标准差和失败率，不能只保留最好一次。

MaScQA 的公开 `mascqa-eval.json` 不包含答案键。框架会运行题目，但不会产生虚假的自动准确率；应补充合法答案键或进行不知道模型身份的专家盲评。

## 5. 公平性控制

1. 数据在正式运行前冻结，并记录 SHA-256。
2. 按题目 ID 进行确定性抽样，默认随机种子为42。
3. 不向任何模型暴露参考答案、评分代码或其他模型输出。
4. GlassCrewAgent 可以使用其产品定义中的工具；同时增加“所有模型禁止工具”的知识对照组。
5. 对 API 失败进行记录，不自动将失败样本从分母移除。
6. Materials Project 在线数据应缓存版本，避免数据库更新造成时间漂移。
7. CVAE 测试必须按原始文献或组分簇切分，禁止随机行切分造成训练测试泄漏。

## 6. 运行方法

下载公开数据：

```bash
python3 benchmark/download_public_benchmarks.py
```

MatTools 以 Parquet 发布，读取它需要 `pyarrow`。若当前环境没有该包，先在项目环境中安装 `pyarrow`；MaScQA 不需要这个额外依赖。

复制并编辑模型配置：

```bash
cp benchmark/config/models.example.yaml benchmark/config/models.local.yaml
```

先运行小样本：

```bash
python3 -m src.GlassCrewAgent.benchmarking.cli run \
  --dataset benchmark/data/smoke.jsonl \
  --models benchmark/config/models.local.yaml \
  --limit 2 --seed 42 --output benchmark_results
```

重新汇总和绘图：

```bash
python3 -m src.GlassCrewAgent.benchmarking.cli report benchmark_results/<run-id>
```

每次运行目录包含原始回答、逐题成绩、manifest、汇总 CSV、95% 置信区间和图表。论文或报告应以逐题结果为审计依据。

完全离线地检查整条结果管道：

```bash
python3 benchmark/run_smoke.py
```
