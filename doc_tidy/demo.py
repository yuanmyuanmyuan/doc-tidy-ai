from __future__ import annotations

import zipfile
from pathlib import Path


def _write_minimal_docx(path: Path, text: str) -> None:
    """Create a valid minimal .docx archive with stdlib zipfile only."""
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", doc_xml.encode("utf-8"))


def create_demo_workspace(base_dir: str | Path) -> dict[str, Path]:
    """Create a safe, realistic messy sandbox with local, WeChat, QQ, chat export, and mock cloud files."""
    root = Path(base_dir).resolve()
    local_dir = root / "local_messy"
    wechat_dir = root / "wechat_files"
    qq_dir = root / "qq_files"
    chat_dir = root / "chat_exports"
    cloud_dir = root / "mock_cloud_drive"
    organized_dir = root / "organized_output"

    for d in (local_dir, wechat_dir, qq_dir, chat_dir, cloud_dir, organized_dir):
        d.mkdir(parents=True, exist_ok=True)

    # 1. Local messy files
    invoice_text = "增值税电子普通发票\n发票号码：20261230001\n价税合计：¥580.00\n项目：差旅报销单"
    (local_dir / "2026_差旅发票.txt").write_text(invoice_text, encoding="utf-8")

    note_v1 = (
        "# FastAPI 与 RAG 架构设计笔记\n"
        "本笔记总结了 Python 后端服务与大模型混合检索（BM25 + 向量 + Rerank）的落地架构，"
        "包括异步任务调度、Docker Compose 部署、防幻觉校验与一键回滚事务日志设计。\n"
        "适合作为本地知识库和 AI 应用开发参考文档。\n"
    )
    (local_dir / "rag_architecture_note.md").write_text(note_v1, encoding="utf-8")

    _write_minimal_docx(
        local_dir / "袁润生_AI应用开发_简历草稿.docx",
        "求职意向：AI应用开发工程师。教育背景：南京大学数学硕士。工作经历：华为数通自动化开发。",
    )
    (local_dir / "未命名_随机记录_001.txt").write_text(
        "今天下午三点记得去拿快递，顺便买两瓶矿泉水。", encoding="utf-8"
    )

    # 2. Mock WeChat received files (contains an EXACT duplicate of the invoice!)
    (wechat_dir / "转发_2026_差旅发票(1).txt").write_text(invoice_text, encoding="utf-8")
    (wechat_dir / "screenshot_demo.png").write_bytes(b"\x89PNG\r\n\x1a\nFAKEPNGDATA")

    # 3. Mock QQ received files (contains a NEAR duplicate of rag_architecture_note.md!)
    note_v2 = note_v1 + "补充：新增单元测试验证。\n"
    (qq_dir / "rag_architecture_note_群转发版.md").write_text(note_v2, encoding="utf-8")

    # 4. Mock exported chat record
    (chat_dir / "wechat_chat_202612.txt").write_text(
        "2026-12-28 张三: 周五前把项目架构图发我一下\n2026-12-28 我: 好的，已经整理到文档里了\n",
        encoding="utf-8",
    )

    # 5. Mock cloud drive folder (to be downloaded via LocalMockCloudConnector)
    (cloud_dir / "Python并发编程指南.pdf").write_bytes(b"%PDF-1.4\n% mock pdf bytes\n")
    (cloud_dir / "网盘备份_发票副本.txt").write_text(invoice_text, encoding="utf-8")

    return {
        "root": root,
        "local": local_dir,
        "wechat": wechat_dir,
        "qq": qq_dir,
        "chat_export": chat_dir,
        "cloud": cloud_dir,
        "organized": organized_dir,
    }
