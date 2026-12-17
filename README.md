# xjy 站点语料 RAG 问答系统

> 面向 **西安交通工程学院（xjy.edu.cn）** 站点内容的检索增强问答系统：
> jieba 分词 + **BM25 / TF-IDF 稀疏混合检索** + DeepSeek 生成 + Gradio 界面，
> 带账号登录、会话历史与个人知识片段，知识库落 MySQL，索引独立落盘。

A Chinese RAG Q&A system over the xjy.edu.cn website corpus: jieba tokenization, hybrid
BM25 + TF-IDF retrieval on a self-built sparse index, DeepSeek chat completions, MySQL storage,
Gradio UI with login / chat history / personal snippets, and one-command installation.

---

## 一、这套系统现在是什么

| 维度 | 实际情况（均为本机实测） |
|---|---|
| 语料 | `xjy_corpus.txt`，76.2 MB，**23,304 篇**网页，2,525 万字正文，259 个栏目 |
| 分块 | 段落优先切块（块长 600 字 / 重叠 90 字）→ **60,487 块** |
| 索引 | 自建稀疏索引：**60,483 块 / 106,396 词 / nnz 791 万**，落盘 63.3 MB |
| 构建耗时 | 入库 32 s + 建索引 94 s（单机、无 GPU） |
| 启动加载 | 索引加载 **0.22 s**（不再是每次启动重算） |
| 单次问答 | 检索 0.96 s + 生成约 3.2 s |
| 前端 | Gradio 6：登录 / 问答 / 会话历史 / 个人知识片段 / 账号管理 |

## 二、核心特性

| 特性 | 说明 |
|---|---|
| **混合检索** | BM25（词频）与 TF-IDF（词权重）按 `RETRIEVAL_ALPHA` 加权，公式见第六节 |
| **索引与数据库分离** | 语料在 MySQL，检索索引落 `index/`，启动只读索引，秒级就绪 |
| **语料结构化入库** | 每块带 `title / column_name / publish_date / source_url`，可按栏目与日期筛选 |
| **同文档去重** | 同一篇文档只保留得分最高的块，参考来源不会出现重复条目 |
| **引用可溯源** | 回答末尾列出《标题》、栏目、日期与原文链接 |
| **无命中断言** | 词面完全不重合时直接给出提示，不调用大模型（省额度、避免幻觉） |
| **账号体系** | PBKDF2 口令哈希、按用户隔离的会话与个人片段、首用户自动成为管理员 |
| **幂等入库** | 唯一键 `(doc_id, chunk_index)`，重复执行 `build_index.py` 不会重复写入 |
| **配置外置** | 密钥、库口令、检索参数全部来自 `.env`，源码零明文 |
| **双部署路径** | 本地 venv（`install.bat` / `install.sh`）与 Docker Compose（自带 MySQL） |

---

## 三、目录结构

```
RAG-model-RAG--main/
├── app.py                      # 入口：初始化账号/会话表、加载索引、启动界面
├── rag/
│   ├── config.py               # 环境变量 → 不可变配置对象（含值域校验）
│   ├── corpus.py               # xjy 语料解析（头部字段 → Document）
│   ├── text_utils.py           # 清洗 / 分句 / 段落切块 / jieba 分词 / 指纹
│   ├── db.py                   # MySQL：建库建表、批量写入、流式读取、按主键回表
│   ├── index.py                # 稀疏索引：构建 / 落盘 / 加载 / BM25+TF-IDF 打分
│   ├── retriever.py            # 检索器：索引 + 元数据过滤 + 回表 + 同文档去重
│   ├── llm.py                  # DeepSeek / OpenAI 兼容客户端（重试 + 超时校验）
│   ├── pipeline.py             # 问答主流程：检索 → 提示词 → 生成 → 附来源
│   ├── accounts.py             # 账号、个人片段、会话与消息（按用户隔离）
│   ├── sessions.py             # 服务端登录会话文件（TTL、失效清理）
│   └── ui.py                   # Gradio 界面（登录 + 问答 + 数据管理）
├── scripts/
│   ├── build_index.py          # 两阶段构建：入库 + 建索引（支持 --reset/--limit/--dry-run）
│   └── check.py                # 六项自检：配置/语料/数据库/索引/检索/模型
├── sql/
│   ├── schema.sql              # 文档块表 DDL（表名占位符由程序替换）
│   └── accounts.sql            # 账号相关表 DDL
├── tests/                      # 70+ 项单元测试（不需要数据库与网络）
├── index/                      # 生成的检索索引（vocab.txt / matrix.npz / meta.json）
├── xjy_corpus.txt              # 语料（76 MB，多篇网页拼接，格式见第五节）
├── .env / .env.example         # 私密配置 / 模板
├── requirements.txt            # 运行依赖
├── Dockerfile / compose.yaml   # 容器镜像与编排（app + MySQL 8）
├── install.bat / run.bat / ... # Windows 一键脚本（英文提示，避免 cmd 代码页问题）
├── install.sh / run.sh / ...   # Linux / macOS 一键脚本
└── pyproject.toml              # pytest / ruff 配置
```

