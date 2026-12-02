# -*- coding: utf-8 -*-
"""生成 4 份评测用 PDF：2 份文字层含表格 + 2 份纯扫描件（其中 1 份含表格）。

内容取项目真实参数，标准答案可人工核对。
"""
import os

import fitz
from PIL import Image, ImageDraw, ImageFont

# 字体与输出目录都可覆盖，避免写死本机路径
FONT = os.environ.get("EVAL_PDF_FONT", r"C:/Windows/Fonts/simhei.ttf")
OUT = os.environ.get(
    "EVAL_PDF_DIR",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "eval_pdfs"),
)
A4 = fitz.paper_rect("a4")


def wrap(page, text, rect, size=10.5, leading=1.6):
    page.insert_textbox(rect, text, fontsize=size, fontname="hei", fontfile=FONT,
                        lineheight=leading, color=(0, 0, 0))


def table(page, x, y, col_widths, rows, size=9.5, row_h=24):
    width = sum(col_widths)
    for r, row in enumerate(rows):
        cy = y + r * row_h
        page.draw_rect(fitz.Rect(x, cy, x + width, cy + row_h), color=(0.25, 0.25, 0.25), width=0.7)
        cx = x
        for c, cell in enumerate(row):
            page.draw_line(fitz.Point(cx, cy), fitz.Point(cx, cy + row_h), color=(0.25, 0.25, 0.25), width=0.7)
            page.insert_textbox(
                fitz.Rect(cx + 4, cy + 4, cx + col_widths[c] - 4, cy + row_h - 2),
                str(cell), fontsize=size, fontname="hei", fontfile=FONT, color=(0, 0, 0),
            )
            cx += col_widths[c]
    page.draw_line(fitz.Point(x, y + len(rows) * row_h), fitz.Point(x + width, y + len(rows) * row_h),
                   color=(0.25, 0.25, 0.25), width=0.7)
    return y + len(rows) * row_h


def text_pdf(path, title, intro, header, rows, footer):
    with fitz.open() as doc:
        page = doc.new_page()
        wrap(page, title, fitz.Rect(48, 48, 547, 110), size=17)
        wrap(page, intro, fitz.Rect(48, 120, 547, 210), size=10.5)
        y = table(page, 48, 225, [150, 90, 250], [header] + rows)
        wrap(page, footer, fitz.Rect(48, y + 24, 547, y + 130), size=10.5)
        doc.save(path)


def scanned_pdf(path, pages):
    """pages: [(title, [lines], optional table rows)]，整页渲染成图片，无文字层。"""
    with fitz.open() as doc:
        for title, lines, rows in pages:
            img = Image.new("RGB", (1240, 1754), "white")
            draw = ImageDraw.Draw(img)
            f_title = ImageFont.truetype(FONT, 46)
            f_body = ImageFont.truetype(FONT, 32)
            draw.text((90, 90), title, font=f_title, fill="black")
            y = 190
            for line in lines:
                draw.text((90, y), line, font=f_body, fill="black")
                y += 56
            if rows:
                y += 24
                col_w = [300, 360, 400]
                row_h = 64
                for r, row in enumerate(rows):
                    cy = y + r * row_h
                    draw.rectangle([90, cy, 90 + sum(col_w), cy + row_h], outline="black", width=2)
                    cx = 90
                    for c, cell in enumerate(row):
                        draw.rectangle([cx, cy, cx + col_w[c], cy + row_h], outline="black", width=2)
                        draw.text((cx + 10, cy + 16), str(cell), font=f_body, fill="black")
                        cx += col_w[c]
            tmp = path + f".{len(doc)}.png"
            img.save(tmp)
            page = doc.new_page()
            page.insert_image(A4, filename=tmp)
            os.remove(tmp)
        doc.save(path)


os.makedirs(OUT, exist_ok=True)

