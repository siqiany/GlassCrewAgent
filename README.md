# GlassCrewAgent

> 基于 CrewAI 的多智能体协作系统，用于自动化玻璃材料研究与逆向设计。

## 概述

GlassCrewAgent 利用 8 个专业 AI 智能体协同工作，覆盖从文献检索、材料属性查询、玻璃组分生成、光电探测晶体逆向设计、FDTD 电磁仿真到 VASP 第一性原理计算的完整研究流程。系统提供 **Web 界面**（Flask + SSE 实时流式推送）和 **命令行**两种交互方式。

### 工作流

```
文献检索 → 材料属性查询 → 组分生成 → FDTD 仿真 → 验证 → [迭代] → 最终报告
```

## 项目结构

```
GlassCrewAgent/
├── app.py                         # Flask Web 界面（SSE 实时日志）
├── setup.py                       # 包配置
├── environment.yml                # Conda 环境依赖
├── requirements.txt               # Pip 依赖（版本锁定）
├── .env                           # 环境变量（API 密钥、连接配置）
├── templates/
│   └── index.html                 # Web 前端
├── src/GlassCrewAgent/
│   ├── crew.py                    # Crew 定义与智能体编排
│   ├── main.py                    # CLI 入口
│   ├── config/
│   │   ├── agents.yaml            # 智能体角色与目标
│   │   └── tasks.yaml             # 任务定义与协作流程
│   └── tools/
│       ├── generalCommon.py       # arXiv 检索与 PDF 阅读
│       ├── qdrant_search_tool.py  # 本地论文库语义搜索
│       ├── MPtools.py             # Materials Project API 查询
│       ├── VAE_tools.py           # CVAE 玻璃组分生成
│       ├── meep_tools.py          # FDTD 电磁仿真（Meep）
│       ├── vasp_tools.py          # VASP 入口（仅暴露 6 个高层工具）
│       ├── vasp_platform.py       # 超算平台交互（SSH/API）
│       ├── vasp_simulation.py     # VASP 输入生成与工作流编排
│       └── vasp_analysis.py       # VASP 结果解析与可视化
├── tests/                         # 测试文件
├── output/                        # 生成的报告与仿真结果
└── data/                          # VAE 模型、Qdrant 向量库
```

## 快速开始

### 环境要求

