# 交付清单（DELIVERABLES.md）

> 版本：1.0.0 ｜ 日期：2026-12-18 ｜ 状态：**可交付**
> 判定依据：docs/REQUIREMENTS.md §15 交付判定 + 各任务验收标准；证据以 git 提交与 e2e/ 实测为准。

## 1. 交付判定总览（REQUIREMENTS §15）

| # | 判定条件 | 状态 | 证据 |
|---|---|---|---|
| 1 | 第 2~12 节全部 P0 项验收通过 | ✅ | 后端 pytest 162/162（t3/t22/t23）；Web 浏览器 27/27+协议 48/48（t8/t16）；桌面 test-proxy 64/64（t9/t18/t19）；评审链全 pass |
| 2 | 9 个演示点集成环境完整走通 | ✅ | 生产服务器 E2E 34/34（`e2e/REPORT.md`，D1~D6 实测，D7~D9 见本清单 §3） |
| 3 | 零学校专属内容残留 | ✅ | `git grep -i` 全仓零命中（除 docs 清理指引与 .agent-teams 任务说明）；76MB 语料已删除（t1） |
| 4 | 三端 HTTPS 闭环（上传→进度→问答→引用→审计） | ✅ | t13 生产实测：HTTPS 自签链路注册→上传三格式→WS 进度→检索引用→SSE→审计 15 条（`e2e/REPORT.md` §1/§3） |

## 2. 交付物清单（逐项勾选）

### 2.1 服务端（t3/t20/t22/t23）

| 交付物 | 状态 | 证据 |
|---|---|---|
| FastAPI 服务端（约 60 模块，契约 docs/api.yaml 33 路径 44 路由） | ✅ | commit 5345d4c / 38653c4；t23 评审 pass |
| 多格式入库（11 种解析 + OCR 按需加载/空闲卸载） | ✅ | 生产实测 PDF(图像型)/DOCX/PNG ocr_used=[True,False,True]（e2e/REPORT.md §1） |
| 稀疏+稠密混合检索（加权 RRF、无命中断言、来源引用） | ✅ | 生产实测命中 1@0.016/3@0.016 + no_hit=true（同上） |
| SSE 流式问答（事件序列 meta/delta/sources/done/error） | ✅ | 生产实测 meta→error(50201 无 Key 预期路径)（同上） |
| WS 实时通道（心跳/重连/进度/presence，4401/4403） | ✅ | 生产实测 auth_ok/pong/job.progress×4/doc.status/kb.index（同上） |
| 安全（JWT/scrypt/设备令牌/限流/审计/安全头/密钥打码） | ✅ | 生产实测 401/40301/403/429(第4次)/安全头/审计 15 条/打码（e2e/REPORT.md §3） |
| 测试与自检 | ✅ | pytest 162/162；selftest 31/31；memcheck 170.6MB（t3） |

### 2.2 Web 端（t4/t15/t16/t17）

| 交付物 | 状态 | 证据 |
|---|---|---|
| Vue3+TS 全套页面（登录/问答/文档/管理面板） | ✅ | t11/t17 评审 pass；typecheck+build exit 0 |
| 企业级视觉（UI-STYLE.md v2 设计系统，零 AI 味） | ✅ | t16 浏览器 27/27；改版前后截图 7 组（tests/e2e/evidence/） |
| 品牌化可配置 | ✅ | t16 实测「云帆知识中台」+#0E7C66 全量替换生效 |
| 构建产物 web/dist（38 文件） | ✅ | 磁盘产物（按交付决策不入 git，镜像/EXE 构建时引用） |

### 2.3 桌面端（t5/t18/t19）

| 交付物 | 状态 | 证据 |
|---|---|---|
| EXE 双产物（NSIS 81.8MB + portable 81.6MB，内嵌最新 web/dist） | ✅ | desktop/release/；t13 哈希比对一致（e2e/REPORT.md §2） |
| 设备令牌 DPAPI 加密 + 占位符隔离 + 证书全链 pin | ✅ | t19 评审 pass；test-proxy 64/64 |
| GUI 冒烟 | ⚠️ 待用户干净 Windows | 本机沙箱禁止 Electron 启动（0x80000003，环境限制），代理链路已验证 |

### 2.4 部署（t6 + t14 收尾）

| 交付物 | 状态 | 证据 |
|---|---|---|
| Docker+Caddy 一键部署（公网 ACME / 内网自签双模式） | ✅ | 本机与生产双验证；t13 生产双容器 healthy |
| 一键脚本（install/run .sh/.bat，幂等）+ systemd | ✅ | 7 脚本 sh -n 全过；重复执行实测 |
| 备份/恢复脚本 | ✅ | 实测打包（data+secrets+.env）与解包还原 |
| demo 一键导入（5 格式样例 + ≥5000 块载体生成器） | ✅ | 端到端实测 6/6 ready + 检索命中 5（t6） |
| nginx 共存反代模式 | ✅ | 真机切换实测（127.0.0.1:18000，80/443 不抢占）；模板含 SPA 深链回退（t14 M4） |
| 部署手册（13 章） | ✅ | docs/deploy/DEPLOYMENT.md |
| 资源治理（限额/重启策略/OCR 峰值治理） | ✅ | 默认 1200m+WORKERS=1；t13 生产稳态 387.4MB（e2e/REPORT.md §4） |

