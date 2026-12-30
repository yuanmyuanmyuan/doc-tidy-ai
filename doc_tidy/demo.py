from __future__ import annotations

import struct
import zipfile
from pathlib import Path


def _write_minimal_docx(path: Path, text: str) -> None:
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", doc_xml.encode("utf-8"))


def _write_minimal_pptx(path: Path, text: str) -> None:
    slide_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        f"<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("ppt/slides/slide1.xml", slide_xml.encode("utf-8"))


def _write_minimal_xlsx(path: Path, sheet_name: str, cells: list[str]) -> None:
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheets><sheet name="{sheet_name}" sheetId="1"/></sheets></workbook>'
    )
    si_nodes = "".join(f"<si><t>{c}</t></si>" for c in cells)
    ss_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">{si_nodes}</sst>'
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/workbook.xml", wb_xml.encode("utf-8"))
        zf.writestr("xl/sharedStrings.xml", ss_xml.encode("utf-8"))


def _write_minimal_png(path: Path, width: int, height: int) -> None:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    data = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"\x00\x00\x00\x00"
    path.write_bytes(data)


def create_demo_workspace(base_dir: str | Path) -> dict[str, Path]:
    """Create a realistic messy sandbox exercising multi-signal rules, dedup, context inheritance & protection."""
    root = Path(base_dir).resolve()
    local_dir = root / "local_messy"
    study_sub = local_dir / "学习笔记"
    protected_repo = local_dir / "my_code_repo"
    wechat_dir = root / "wechat_files"
    qq_dir = root / "qq_files"
    chat_dir = root / "chat_exports"
    cloud_dir = root / "mock_cloud_drive"
    organized_dir = root / "organized_output"

    for d in (local_dir, study_sub, protected_repo, wechat_dir, qq_dir, chat_dir, cloud_dir, organized_dir):
        d.mkdir(parents=True, exist_ok=True)

    # 1. Two DIFFERENT invoices with 95% identical template (must NOT be flagged as near-dup!)
    invoice_jan = (
        "增值税电子普通发票\n开票日期：2026-01-15\n发票号码：20260115001\n"
        "购买方：某某科技有限公司\n项目：差旅住宿报销单\n价税合计：¥580.00\n备注：一月出差报销"
    )
    invoice_feb = (
        "增值税电子普通发票\n开票日期：2026-02-18\n发票号码：20260218099\n"
        "购买方：某某科技有限公司\n项目：差旅住宿报销单\n价税合计：¥920.50\n备注：二月出差报销"
    )
    (local_dir / "2026_01_差旅发票.txt").write_text(invoice_jan, encoding="utf-8")
    (local_dir / "2026_02_差旅发票.txt").write_text(invoice_feb, encoding="utf-8")

    # Orthogonal test: invoice screenshot PNG should go to 财务与票据, NOT 个人与生活/图片
    _write_minimal_png(local_dir / "差旅发票截图.png", 1920, 1080)

    # Office formats: DOCX, PPTX, XLSX, and code ZIP
    _write_minimal_docx(
        local_dir / "袁润生_AI应用开发_简历草稿.docx",
        "求职意向：AI应用开发工程师。教育背景：南京大学数学硕士。工作经历：华为数通自动化开发。",
    )
    _write_minimal_pptx(
        local_dir / "Q4数通巡检汇报.pptx",
        "本周完成 OMU NETCONF 自动化测试用例回归，路由器与防火墙缺陷统计与排障方案。",
    )
    _write_minimal_xlsx(
        local_dir / "12月报销明细.xlsx",
        "报销统计",
        ["发票号码", "报销金额", "价税合计", "增值税"],
    )
    with zipfile.ZipFile(local_dir / "utils_bundle.zip", "w") as zf:
        zf.writestr("main.py", "print('hello')")
        zf.writestr("README.md", "# Python utils")

    # Sibling-directory context inheritance test: 2 clear study files + 1 unnamed figure
    note_v1 = (
        "# FastAPI 与 RAG 架构设计笔记\n"
        "本笔记总结了 Python 后端服务与大模型混合检索（BM25 + 向量 + Rerank）的落地架构，"
        "包括异步任务调度、Docker Compose 部署、防幻觉校验与一键回滚事务日志设计。\n"
        "适合作为本地知识库和 AI 应用开发参考文档。\n"
    )
    (study_sub / "rag_architecture_note.md").write_text(note_v1, encoding="utf-8")
    (study_sub / "linux_network_notes.md").write_text("Linux 网络与 Python 自动化学习笔记", encoding="utf-8")
    (study_sub / "unnamed_asset_01.bin").write_bytes(b"BINARY_CHART_DATA")

    # Protected code repository (contains .git & pyproject.toml -> must be skipped completely!)
    (protected_repo / ".git").mkdir(exist_ok=True)
    (protected_repo / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    (protected_repo / "app.py").write_text("print('must not be moved')\n", encoding="utf-8")

    # Truly ambiguous file that should go to review (and can be learned via feedback!)
    (local_dir / "mystery_blob_99.dat").write_bytes(b"UNKNOWN_CONTENT_12345")

    # 2. Mock WeChat received files (exact duplicate of Jan invoice + desktop screenshot)
    (wechat_dir / "转发_2026_01_差旅发票(1).txt").write_text(invoice_jan, encoding="utf-8")
    _write_minimal_png(wechat_dir / "screenshot_demo.png", 2560, 1440)

    # 3. Mock QQ received files (near-duplicate of rag_architecture_note.md)
    note_v2 = note_v1 + "补充：新增单元测试验证。\n"
    (qq_dir / "rag_architecture_note_群转发版.md").write_text(note_v2, encoding="utf-8")

    # 4. Mock exported chat record
    (chat_dir / "wechat_chat_202612.txt").write_text(
        "2026-12-28 张三: 周五前把项目架构图发我一下\n2026-12-28 我: 好的，已经整理到文档里了\n",
        encoding="utf-8",
    )

    # 5. Mock cloud drive folder
    (cloud_dir / "Python并发编程指南.pdf").write_bytes(b"%PDF-1.4\n% mock pdf bytes\n")
    (cloud_dir / "网盘备份_发票副本.txt").write_text(invoice_jan, encoding="utf-8")

    return {
        "root": root,
        "local": local_dir,
        "protected_repo": protected_repo,
        "wechat": wechat_dir,
        "qq": qq_dir,
        "chat_export": chat_dir,
        "cloud": cloud_dir,
        "organized": organized_dir,
    }
