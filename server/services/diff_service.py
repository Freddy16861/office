"""
Document Diff Service
双文档内容比对：支持 PDF / Word / Excel / PPT / 文本，输出带增删改高亮的并排对比报告与差异统计
"""

import difflib
import html
import os
import re
from typing import Dict, Any, Optional

from server.services.text_extract import extract_lines

_MARK = re.compile(r"^\[[^\]]{1,20}\]\s*")


def _strip(lines):
    # 去掉“[第3页]”等定位前缀再比较，避免内容跨页移动被误判为修改
    return [_MARK.sub("", ln).strip() for ln in lines]


class DiffService:
    @staticmethod
    def compare_documents(path1: str, path2: str, output_html_path: str,
                          name1: Optional[str] = None, name2: Optional[str] = None) -> Dict[str, Any]:
        """比较两份文档的文字差异，生成并排对比的 HTML 报告"""
        if not os.path.exists(path1) or not os.path.exists(path2):
            raise FileNotFoundError("参与比对的文件不存在")

        lines1 = _strip(extract_lines(path1))
        lines2 = _strip(extract_lines(path2))
        name1 = name1 or os.path.basename(path1)
        name2 = name2 or os.path.basename(path2)

        added = removed = changed = 0
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, lines1, lines2, autojunk=False).get_opcodes():
            if tag == "insert":
                added += j2 - j1
            elif tag == "delete":
                removed += i2 - i1
            elif tag == "replace":
                changed += max(i2 - i1, j2 - j1)

        table = difflib.HtmlDiff(wrapcolumn=70).make_table(
            lines1, lines2, fromdesc=html.escape(name1), todesc=html.escape(name2), context=True, numlines=2
        )
        identical = added == removed == changed == 0
        summary = "两份文档内容一致，没有发现差异。" if identical else \
            f"新增 {added} 行 · 删除 {removed} 行 · 修改 {changed} 行"

        page = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>文档比对报告</title>
<style>
:root{{--bg:#f5f5f0;--surface:#fff;--text:#202a27;--muted:#707a74;--line:#dfe5de;--accent:#206747;
--add:#e5f3ec;--add-t:#218264;--chg:#fdf2d8;--chg-t:#916114;--sub:#fde7e1;--sub-t:#a33131}}
@media (prefers-color-scheme:dark){{:root{{--bg:#111816;--surface:#1a2420;--text:#e9eee8;--muted:#a2b2a5;--line:#34423a;
--accent:#9ad7ad;--add:#1f3a2e;--add-t:#7fe0b0;--chg:#3a3118;--chg-t:#f0c674;--sub:#3d2220;--sub-t:#ffb4ab}}}}
body{{font-family:Inter,"Microsoft YaHei","Noto Sans SC",sans-serif;background:var(--bg);color:var(--text);margin:0;padding:32px 24px}}
.head{{max-width:1200px;margin:0 auto 20px}}.eyebrow{{font-size:10px;letter-spacing:2.3px;color:var(--accent);font-weight:750}}
h1{{font-size:26px;margin:8px 0}}.sum{{color:var(--muted);font-size:13px}}
.legend span{{display:inline-block;margin-right:12px;font-size:12px;padding:2px 8px;border-radius:5px}}
.wrap{{max-width:1200px;margin:0 auto;background:var(--surface);border:1px solid var(--line);border-radius:14px;overflow:auto}}
table.diff{{border-collapse:collapse;width:100%;font-size:13px}}
.diff_header{{color:var(--muted);font-size:11px;padding:4px 8px;background:transparent}}
th.diff_next,td.diff_next{{display:none}}
td{{padding:4px 8px;vertical-align:top;border-bottom:1px solid var(--line)}}
th{{padding:10px 8px;text-align:left;border-bottom:1px solid var(--line)}}
.diff_add{{background:var(--add);color:var(--add-t)}}.diff_chg{{background:var(--chg);color:var(--chg-t)}}
.diff_sub{{background:var(--sub);color:var(--sub-t);text-decoration:line-through}}
</style></head><body>
<div class="head"><div class="eyebrow">DOCUMENT COMPARISON</div><h1>文档比对报告</h1>
<p class="sum">{html.escape(name1)} → {html.escape(name2)}　|　{summary}</p>
<p class="legend"><span class="diff_add">新增</span><span class="diff_chg">修改</span><span class="diff_sub">删除</span></p></div>
<div class="wrap">{table if not identical else '<p style="padding:24px">没有差异。</p>'}</div></body></html>"""

        os.makedirs(os.path.dirname(os.path.abspath(output_html_path)), exist_ok=True)
        with open(output_html_path, "w", encoding="utf-8") as f:
            f.write(page)

        return {
            "output_path": output_html_path,
            "doc1_lines": len(lines1),
            "doc2_lines": len(lines2),
            "added": added,
            "removed": removed,
            "changed": changed,
            "identical": identical,
        }

    @staticmethod
    def compare_pdfs(pdf1_path: str, pdf2_path: str, output_html_path: str) -> Dict[str, Any]:
        return DiffService.compare_documents(pdf1_path, pdf2_path, output_html_path)