---

## 四、快速开始

### Windows（本地）

```bat
install.bat        :: 建 .venv、装依赖、生成 .env（仅首次）
:: 编辑 .env：填 DEEPSEEK_API_KEY 与 DB_PASSWORD
build_index.bat    :: 解析 76 MB 语料并建索引（首次约 2~3 分钟）
check.bat          :: 自检（应全绿）
run.bat            :: 打开 http://127.0.0.1:7860
```

### Linux / macOS（本地）

```bash
bash install.sh
# 编辑 .env
bash build_index.sh
bash check.sh
bash run.sh
```

### Docker（自带 MySQL）

```bash
cp .env.example .env          # 填 DEEPSEEK_API_KEY 与 DB_PASSWORD（同时作为 MySQL root 口令）
docker compose up -d --build  # 首次会构建镜像并自动灌库
# 访问 http://127.0.0.1:7860
docker compose logs -f app
docker compose down            # 停止（保留数据卷）
```

> Windows 只需安装 Docker Desktop（自动管理 `docker-desktop` WSL2 发行版，无需手动开 WSL）。
> 上一版实测过：`db` 容器 healthy、`app` 容器自动入库并对外提供服务。
> Docker Hub 不可达时，在 `.env` 里加镜像站参数（见 FAQ）。

### 手动方式

```bash
python -m venv .venv && .venv\Scripts\activate     # Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env
python scripts/build_index.py
python scripts/check.py
python app.py
```

---

## 五、语料格式与解析

`xjy_corpus.txt` 是多篇网页的拼接，单篇格式：

```
================================================================================
标题：通信与人工智能学院成功举办人工智能前沿专题讲座
站点：学校主站（www.xjy.edu.cn）
栏目：交院新闻 / 院部动态
日期：2026-10-30
来源：通信与人工智能学院
链接：https://www.xjy.edu.cn/jyxw/ybdt/2116094198424862721.html
--------------------------------------------------------------------------------
正文第一段……
正文第二段……
```

解析器（`rag/corpus.py`）的处理：

- 以「至少 20 个 `=`」的行切分文档，`标题/站点/栏目/日期/来源/链接` 任缺其一都不丢文档；
- 日期兼容 `2026-10-30`、`2026年10月30日`、`2026/3/1`，非法日期留空；
- 正文不足 30 字的文档视为无效（实测丢弃的那类空壳说明页）；
- 字段实测缺失：日期 1,229 篇、来源 19 篇、栏目 1 篇 —— 都有兜底。

解析用流式迭代（逐行读、逐篇 yield），不会把 76 MB 一次性展开成文档列表。

---

## 六、检索实现

### 6.1 为什么不用 `rank_bm25` / `scikit-learn`

上一版用在 46 万字的无人机语料上没问题，但当前规模是 **2,525 万字 / 6 万块**：

| 方案 | 问题 |
|---|---|
| `rank_bm25.BM25Okapi` | 每个块的 Counter 常驻内存，这个规模要 GB 级 |
| `TfidfVectorizer` | 需要**再分词一遍**（分钟级），且与 BM25 各建一套结构 |
| 本实现 | 只存「词表 + CSR 词频矩阵」，一次分词、两个打分器共用 |

### 6.2 打分公式

