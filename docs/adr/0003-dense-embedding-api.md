# 0003 — 稠密向量：OpenAI 兼容嵌入 API + float16 落盘 + mmap 检索

稠密检索的嵌入向量由**外部 OpenAI 兼容 embeddings 接口**计算（复用 LLM 的同源配置，可独立覆盖 base_url/key/model），向量以 float16 存 `data/kbs/<kb_id>/dense/vectors.f16.npy`，检索时 mmap 加载 + 分批 cast float32 做余弦内积；未配置嵌入服务时该路整体缺席，平台退化为纯稀疏模式（旧系统 BM25+TF-IDF 内核原样保留）。选择理由是：内存预算（NFR-PER-03）禁止整载向量与本地嵌入模型常驻；工具链内没有可依赖的本地嵌入服务，远程 API 与 LLM 走同一信任边界、零新增基础设施；float16 使向量内存减半而 5k~100k 块规模的召回损失可忽略。

**Considered Options**：① 本地模型（sentence-transformers/BGE）——否决：模型常驻内存 1~2GB 级，直接击穿 800MB 预算，且下载与 CPU 推理时长拖垮「一键部署」体验；② sqlite-vec / 专用向量库——否决：引入新存储引擎与 C 扩展，与「SQLite 单文件可备份」的交付承诺冲突；③ API 嵌入 + 自管 npz——选中。

**Consequences**：稠密路依赖外部 API 可用性（失败时降级纯稀疏，不阻断问答）；向量维度在首次嵌入时自动探测并写入 meta.json；重排序（可选 Cross-Encoder）若启用同样纳入内存预算与惰性加载约束（QUALITY.md §6）。
