# Doc-Tidy-AI：本地多源文档整理、去重与网盘接口框架（粗糙 MVP）

面向个人电脑、微信/QQ 接收文件、聊天记录导出以及网盘文件的**本地优先（Local-First）智能整理框架**：

- **先下载到本地、只给建议、默认不改动原文件（Dry-Run）**；
- **安全事务闭环**：`Plan（扫描与建议） → Review（人工审核低置信度项） → Apply（归档与隔离） → Rollback（一键回滚）`；
- **绝不永久删除文件**：重复文件一律移入 `_quarantine/` 隔离区；
- **面向未来 AI Agent 扩展**：已内置 `doc_tidy/agent/tools.py`，预留 OpenAI Tool Calling / MCP 风格的安全工具接口。

---

## 目录结构

```text
doc-tidy-ai/
├── config/
│   ├── rules.yaml            # 自定义分类规则与去重阈值
│   └── llm.example.yaml      # OpenAI 兼容大模型配置模板（可选）
├── doc_tidy/
│   ├── cloud/                # 网盘抽象接口（CloudDriveConnector + LocalMock + WebDAV）
│   ├── sources/              # 多源扫描器（本地 / 微信 / QQ / 聊天导出 / 云端暂存）
│   ├── extractors/           # 内容提取（TXT/MD/JSON/CSV、零依赖 DOCX、可选 PyMuPDF PDF）
│   ├── dedup/                # 两级去重（L1 SHA-256 精确去重 + L2 文本近似去重）
│   ├── classifier/           # 分层分类（Tier-1 YAML 规则 -> Tier-2 可选 LLM -> Tier-3 人工审核）
│   ├── planner/              # Dry-Run 建议报告生成、安全执行器与一键回滚
│   ├── storage/              # SQLite 状态与审计回滚库
│   ├── agent/                # 预留给未来 AI Agent 接管的受控工具集
│   ├── web/                  # 零依赖本地 Web 审核控制台
│   ├── demo.py               # 一键生成安全演练沙盒
│   └── cli.py                # 命令行入口
└── tests/
    └── test_pipeline.py      # 端到端单元测试
```

---

## 快速体验（30 秒跑通完整流程）

在 `F:\workout\doc-tidy-ai` 目录下运行：

```powershell
# 1. 生成安全演练沙盒（含本地、模拟微信/QQ、聊天导出、模拟网盘及重复文件）并跑一次 Dry-Run
python -m doc_tidy demo

# 2. 启动本地 Web 审核控制台，在浏览器打开 http://127.0.0.1:8765 查看建议、批准、执行或一键回滚
python -m doc_tidy serve
```

也可以纯命令行操作：

```powershell
# 查看所有计划
python -m doc_tidy show

# 查看某次计划明细
python -m doc_tidy show <run_id>

# 执行归档（重复文件移入 _quarantine/，低置信度 review 项默认跳过直到你批准）
python -m doc_tidy apply <run_id>

# 一键回滚到移动前的原始路径
python -m doc_tidy rollback <run_id>
```

---

## 扫描自己的真实目录

```powershell
# 探测本机常见微信/QQ 接收文件目录（只读，不触碰加密聊天数据库）
python -m doc_tidy detect-chat

# 对指定目录做只读 Dry-Run，生成 Markdown 建议报告
python -m doc_tidy plan -s local:D:\待整理 -s wechat:C:\Users\你\Documents\WeChat Files\xxx\FileStorage\File -t D:\已归档
```

---

## 后续扩展指南

1. **开启 AI 语义分类**：复制 `config/llm.example.yaml` 为 `config/llm.yaml`，填入 OpenAI 兼容接口地址与 `api_key` 并设置 `enabled: true`。规则未命中的杂乱文件会自动走大模型分类，低于 `confidence_threshold` 的结果依然进入人工审核队列。
2. **接入真实网盘**：
   - 可直接使用 `doc_tidy/cloud/webdav.py`（配合 AList / OpenList / NAS 挂载阿里云盘、夸克、百度网盘等）；
   - 或继承 `doc_tidy/cloud/base.py` 中的 `CloudDriveConnector` 实现任意网盘 SDK，只负责把云端文件下载到本地暂存目录即可无缝接入整套本地流程。
3. **接入 AI Agent 自动操作**：直接使用 `doc_tidy/agent/tools.py` 中导出的 `AGENT_TOOL_SCHEMAS` 和 `AgentToolDispatcher`，内置安全护栏（执行归档必须显式 `confirm=true` 且自动跳过未批准的 `review` 项）。

---

## 运行测试

```powershell
python -m unittest discover -s tests -v
```