### 2.5 契约与文档（t2/architect + t14）

| 交付物 | 状态 | 证据 |
|---|---|---|
| docs/api.yaml（唯一接口契约，33 路径） | ✅ | t23 评审逐条核对无偏离 |
| ARCHITECTURE / SECURITY / DATA-MODEL / QUALITY / WS-PROTOCOL / UI-STYLE / GLOSSARY / AGENTS / adr×4 | ✅ | t2 归档 |
| README.md（产品手册化） | ✅ | 本清单同批次（t14） |
| CHANGELOG.md | ✅ | 本清单同批次（t14） |
| docs/DEMO.md（十分钟演示脚本） | ✅ | 本清单同批次（t14） |
| 部署手册含 M3/M4/L1 治理结论 | ✅ | docs/deploy/DEPLOYMENT.md §2/§10/§11（t14 更新） |
| 安全威胁模型（桌面 dk- 回退 M2） | ✅ | docs/SECURITY.md §11（t14 补充） |

## 3. 演示点对照（REQUIREMENTS §13）

| 演示点 | 状态 | 证据 |
|---|---|---|
| D1 实时进度条（上传→WS 进度→完成通知） | ✅ 实测 | e2e/REPORT.md §1（job.progress×4、doc.status=ready） |
| D2 打字机流式+引用溯源 | ✅ 结构实测 | SSE meta→error(50201 无 Key)；引用字段与前端脚注定位（t16 27/27） |
| D3 企业 UI+品牌名配置 | ✅ 实测 | t16 品牌替换实测 + 截图 |
| D4 系统监控仪表 | ✅ 实测 | t13-04-stats.png；/metrics 清单 |
| D5 审计日志 | ✅ 实测 | 审计 15 条可观测 |
| D6 一键 HTTPS 部署 | ✅ 实测 | 生产双容器 healthy、本机 smoke（t6/t14） |
| D7 EXE 设备令牌 | ✅ 代理层 | test-proxy 64/64；GUI 待干净 Windows |
| D8 demo 一键导入 | ✅ 实测 | demo_import 6/6 ready（t6）；gen_pad ≥5000 块载体 |
| D9 演示脚本 | ✅ | docs/DEMO.md |

## 4. 仓库卫生

| 项 | 状态 | 证据 |
|---|---|---|
| 无密钥入库（.env/data/secrets 均被 .gitignore 覆盖） | ✅ | `git ls-files` 无 .env/密钥文件 |
| 学校语料与专属代码删除 | ✅ | 76MB 语料已删（t1）；全仓 git grep 零命中 |
| git 初始提交与完整历史 | ✅ | f09b57d 起 8 个提交（含本轮集成提交） |
| 工作树干净 | ✅ | 本轮提交后 `git status` 无未提交变更（.agent-teams 团队状态除外） |

## 5. 已知边界与待办

| 项 | 说明 | 责任/时机 |
|---|---|---|
| 桌面 EXE GUI 冒烟 | 本机沙箱禁 Electron；需用户干净 Windows 跑一遍配置→登录→问答 | 用户 |
| kb.example.com 正式证书 | DNS 就绪后跑 `deploy/scripts/nginx-coexist-setup.sh` 一键签发并切换（HTTP-01 webroot，与现有续期一致） | devops，DNS 就绪时 |
| 腾讯云安全组 | 18080/18443 未放行（t13 经 SSH 隧道完成）；正式对外需放行或走 80/443 共存 | 用户/captain |
| LLM Key 未配置 | 回答质量 5 题抽查待配 Key 后补测（当前按契约记录检索侧质量指标） | 用户提供 Key 后 |
| web/dist 不入 git | 交付决策：镜像/EXE 构建时从源码构建（t11 L4，供 captain 裁决） | captain |
| EXE 未签名 | SmartScreen 会有提示；契约未要求签名（t5 已记录） | 客户侧 |

## 6. 客户验收要点（交付话术）

1. 拿一台有 Docker 的服务器（≥1核2GB），`cp .env.example .env && bash install.sh`，10 分钟内浏览器打开即登录；
2. 首个注册账号即管理员；`bash deploy/scripts/demo.sh` 一键灌入演示数据；
3. 演示脚本见 `docs/DEMO.md`（十分钟：上传→进度→问答→引用→审计→监控）；
4. 正式对外：域名模式（§3 部署手册）或与既有 nginx 共存（§4），HTTPS 自动续期零维护。