```
BM25:   idf(t)   = ln(1 + (N - df(t) + 0.5) / (df(t) + 0.5))
        score(q) = Σ_t idf(t) · tf(t,d)·(k1+1) / (tf(t,d) + k1·(1-b+b·|d|/avgdl))
        默认 k1=1.5, b=0.75（.env 可调）

TF-IDF: idf(t)   = ln((1+N)/(1+df(t))) + 1
        w(t,d)   = (1 + ln tf(t,d)) · idf(t)，行内 L2 归一化
```

两者各自按查询最高分归一化后加权：`score = α·BM25 + (1-α)·TF-IDF`（默认 α=0.6），
再按「最高分 × `RETRIEVAL_SCORE_THRESHOLD`」过滤弱相关块。

实现上把 BM25 与 TF-IDF 各变换成一张 CSR 矩阵，查询时两次稀疏矩阵乘即可打分
（`tests/test_index.py` 里有一份独立实现的朴素 BM25 用于校验公式一致性）。

### 6.3 索引文件

```
index/
├── vocab.txt      # 词表，每行一个词，行号即词 id
├── matrix.npz     # CSR：indptr / indices / data（词频）+ doc_len / df / row_ids / columns / dates
└── meta.json      # 版本、参数、栏目表、构建时间、空块数
```

`row_ids` 保存数据库主键，命中后按主键回表取正文，因此索引里不含全文（63 MB 而不是 200 MB+）。
词表裁剪由 `MIN_DF`（默认 2，滤掉只出现一次的词）与 `MAX_FEATURES`（默认 40 万）控制。

### 6.4 元数据筛选

```python
pipeline.answer("有哪些招聘公告", column="招聘信息", date_from="2026-01-01")
```

界面暂未暴露筛选控件，检索层与脚本都已支持（`scripts/check.py --column "通知公告"`）。

---

## 七、构建知识库

```bash
python scripts/build_index.py               # 入库 + 建索引（幂等，可重复跑）
python scripts/build_index.py --reset       # 清表重建（换语料时用）
python scripts/build_index.py --dry-run     # 只统计语料，不写库
python scripts/build_index.py --limit 500   # 只处理前 500 篇（调试）
python scripts/build_index.py --skip-ingest # 只重建索引（改了分词/词表时）
python scripts/build_index.py --skip-index  # 只入库
```

实测输出：

```
语料：xjy_corpus.txt（76.2 MB）
入库完成：23304 篇 → 60487 块，新增 60487 条，跳过重复 0 条（32.2s）
索引构建完成：60483 块 / 106396 词（nnz=7910488，用时 94.1s）
索引已保存到 index（63.3 MB）
索引就绪：60483 块 / 106396 词（数据库 60487 块，空块跳过 4）
```

> 「空块跳过 4」：这几块正文只有数字/标点，分词后为空，不参与检索。

---