- Python ≥ 3.12
- Conda（推荐）或 pip
- [Meep](https://meep.readthedocs.io/)（conda-forge 安装）
- [VASP](https://www.vasp.at/)（可选，用于 DFT 计算，需超算平台）
- [Qdrant](https://qdrant.tech/)（可选，用于本地论文语义搜索）

### 安装

```bash
# 克隆仓库
git clone <repo-url> && cd GlassCrewAgent

# 方式一：Conda（推荐）
conda env create -f environment.yml
conda activate GlassCrewAgent

# 方式二：pip + conda 混合
pip install -r requirements.txt
conda install -c conda-forge pymeep   # pymeep 仅在 conda-forge 可用

# 安装项目本身
pip install -e .
```

### 环境配置

复制并编辑 `.env` 文件，填入你的 API 密钥：

```bash
# === LLM 配置（支持 DeepSeek / Qwen / OpenAI 兼容接口） ===
OPENAI_API_BASE=https://api.deepseek.com/v1
OPENAI_API_KEY=your-api-key
MODEL_NAME=deepseek-chat

# === Embedding 模型 ===
EMBEDDING_NAME=text-embedding-v2
EMBEDDING_API_BASE=https://dashscope.aliyuncs.com/compatible-mode/v1
EMBEDDING_API_KEY=your-api-key

# === Materials Project API ===
MP_KEY=your-mp-api-key

# === VASP 超算连接（可选） ===
SUPERCOMPUTING_HOST=your-hpc-host
SUPERCOMPUTING_USERNAME=your-username
SUPERCOMPUTING_PRIVATE_KEY_PATH=/home/you/.ssh/id_rsa
VASP_MODULE_NAME=vasp-5.4.4
PMG_VASP_PSP_DIR=/path/to/potcar
```

### 启动

```bash
# Web 界面（浏览器访问 http://localhost:5000）
python app.py

# 命令行
python src/GlassCrewAgent/main.py
```

Web 界面提供两个标签页：
- **📋 运行日志** — 终端风格实时滚动日志
- **📝 结果视图** — Markdown 渲染的最终报告，支持下载

## 智能体

| 智能体 | 职责 | 工具 |
|---|---|---|
| **searcher** | 文献检索 | arXiv 搜索、Qdrant 语义搜索、PDF 阅读 |
| **mp_agent** | 材料属性查询 | Materials Project API（结构、带隙、介电常数等） |
| **composition_generator** | 玻璃组分生成 | CVAE 模型（折射率、阿贝数 → 组分） |
| **photoelectric_inverse_designer** | 光电探测晶体逆向设计 | CVAE（波长/带隙 → 新化学式）+ MatterGen GPU 晶体 |
| **fdtd_simulation_agent** | FDTD 电磁仿真 | Meep（透射率/反射率、场分布、谐振频率） |
| **vasp_calculation_expert** | DFT 第一性原理计算 | VASP（结构优化、能带、态密度） |
| **reviewer** | 结果验证 | 组分合理性、仿真结果交叉验证 |
| **manager** | 流程编排 | 任务分发、迭代控制、最终报告生成 |

## 工具能力

### 文献检索
- arXiv 论文搜索与批量下载
- 本地 PDF 全文解析（PyMuPDF）
- Qdrant 向量库语义检索（E5 嵌入模型）

### 材料属性（Materials Project）
- 晶体结构信息、密度、对称性
- 带隙查询（按化学式 / 材料 ID）
- 介电常数、体积/密度查询
- 按元素搜索材料

### 玻璃组分生成（CVAE）
- 输入：目标折射率、阿贝数、平均色散
- 输出：77 种组分比例 + 玻璃化转变温度 Tg

### 光电探测晶体逆向设计（新增 CVAE）
- 输入：目标波长（可选显式带隙）和禁用元素
- 输出：新的电中性半导体化学式；不将带隙代理表述为探测率、响应率等器件指标
- 默认第二阶段：MatterGen 按元素体系为每个候选化学式生成一个晶体结构（CUDA
  必须可用）。项目会自动发现已安装的 MatterGen；如安装位置不同，配置
  `PHOTOELECTRIC_MATTERGEN_EXECUTABLE`；如模型缓存不在默认位置，再配置
  `PHOTOELECTRIC_MATTERGEN_HF_HOME`。设置 `generate_crystal=False` 可只输出化学式。

### FDTD 电磁仿真（Meep）
- 1D/2D/3D 仿真单元
- 连续波 / 高斯脉冲光源
- 色散材料（Lorentzian 模型）
- 透射率/反射率谱计算
- 电场分布提取
- 谐振频率分析

### VASP DFT 计算
- 一键态密度 + 能带结构计算
- 结构优化 → SCF → 非自洽能带
- 9+ 种可视化（DOS、能带、轨道投影、收敛图）
- HTML 报告生成
- 双模式连接：SSH / REST API（AK/SK 认证）

## 测试

```bash
# 运行所有测试
python -m pytest tests/ -v

# 单独测试模块
python -m pytest tests/test_MPtools.py -v
python -m pytest tests/test_meep_tools.py -v
python -m pytest tests/test_VAE_tools.py -v

# VASP 端到端测试
python tests/test_vasp_end_to_end.py mp-149
```

## 输出

| 内容 | 路径 |
|---|---|
| 最终报告 | `output/final_glass_report_{timestamp}.md` |
| Meep 仿真 | `output/meep_simulations/` |
| VASP 计算 | `src/GlassCrewAgent/data/vasp_calculations/` |