text_pdf(
    os.path.join(OUT, "评测指标快照-2026Q4.pdf"),
    "评测指标快照（2026 年第四季度）",
    "本快照取自 2026-11-27 的一次全量运行，样本 50 条，裁判模型为 glm-5.3-flash。"
    "11-28 完成联网来源卡片与审批链路改造后未重跑，因此下表不能代表当前版本。",
    ["指标", "数值", "口径"],
    [
        ["recall@k", "0.94", "top-5，同名笔记按组命中"],
        ["faithfulness", "0.88", "GLM 裁判，仅统计裁判成功样本"],
        ["answer_relevancy", "0.91", "GLM 裁判"],
        ["context_recall", "0.86", "GLM 裁判"],
        ["P95 延迟", "12.4 秒", "单轮端到端"],
        ["单题 token", "3850", "含裁判"],
    ],
    "说明：0.0 是有效评分，不代表裁判失败；裁判失败时该题不计入均值。"
    "若某类样本少于 5 条，该类均值只作参考，不下结论。",
)

text_pdf(
    os.path.join(OUT, "检索与分块参数对照.pdf"),
    "检索与分块参数对照表",
    "下表是当前生产配置。改动其中任何一项都需要重建索引，否则新旧分块会在索引里叠加，"
    "表现为向量数只增不减。",
    ["参数", "取值", "说明"],
    [
        ["BM25_TOP_K", "20", "双路召回条数"],
        ["RERANK_TOP_N", "8", "重排后保留条数"],
        ["BM25_WEIGHT", "0.6", "关键词路融合权重"],
        ["CHUNK_SIZE", "800", "目标块长（字）"],
        ["OVERLAP_RATIO", "0.15", "相邻块重叠比例"],
        ["向量维度", "1024", "qwen3.7-text-embedding"],
    ],
    "注意：OVERLAP_RATIO 曾设成 0.5，导致同一段落被切成大量重复小块，"
    "块数从 23 膨胀到 366；改回 0.15 后恢复。",
)

scanned_pdf(
    os.path.join(OUT, "扫描件-工具权限变更记录.pdf"),
    [
        (
            "工具权限变更记录（第 1 页）",
            [
                "2026-08-28：引入 note_write 审批链路，create_note 必须",
                "          经人工确认后才落库，拒绝时不带 overrides。",
                "2026-11-28：web_fetch 收窄为仅 Agent 可用，不再暴露给 MCP；",
                "          原因是抓整页正文的对外分发面过大。",
                "",
                "以上变更均未提供一键回滚开关，回滚方式是回退代码。",
            ],
            None,
        ),
        (
            "工具权限变更记录（第 2 页）",
            [
                "2026-12-02：只读工具增加用户隔离，search_notes、get_note、",
                "          get_graph_neighbors 在缺少用户上下文时直接拒绝。",
                "同日：search_notes 的 top_k 上限设为 20，超出按 20 执行。",
                "",
                "背景：对抗摸底发现，以普通用户身份可以检索到其他账号",
                "的笔记标题，属越权读取。",
            ],
            None,
        ),
    ],
)

scanned_pdf(
    os.path.join(OUT, "扫描件-索引维护事故复盘.pdf"),
    [
        (
            "索引维护事故复盘",
            [
                "事故时间：2026-12-02 上午",
                "现象：运行中删除笔记后，重启发现向量数不降反升。",
                "根因：应用退出时 lifespan 用进程内存里的 FAISS 索引",
                "      整份覆盖磁盘文件，绕过进程的写盘会被冲掉。",
                "结论：删除、重建、清理孤儿一律先停后端再执行。",
            ],
            [
                ["时间", "现象", "处置"],
                ["11:40", "向量数 592 回升", "停后端重删"],
                ["11:55", "残留 9 个孤儿块", "按前缀清理"],
                ["12:10", "重启核对 584", "确认一致"],
            ],
        ),
    ],
)

for name in sorted(os.listdir(OUT)):
    path = os.path.join(OUT, name)
    with fitz.open(path) as doc:
        pages = len(doc)
        chars = sum(len(p.get_text("text").strip()) for p in doc)
    print(f"{name}  pages={pages}  文字层字数={chars}")