## 八、配置项（.env 摘要）

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DEEPSEEK_API_KEY` | — | **必填** |
| `DB_NAME` / `DB_TABLE` | `xjy_rag` / `doc_chunks` | 库名与表名（表名有白名单校验） |
| `DATA_FILE` | `xjy_corpus.txt` | 语料路径 |
| `CHUNK_SIZE` / `CHUNK_OVERLAP_RATIO` | `600` / `0.15` | 切块参数 |
| `INDEX_DIR` | `index` | 索引目录 |
| `MIN_DF` / `MAX_FEATURES` | `2` / `400000` | 词表裁剪 |
| `RETRIEVAL_TOP_K` / `RETRIEVAL_ALPHA` / `RETRIEVAL_SCORE_THRESHOLD` | `4` / `0.6` / `0.35` | 检索参数 |
| `BM25_K1` / `BM25_B` | `1.5` / `0.75` | BM25 参数 |
| `USER_DICT` | `data/userdict.txt` | 自定义词典（不存在则跳过） |
| `SESSION_TTL_SECONDS` | `604800` | 登录会话有效期 |
| `GRADIO_SERVER_NAME` / `GRADIO_SERVER_PORT` | `127.0.0.1` / `7860` | 监听地址 |

完整列表见 `.env.example`。

---

## 九、账号与会话

- 首个注册用户自动成为**管理员**，可在界面里管理用户、角色与启用状态；
- 口令用 `pbkdf2_sha256` 加盐哈希存储；登录会话写服务端文件（`.session/`，已 gitignore），
  浏览器只保存令牌，不存用户信息；
- 每位用户有自己的**会话历史**与**个人知识片段**（增删改查，仅本人可见）；
  个人片段目前**不参与**公共问答检索，如需检索可扩展成独立索引。

---

## 十、与上一版（无人机语料）的差异

| 项目 | 上一版 | 现在 |
|---|---|---|
| 领域 | 无人机/低空经济法规 | 西安交通工程学院站点内容 |
| 语料规模 | 46 万字 / 553 块 | 2,525 万字 / 60,487 块 |
| 检索索引 | 启动时全量重算（rank_bm25 + sklearn） | 落盘稀疏索引，启动 0.22 s 加载 |
| 分块 | 定长 400 字 | 段落优先 600 字 + 90 字重叠 |
| 元数据 | 只有来源文件名 | 标题 / 栏目 / 日期 / 原文链接 |
| 筛选 | 无 | 栏目 + 日期区间 |
| 命中重复 | 同文档多块会一起返回 | 同文档只保留最高分块 |
| 账号体系 | 无 | 登录 / 角色 / 会话历史 / 个人片段 |

迁移动作（本次已完成）：删除旧库 `my_vector_db`（无人机语料块），把其中唯一的管理员账号
迁入 `xjy_rag`，删除 `test.txt`、`tfidf_model.pkl`、`词向量/` 等旧文件，
`DB_NAME` 改为 `xjy_rag`、`DB_TABLE` 改为 `doc_chunks`。

---

## 十一、开发与自检

```bash
pip install -r requirements-dev.txt
pytest -q            # 70+ 项单元测试，不需要数据库与网络
ruff check .         # 代码风格检查
python scripts/check.py            # 六项自检
python scripts/check.py --api      # 额外真实调用一次大模型
python scripts/check.py --query "招聘 教师" --column "招聘信息"
```

---

## 十二、常见问题

**Q：`build_index.py` 报「检测到旧版表结构（缺少 doc_id 列）」**
A：旧表结构不兼容，执行 `python scripts/build_index.py --reset` 重建。

**Q：启动报「检索索引不可用」**
A：索引还没建或目录被清空，执行 `python scripts/build_index.py --skip-ingest`。

**Q：改了语料但回答没变**
A：需要重建：`python scripts/build_index.py --reset`；界面进程重启后加载新索引
（或在代码里调用 `pipeline.reload()` 热加载）。

**Q：回答总是「资料中没有相关内容」**
A：降低 `RETRIEVAL_SCORE_THRESHOLD`（如 0.2 或 0）后重启；或用站点常见说法提问。

**Q：`docker compose build` 卡在 `FROM`**
A：Docker Hub 不可达。在 `.env` 里加镜像站后重建：

```ini
PYTHON_IMAGE=docker.1panel.live/library/python:3.12-slim
MYSQL_IMAGE=docker.1panel.live/library/mysql:8.0
PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
```

**Q：`index/` 要不要提交到仓库**
A：不要，已被 `.gitignore` 忽略（63 MB），用 `build_index.py` 生成。

---

## 十三、安全须知

1. `.env` 与 `.session/` 都已被忽略，**不要**把密钥、令牌写进源码或提交记录；
2. 模板里的历史密钥曾以明文出现在源码中，如仍可用请立即**吊销重发**；
3. Gradio 界面默认只监听 `127.0.0.1`；对外提供服务请加反向代理与 HTTPS，并保持登录鉴权开启；
4. 数据库账号遵循最小权限原则，不要长期用 root 对外。

---

## 十四、可扩展方向

- **稠密检索**：接入 BGE / m3e，与当前稀疏检索做三路融合；
- **重排序**：Top-20 加 Cross-Encoder 精排；
- **个人片段入检索**：把每位用户的片段做成独立小索引，检索时并集合并；
- **界面筛选**：把 `column` / `date_from` 作为 Gradio 附加输入暴露出来；
- **评测集**：用 50 条标注问题量化 Recall@K 与答案忠实度，再调 α / 阈值 / 块长；
- **增量索引**：按文档指纹只重算变化的块，避免全量重建。
