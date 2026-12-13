#!/usr/bin/env python3
"""
Unified zero-dependency local graphical preview & confirmation workbench.
Automatically adapts UI to the content medium:
- platform='wechat': Markdown Article -> WeChat mobile preview + 2.35:1 headline cover -> WeChat Draft Box
- platform='douyin': MP4 Video -> Dual horizontal + vertical cover preview -> Douyin CLI
- platform='x': Short post -> Editable preview -> X web composer
- platform='xiaohongshu': Image note -> Editable preview -> Creator Center
- platform='bilibili': Video and cover preview -> Bilibili Creator Center
- platform='zhihu': Markdown article -> Editable preview -> Zhihu article editor
"""

import argparse
import base64
import html
import json
import mimetypes
import os
import re
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path


WECHAT_THEME_DIR = Path(__file__).resolve().parents[2] / "sweety-markdown-to-html" / "themes"
if not WECHAT_THEME_DIR.is_dir():
    WECHAT_THEME_DIR = Path.home() / ".codex/skills/sweety-markdown-to-html/themes"


def video_byte_range(header: str, size: int) -> tuple:
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", header)
    if not match or not any(match.groups()):
        raise ValueError("Invalid byte range")
    first, last = match.groups()
    if first:
        start = int(first)
        end = min(int(last), size - 1) if last else size - 1
    else:
        start = max(size - int(last), 0)
        end = size - 1
    if start > end:
        raise ValueError("Unsatisfiable byte range")
    return start, end


def serve_preview_video(request: BaseHTTPRequestHandler, path: Path) -> None:
    try:
        source = path.open("rb")
    except OSError:
        request.send_error(404, "Video is unavailable")
        return

    with source:
        size = os.fstat(source.fileno()).st_size
        header = request.headers.get("Range")
        start, end = 0, size - 1
        if header is not None:
            try:
                start, end = video_byte_range(header, size)
            except ValueError:
                request.send_response(416)
                request.send_header("Content-Range", f"bytes */{size}")
                request.send_header("Content-Length", "0")
                request.end_headers()
                return

        length = end - start + 1
        request.send_response(206 if header is not None else 200)
        request.send_header("Content-Type", "video/mp4")
        request.send_header("Content-Length", str(length))
        request.send_header("Accept-Ranges", "bytes")
        request.send_header("Cache-Control", "no-store")
        request.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if header is not None:
            request.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        request.end_headers()
        if request.command == "HEAD":
            return

        source.seek(start)
        try:
            while length > 0:
                chunk = source.read(min(length, 256 * 1024))
                if not chunk:
                    break
                request.wfile.write(chunk)
                length -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass


def encode_image_to_data_uri(path: str) -> str:
    if not path or not os.path.exists(path):
        return ""
    mime, _ = mimetypes.guess_type(path)
    if not mime:
        mime = "image/jpeg"
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def render_note_images(image_paths: list) -> str:
    cards = []
    for index, path in enumerate(image_paths, start=1):
        mime = mimetypes.guess_type(path)[0]
        if mime not in {"image/jpeg", "image/png", "image/webp", "image/gif"}:
            raise ValueError(f"预览支持 JPG、PNG、WebP 和 GIF：{path}")
        if not Path(path).is_file():
            raise ValueError(f"找不到图片：{path}")
        uri = encode_image_to_data_uri(path)
        filename = html.escape(Path(path).name)
        caption = "首图" if index == 1 else f"第 {index} 张"
        cards.append(
            f'<figure><img src="{uri}" alt="{caption}，{filename}">'
            f'<figcaption>{caption} · {filename}</figcaption></figure>'
        )
    return "\n".join(cards)


def load_wechat_theme(theme_id: str) -> dict:
    if not theme_id:
        return {}
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", theme_id):
        raise ValueError(f"Invalid WeChat theme ID: {theme_id}")
    theme = WECHAT_THEME_DIR / f"{theme_id}.json"
    if not theme.is_file():
        raise ValueError(f"WeChat theme '{theme_id}' was not found in {WECHAT_THEME_DIR}")
    return json.loads(theme.read_text(encoding="utf-8"))["styles"]


def wechat_theme_css(styles: dict) -> dict:
    aliases = {
        "section": "wrapper", "figure": "img_wrapper", "span": "a",
        "ul": "list_wrapper", "li": "list_item_text",
    }
    by_tag = {**styles, **{tag: styles.get(key, {}) for tag, key in aliases.items()}}
    return {
        tag: "".join(f"{key.replace('_', '-')}:{value};" for key, value in rules.items())
        for tag, rules in by_tag.items()
    }


def apply_wechat_theme(rendered_html: str, styles: dict) -> str:
    css_by_tag = wechat_theme_css(styles)

    def merge_style(match: re.Match) -> str:
        opening, tag, current = match.groups()
        css = css_by_tag.get(tag, "")
        return f'{opening}{current}{html.escape(css, quote=True)}"'

    return re.sub(r'(<([a-z][a-z0-9]*)\b[^<>]*?\sstyle=")([^"]*)"', merge_style, rendered_html)


def render_wechat_theme_picker(selected_theme: str) -> str:
    options = ['<option value="">默认排版</option>']
    themes = {}
    for path in sorted(WECHAT_THEME_DIR.glob("*.json")):
        theme_id = path.stem
        theme = json.loads(path.read_text(encoding="utf-8"))
        name = html.escape(theme.get("name", theme_id))
        selected = " selected" if theme_id == selected_theme else ""
        options.append(f'<option value="{html.escape(theme_id)}"{selected}>{name}</option>')
        themes[theme_id] = wechat_theme_css(theme["styles"])

    theme_data = json.dumps(themes, ensure_ascii=False).replace("<", "\\u003c")
    return f"""
    <style>
      .wechat-theme-picker {{
        display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
        margin: 0 0 14px; font-size: 14px; font-weight: 600;
      }}
      .wechat-theme-picker select {{
        box-sizing: border-box; max-width: 100%; min-height: 36px; padding: 6px 12px;
        border: 1px solid #d9d4ca; border-radius: 8px;
        background: #fff; color: #1f2329; font: inherit; font-weight: 400;
      }}
      .wechat-theme-picker select:focus-visible {{ outline: 2px solid #2b6cb0; outline-offset: 2px; }}
    </style>
    <div class="wechat-theme-picker">
      <label for="wechatTheme">排版主题</label>
      <select id="wechatTheme">{''.join(options)}</select>
    </div>
    <script>
      document.addEventListener("DOMContentLoaded", () => {{
        const selector = document.getElementById("wechatTheme");
        const body = document.getElementById("wechatArticleBody");
        const themes = {theme_data};
        const elements = Array.from(body.querySelectorAll("[style]"), element =>
          [element, element.getAttribute("style")]
        );
        function applyTheme() {{
          const cssByTag = themes[selector.value] ?? {{}};
          for (const [element, baseStyle] of elements) {{
            element.setAttribute("style", baseStyle + (cssByTag[element.localName] ?? ""));
          }}
        }}
        selector.addEventListener("change", applyTheme);
        applyTheme();
      }});
    </script>
    """


def simple_md_to_wechat_html(
    md_text: str, base_dir: str = ".", inline_preview: bool = True, *, theme_styles=None,
    keep_links=False, restrict_local_images=False, image_hint="需在知乎上传",
) -> str:
    lines = md_text.splitlines()
    out = []
    in_code = False
    code_buf = []
    in_list = False
    image_pattern = r'!\[(?P<alt>[^\]]*)\]\((?P<src>[^)]+)\)'
    inline_pattern = re.compile(
        image_pattern
        + r'|\*\*(?P<strong>[^*]+)\*\*'
        + r'|`(?P<code>[^`]+)`'
        + r'|\[(?P<link>[^\]]+)\]\((?P<link_url>[^)]+)\)'
    )

    def format_inline_match(match: re.Match) -> str:
        if match.group("src") is not None:
            alt, src = match.group("alt"), match.group("src").strip()
            if inline_preview and not src.startswith(("http://", "https://", "data:")):
                abs_p = os.path.join(base_dir, src)
                if restrict_local_images:
                    image_path = Path(abs_p).resolve()
                    mime = mimetypes.guess_type(image_path.name)[0]
                    if (
                        not image_path.is_relative_to(Path(base_dir).resolve())
                        or mime not in {"image/jpeg", "image/png", "image/webp", "image/gif"}
                        or not image_path.is_file()
                    ):
                        return f'<span>{html.escape(alt or src)}（{html.escape(image_hint)}）</span>'
                uri = encode_image_to_data_uri(abs_p)
                if uri:
                    src = uri
            return (
                f'<figure style="margin:20px 0;text-align:center;">'
                f'<img src="{html.escape(src)}" alt="{html.escape(alt)}" '
                f'style="max-width:100%;border-radius:8px;border:1px solid #eae6df;" />'
                f'</figure>'
            )
        if match.group("strong") is not None:
            strong = html.escape(match.group("strong"))
            return f'<strong style="color:#111;font-weight:700;">{strong}</strong>'
        if match.group("code") is not None:
            code = html.escape(match.group("code"))
            return (
                f'<code style="background:#f3f1ec;padding:2px 6px;border-radius:4px;'
                f'font-size:13px;color:#c7254e;">{code}</code>'
            )
        link = html.escape(match.group("link"))
        url = match.group("link_url").strip()
        if keep_links and url.startswith(("http://", "https://")):
            return f'<a href="{html.escape(url)}" target="_blank" rel="noopener noreferrer">{link}</a>'
        return f'<span style="color:#2b6cb0;text-decoration:underline;">{link}</span>'

    def format_inline(text: str) -> str:
        parts = []
        previous_end = 0
        for match in inline_pattern.finditer(text):
            parts.append(html.escape(text[previous_end:match.start()]))
            parts.append(format_inline_match(match))
            previous_end = match.end()
        parts.append(html.escape(text[previous_end:]))
        return "".join(parts)

    for raw in lines:
        line = raw.rstrip()
        if line.startswith("```"):
            if in_list:
                out.append("</ul>")
                in_list = False
            if not in_code:
                in_code = True
                code_buf = []
            else:
                in_code = False
                code_html = html.escape("\n".join(code_buf))
                out.append(
                    f'<pre style="background:#f6f4ef;border:1px solid #e2dfd7;border-radius:8px;'
                    f'padding:14px;overflow-x:auto;font-size:13px;line-height:1.6;color:#1f2329;margin:16px 0;">'
                    f'<code>{code_html}</code></pre>'
                )
            continue

        if in_code:
            code_buf.append(raw)
            continue

        if not line.strip():
            if in_list:
                out.append("</ul>")
                in_list = False
            continue

        if line.startswith("# "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f'<h1 style="font-size:22px;font-weight:700;color:#111;margin:24px 0 12px;line-height:1.4;">{format_inline(line[2:].strip())}</h1>')
        elif line.startswith("## "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f'<h2 style="font-size:18px;font-weight:700;color:#111;margin:22px 0 10px;padding-left:10px;border-left:4px solid #111;line-height:1.4;">{format_inline(line[3:].strip())}</h2>')
        elif line.startswith("### "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f'<h3 style="font-size:16px;font-weight:700;color:#222;margin:18px 0 8px;">{format_inline(line[4:].strip())}</h3>')
        elif line.startswith("> "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(
                f'<blockquote style="margin:16px 0;padding:12px 16px;background:#faf8f5;'
                f'border-left:3px solid #999;color:#555;font-size:14px;line-height:1.75;">'
                f'{format_inline(line[2:].strip())}</blockquote>'
            )
        elif line.lstrip().startswith(("- ", "* ")):
            if not in_list:
                out.append('<ul style="margin:12px 0;padding-left:22px;color:#2c3035;font-size:15px;line-height:1.8;">')
                in_list = True
            item_txt = line.lstrip()[2:].strip()
            out.append(f'<li style="margin-bottom:6px;">{format_inline(item_txt)}</li>')
        elif line.strip() == "---":
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append('<hr style="border:none;border-top:1px solid #e5e2da;margin:24px 0;" />')
        else:
            if in_list:
                out.append("</ul>")
                in_list = False
            text = line.strip()
            formatted = format_inline(text)
            if re.fullmatch(image_pattern, text):
                out.append(formatted)
            else:
                out.append(f'<p style="margin:14px 0;font-size:15px;line-height:1.85;color:#2c3035;letter-spacing:0.3px;">{formatted}</p>')

    if in_list:
        out.append("</ul>")

    rendered = (
        '<section style="font-family:-apple-system,BlinkMacSystemFont,PingFang SC,Hiragino Sans GB,Microsoft YaHei,sans-serif;'
        'padding:8px 4px;color:#2c3035;">'
        + "\n".join(out)
        + "</section>"
    )
    return apply_wechat_theme(rendered, theme_styles) if theme_styles else rendered


def render_zhihu_article(markdown: str, base_dir: str) -> str:
    return simple_md_to_wechat_html(markdown, base_dir=base_dir, keep_links=True, restrict_local_images=True)


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>发稿台</title>
  <style>
    :root {
      --bg: #f6f4ef;
      --card: #ffffff;
      --text: #1f2329;
      --muted: #646a73;
      --border: #e2dfd7;
      --accent: #111111;
      --douyin: #fe2c55;
      --wechat: #07c160;
      --draft: #2b6cb0;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
      background: var(--bg);
      color: var(--text);
      display: flex;
      justify-content: center;
      padding: 24px 16px;
    }
    .container {
      width: 100%;
      max-width: 1180px;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      box-shadow: 0 10px 30px rgba(0,0,0,0.05);
      overflow: hidden;
    }
    .header {
      padding: 16px 24px;
      border-bottom: 1px solid var(--border);
      display: flex;
      justify-content: space-between;
      align-items: center;
      background: #fcfbf8;
      flex-wrap: wrap;
      gap: 12px;
    }
    .header h1 { margin: 0; font-size: 18px; font-weight: 700; }
    .mode-badge {
      padding: 5px 14px;
      border-radius: 999px;
      font-size: 13px;
      font-weight: 700;
    }
    .badge-wechat { background: #edfdf3; color: #059649; border: 1px solid #a7f3d0; }
    .badge-douyin { background: #fff5f7; color: #fe2c55; border: 1px solid #fecdd3; }
    .grid {
      display: grid;
      grid-template-columns: 1.3fr 1fr;
      gap: 24px;
      padding: 24px;
    }
    @media (max-width: 920px) { .grid { grid-template-columns: 1fr; } }
    .left-panel {
      background: #faf8f5;
      border: 1px dashed #d5d0c5;
      border-radius: 12px;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 14px;
    }
    .dual-covers {
      display: grid;
      grid-template-columns: 1.2fr 0.85fr;
      gap: 14px;
      align-items: start;
    }
    .single-cover { display: block; }
    .cover-card {
      background: #fff;
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 10px;
    }
    .cover-card-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 8px;
      font-size: 12px;
      font-weight: 700;
    }
    .ratio-tag {
      font-size: 11px;
      padding: 2px 7px;
      border-radius: 4px;
      background: #f2f0ea;
      color: var(--muted);
    }
    .cover-wrapper {
      position: relative;
      width: 100%;
      border-radius: 6px;
      overflow: hidden;
      background: #eae6df;
      display: flex;
      align-items: center;
      justify-content: center;
      min-height: 150px;
    }
    .cover-wrapper img { width: 100%; height: auto; display: block; }
    .article-preview-phone {
      background: #fff;
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 20px;
      max-height: 430px;
      overflow-y: auto;
    }
    .meta-file {
      width: 100%;
      font-size: 12px;
      color: var(--muted);
      background: #fff;
      padding: 10px 12px;
      border-radius: 8px;
      border: 1px solid var(--border);
      word-break: break-all;
      line-height: 1.6;
    }
    .field { margin-bottom: 14px; }
    .field label { display: block; font-size: 13px; font-weight: 600; margin-bottom: 6px; }
    input[type="text"], textarea {
      width: 100%;
      padding: 10px 12px;
      border: 1px solid var(--border);
      border-radius: 8px;
      font-size: 14px;
      font-family: inherit;
      background: #fff;
    }
    textarea { resize: vertical; min-height: 84px; }
    .mode-switch { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
    .mode-option {
      border: 1.5px solid var(--border);
      border-radius: 10px;
      padding: 10px 12px;
      cursor: pointer;
    }
    .mode-option.selected-draft { border-color: var(--draft); background: #ebf8ff; }
    .mode-option.selected-publish { border-color: var(--douyin); background: #fff5f7; }
    .mode-title { font-weight: 700; font-size: 13px; }
    .mode-desc { font-size: 12px; color: var(--muted); margin-top: 2px; }
    .actions {
      padding: 16px 24px;
      border-top: 1px solid var(--border);
      background: #fcfbf8;
      display: flex;
      justify-content: flex-end;
      gap: 12px;
      flex-wrap: wrap;
    }
    .action-btn {
      padding: 10px 20px;
      border-radius: 8px;
      font-size: 14px;
      font-weight: 600;
      cursor: pointer;
      border: none;
    }
    .btn-cancel { background: #eceae4; color: var(--text); }
    .btn-submit { background: var(--accent); color: #fff; }
    .actions a { text-decoration: none; }
    .draft-preview { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.6; }
    .draft-help { color: var(--muted); line-height: 1.5; font-size: 14px; }
    .badge-xiaohongshu { background: #fff0f3; color: #a21d3d; border: 1px solid #f0b8c6; }
    .badge-bilibili { background: #edf8fc; color: #12607b; border: 1px solid #b5dce9; }
    .badge-zhihu { background: #edf4ff; color: #174faa; border: 1px solid #b9d0f5; }
    .zhihu-editor { min-height: 240px; }
    #zhihuPreviewTitle { margin-top: 0; }
    #zhihuPreview { overflow-wrap: anywhere; }
    #zhihuPreviewBody img { height: auto; }
    .video-preview {
      display: block; width: 100%; max-height: 420px; border-radius: 8px; background: #17191f;
    }
    .note-preview h2 { margin: 0 0 8px; font-size: 19px; overflow-wrap: anywhere; }
    .note-gallery {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(130px, 100%), 1fr));
      gap: 12px;
      margin-bottom: 14px;
    }
    .note-gallery figure { min-width: 0; margin: 0; }
    .note-gallery img {
      display: block;
      width: 100%;
      aspect-ratio: 3 / 4;
      object-fit: contain;
      background: #f1ede6;
      border-radius: 8px;
    }
    .note-gallery figcaption { margin-top: 5px; color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
    .status-banner {
      display: none;
      padding: 24px;
      text-align: center;
      font-weight: 600;
      color: #166534;
      background: #dcfce7;
    }
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>发稿台</h1>
      <span id="platformBadge" class="mode-badge"></span>
    </div>

    <div id="statusBanner" class="status-banner">
      ✅ 已确认并回传给 AI Agent！你可以关闭此页面返回终端/对话框查看执行进度。
    </div>

    <div class="grid" id="mainGrid">
      <div class="left-panel">
        __VIDEO_PREVIEW_HTML__
        <p id="xDraftPreview" class="draft-preview" aria-label="推文预览" hidden></p>
        <section id="notePreview" class="note-preview" aria-label="小红书笔记预览" hidden>
          <div class="note-gallery" aria-label="配图顺序">__NOTE_IMAGES_HTML__</div>
          <h2 id="notePreviewTitle"></h2>
          <p class="draft-preview" id="notePreviewBody"></p>
        </section>
        <div id="coverGrid" class="dual-covers">
          <div class="cover-card">
            <div class="cover-card-header">
              <span id="coverHTitle">📺 横屏封面</span>
              <span id="coverHRatio" class="ratio-tag">16:9 / 4:3</span>
            </div>
            <div class="cover-wrapper">__COVER_H_HTML__</div>
          </div>

          <div class="cover-card" id="coverVCard">
            <div class="cover-card-header">
              <span>📱 竖屏封面（个人主页）</span>
              <span class="ratio-tag">3:4</span>
            </div>
            <div class="cover-wrapper">__COVER_V_HTML__</div>
          </div>
        </div>

        <div id="articleView" style="display:none;">
          __WECHAT_THEME_PICKER__
          <div class="article-preview-phone">
            <h2 id="previewArticleTitle" style="margin-top:0;font-size:20px;">__TITLE__</h2>
            <div style="font-size:12px;color:#888;margin-bottom:16px;">作者：__AUTHOR__ · 微信公众号草稿预览</div>
            <div id="wechatArticleBody">__ARTICLE_HTML__</div>
          </div>
        </div>
        <article id="zhihuPreview" class="article-preview-phone" aria-label="知乎文章预览" hidden>
          <h2 id="zhihuPreviewTitle"></h2>
          <div id="zhihuPreviewBody">__ZHIHU_ARTICLE_HTML__</div>
        </article>

        <div id="fileMeta" class="meta-file">__FILE_META_HTML__</div>
      </div>

      <div>
        <div class="field" id="titleField">
          <label id="titleLabel" for="titleInput">标题（建议带“分享”前缀）</label>
          <input type="text" id="titleInput" value="__TITLE__" oninput="document.getElementById('previewArticleTitle').textContent=this.value" />
        </div>

        <div class="field" id="authorField">
          <label>作者名称（微信公众号显示）</label>
          <input type="text" id="authorInput" value="__AUTHOR__" />
        </div>

        <div class="field">
          <label id="descLabel" for="descInput">描述 / 摘要</label>
          <textarea id="descInput">__DESC__</textarea>
          <p id="xDraftHelp" class="draft-help" hidden>在 X 编辑器核对文案后，点左上角的 ×，再点「保存」。配图可在 X 编辑器里添加。</p>
          <p id="noteHelp" class="draft-help" hidden>复制文案后打开创作平台，按预览顺序上传图片，粘贴标题和正文。</p>
          <p id="bilibiliHelp" class="draft-help" hidden>在 B 站投稿页上传视频和封面，填写文案，选择分区、标签和创作声明。</p>
          <p id="zhihuHelp" class="draft-help" hidden>复制 Markdown 后粘贴到知乎正文，按编辑器提示解析。封面和本地配图可在知乎上传。</p>
          <button type="button" class="action-btn btn-cancel" id="refreshZhihu" hidden>更新排版预览</button>
          <p id="draftStatus" class="draft-help" role="status" hidden></p>
        </div>

        <div class="field" id="tagsField">
          <label id="tagsLabel" for="tagsInput">抖音话题标签（空格分隔）</label>
          <input type="text" id="tagsInput" value="__TAGS__" />
        </div>

        <div class="field" id="douyinModeField">
          <label>抖音投递模式</label>
          <div class="mode-switch">
            <div id="optDraft" class="mode-option" onclick="selectMode('draft')">
              <div class="mode-title">📥 存草稿箱 / 仅自己可见</div>
              <div class="mode-desc">适合测试与手机端二次检查</div>
            </div>
            <div id="optPublish" class="mode-option" onclick="selectMode('publish')">
              <div class="mode-title">🚀 立即公开发布</div>
              <div class="mode-desc">预览满意后直接调用抖音 CLI 投稿</div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="actions" id="actionBar">
      <button class="action-btn btn-cancel" id="cancelBtn" onclick="submitDecision(false)">取消</button>
      <button class="action-btn btn-submit" id="submitBtn" onclick="submitDecision(true)">确认并执行</button>
      <button class="action-btn btn-cancel" id="copyXDraft" hidden>复制文案</button>
      <a class="action-btn btn-submit" id="openXDraft" target="_blank" rel="noopener noreferrer" hidden>带文案打开 X</a>
      <button class="action-btn btn-cancel" id="copyNoteTitle" hidden>复制标题</button>
      <button class="action-btn btn-cancel" id="copyNoteBody" hidden>复制正文</button>
      <a class="action-btn btn-submit" id="openNote" href="https://creator.xiaohongshu.com/" target="_blank" rel="noopener noreferrer" hidden>打开小红书创作平台</a>
      <button class="action-btn btn-cancel" id="copyBilibiliTags" hidden>复制标签</button>
      <a class="action-btn btn-submit" id="openBilibili" href="https://member.bilibili.com/platform/upload/video/frame" target="_blank" rel="noopener noreferrer" hidden>打开 B 站视频投稿</a>
      <a class="action-btn btn-submit" id="openZhihu" href="https://zhuanlan.zhihu.com/write" target="_blank" rel="noopener noreferrer" hidden>打开知乎写文章</a>
    </div>
  </div>

  <script>
    const currentPlatform = "__PLATFORM__";
    let currentMode = "__MODE__";
    const assetPaths = __ASSET_PATHS__;
    const usesWebComposer = ["x", "xiaohongshu", "bilibili", "zhihu"].includes(currentPlatform);

    function initUI() {
      const badge = document.getElementById("platformBadge");
      if (currentPlatform === "wechat") {
        badge.className = "mode-badge badge-wechat";
        badge.textContent = "💬 微信公众号文章 ➔ 草稿箱";
        document.getElementById("coverHTitle").textContent = "🖼️ 公众号文章头条封面";
        document.getElementById("coverHRatio").textContent = "2.35:1";
        document.getElementById("coverVCard").style.display = "none";
        document.getElementById("coverGrid").className = "single-cover";
        document.getElementById("articleView").style.display = "block";
        document.getElementById("tagsField").style.display = "none";
        document.getElementById("douyinModeField").style.display = "none";
        document.getElementById("descLabel").textContent = "文章摘要（选填，留空自动提取正文前54字）";
        document.getElementById("submitBtn").textContent = "预览满意，推送到微信公众号草稿箱";
      } else if (currentPlatform === "douyin") {
        badge.className = "mode-badge badge-douyin";
        badge.textContent = "🎵 抖音视频 ➔ 双封面发布台";
        document.getElementById("authorField").style.display = "none";
        document.getElementById("descLabel").textContent = "视频描述正文";
        selectMode(currentMode);
      } else {
        for (const id of ["authorField", "douyinModeField", "submitBtn"]) {
          document.getElementById(id).hidden = true;
        }
        if (currentPlatform === "bilibili") {
          badge.classList.add("badge-bilibili");
          badge.textContent = "B 站视频投稿预览";
          initBilibiliDraft();
        } else if (currentPlatform === "zhihu") {
          badge.classList.add("badge-zhihu");
          badge.textContent = "知乎文章备稿";
          initZhihuDraft();
        } else if (currentPlatform === "x") {
          badge.textContent = "X（推特）草稿";
          initXDraft();
        } else {
          badge.classList.add("badge-xiaohongshu");
          badge.textContent = "小红书图文备稿";
          initNoteDraft();
        }
        if (currentPlatform !== "bilibili") document.getElementById("tagsField").hidden = true;
        if (["x", "xiaohongshu"].includes(currentPlatform)) document.getElementById("coverGrid").style.display = "none";
      }
    }

    function bindDraftCopy(button, input, label, readText = () => input.value.trim()) {
      const status = document.getElementById("draftStatus");
      button.hidden = false;
      function updateCopyButton() {
        button.disabled = !input.value.trim();
        status.hidden = true;
      }
      input.addEventListener("input", updateCopyButton);
      updateCopyButton();
      button.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(readText());
          status.textContent = `已复制${label}。`;
        } catch {
          input.focus();
          input.select();
          status.textContent = `已选中${label}，请使用浏览器的复制快捷键。`;
        }
        status.hidden = false;
      });
    }

    function bindComposerLink(link) {
      const cancel = document.getElementById("cancelBtn");
      let submitted = false;
      link.addEventListener("click", () => {
        if (submitted) return;
        submitted = true;
        cancel.disabled = true;
        submitDecision(true).catch(() => {
          submitted = false;
          cancel.disabled = false;
          const status = document.getElementById("draftStatus");
          status.textContent = "工作台未能记录这次确认，仍可复制文案。";
          status.hidden = false;
        });
      });
    }

    function initXDraft() {
      const input = document.getElementById("descInput");
      const preview = document.getElementById("xDraftPreview");
      const open = document.getElementById("openXDraft");
      const copy = document.getElementById("copyXDraft");
      document.getElementById("titleField").hidden = true;
      document.getElementById("fileMeta").hidden = true;
      document.getElementById("descLabel").textContent = "推文正文";
      document.getElementById("xDraftHelp").hidden = false;
      preview.hidden = false;

      function updatePreview() {
        const text = input.value.trim();
        preview.textContent = text || "输入文案后，这里会显示预览。";
        open.hidden = !text;
        const url = new URL("https://x.com/intent/tweet");
        url.searchParams.set("text", text);
        open.href = url.href;
      }

      input.addEventListener("input", updatePreview);
      bindDraftCopy(copy, input, "文案");
      bindComposerLink(open);
      updatePreview();
    }

    function initNoteDraft() {
      const title = document.getElementById("titleInput");
      const body = document.getElementById("descInput");
      const copyTitle = document.getElementById("copyNoteTitle");
      const copyBody = document.getElementById("copyNoteBody");
      const open = document.getElementById("openNote");
      document.getElementById("titleLabel").textContent = "笔记标题";
      document.getElementById("descLabel").textContent = "笔记正文";
      document.getElementById("noteHelp").hidden = false;
      document.getElementById("notePreview").hidden = false;
      document.getElementById("fileMeta").hidden = !assetPaths.image_paths.length;
      open.hidden = false;

      function updatePreview() {
        const headline = title.value.trim();
        const text = body.value.trim();
        document.getElementById("notePreviewTitle").textContent = headline || "笔记标题";
        document.getElementById("notePreviewBody").textContent = text || "输入正文后，这里会显示预览。";
      }

      title.addEventListener("input", updatePreview);
      body.addEventListener("input", updatePreview);
      bindDraftCopy(copyTitle, title, "标题");
      bindDraftCopy(copyBody, body, "正文");
      bindComposerLink(open);
      updatePreview();
    }

    function showSingleCover() {
      const cover = document.getElementById("coverGrid");
      cover.className = "single-cover";
      if (!assetPaths.cover_horizontal_path) cover.style.display = "none";
      document.getElementById("coverVCard").style.display = "none";
      document.getElementById("coverHRatio").hidden = true;
    }

    function initBilibiliDraft() {
      showSingleCover();
      document.getElementById("coverHTitle").textContent = "视频封面";
      document.getElementById("titleLabel").textContent = "视频标题";
      document.getElementById("descLabel").textContent = "视频简介";
      document.getElementById("tagsLabel").textContent = "视频标签";
      document.getElementById("bilibiliHelp").hidden = false;
      bindDraftCopy(document.getElementById("copyNoteTitle"), document.getElementById("titleInput"), "标题");
      const copyDesc = document.getElementById("copyNoteBody");
      copyDesc.textContent = "复制简介";
      bindDraftCopy(copyDesc, document.getElementById("descInput"), "简介");
      bindDraftCopy(document.getElementById("copyBilibiliTags"), document.getElementById("tagsInput"), "标签");
      const open = document.getElementById("openBilibili");
      open.hidden = false;
      bindComposerLink(open);
    }

    function initZhihuDraft() {
      showSingleCover();
      document.getElementById("coverHTitle").textContent = "文章封面";
      document.getElementById("titleLabel").textContent = "文章标题";
      document.getElementById("descLabel").textContent = "正文（Markdown）";
      document.getElementById("zhihuHelp").hidden = false;
      document.getElementById("zhihuPreview").hidden = false;
      document.getElementById("fileMeta").hidden = !(assetPaths.markdown_path || assetPaths.cover_horizontal_path);
      const title = document.getElementById("titleInput");
      const body = document.getElementById("descInput");
      const heading = document.getElementById("zhihuPreviewTitle");
      const preview = document.getElementById("zhihuPreviewBody");
      const refresh = document.getElementById("refreshZhihu");
      const status = document.getElementById("draftStatus");
      let renderedBody = body.value;
      let refreshing = false;
      body.classList.add("zhihu-editor");

      function updateHeading() {
        heading.textContent = title.value.trim() || "文章标题";
      }
      title.addEventListener("input", updateHeading);
      updateHeading();
      bindDraftCopy(document.getElementById("copyNoteTitle"), title, "标题");
      const copy = document.getElementById("copyNoteBody");
      copy.textContent = "复制 Markdown";
      bindDraftCopy(copy, body, "Markdown", () => body.value);
      const open = document.getElementById("openZhihu");
      open.hidden = false;
      bindComposerLink(open);

      refresh.hidden = false;
      refresh.disabled = true;
      function updateRefresh() {
        refresh.disabled = refreshing || body.value === renderedBody;
      }
      body.addEventListener("input", updateRefresh);
      refresh.addEventListener("click", async () => {
        const markdown = body.value;
        refreshing = true;
        updateRefresh();
        try {
          const response = await fetch("/preview/zhihu", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(markdown)
          });
          if (!response.ok) throw new Error("无法更新排版");
          preview.innerHTML = await response.text();
          renderedBody = markdown;
          status.hidden = true;
        } catch {
          status.textContent = "排版预览暂时无法更新，仍可复制当前 Markdown。";
          status.hidden = false;
        } finally {
          refreshing = false;
          updateRefresh();
        }
      });
    }

    function selectMode(mode) {
      currentMode = mode;
      document.getElementById("optDraft").className = "mode-option" + (mode === "draft" ? " selected-draft" : "");
      document.getElementById("optPublish").className = "mode-option" + (mode === "publish" ? " selected-publish" : "");
      if (currentPlatform === "douyin") {
        document.getElementById("submitBtn").textContent =
          mode === "draft" ? "预览满意，确认存入抖音草稿箱" : "预览满意，确认立即发布到抖音";
      }
    }

    initUI();

    async function submitDecision(confirmed) {
      const draftBody = document.getElementById("descInput").value;
      const payload = {
        confirmed: confirmed,
        platform: currentPlatform,
        mode: currentPlatform === "douyin" ? currentMode : "draft",
        title: document.getElementById("titleInput").value.trim(),
        author: document.getElementById("authorInput").value.trim(),
        description: currentPlatform === "zhihu" ? draftBody : draftBody.trim(),
        tags: document.getElementById("tagsInput").value.trim(),
        ...assetPaths
      };
      const theme = document.getElementById("wechatTheme");
      if (theme?.value) payload.wechat_theme = theme.value;
      const response = await fetch("/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      if (usesWebComposer && confirmed) {
        if (!response.ok) throw new Error("无法保存工作台确认");
        document.getElementById("cancelBtn").hidden = true;
        return;
      }
      document.getElementById("mainGrid").style.display = "none";
      document.getElementById("actionBar").style.display = "none";
      const banner = document.getElementById("statusBanner");
      banner.style.display = "block";
      if (!confirmed) {
        banner.style.background = "#fee2e2";
        banner.style.color = "#991b1b";
        banner.textContent = "已取消本次操作，你可以关闭此页面。";
      }
    }
  </script>
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description="Medium-aware Creator Publishing Workbench")
    parser.add_argument("--platform", choices=["multi", "douyin", "wechat", "x", "xiaohongshu", "bilibili", "zhihu"], default="wechat", help="目标平台")
    parser.add_argument("--video", default="", help="视频路径（抖音或哔哩哔哩）")
    parser.add_argument("--markdown", default="", help="Markdown 文章路径（微信或知乎）")
    parser.add_argument("--wechat-theme", default="", help="Theme ID from the installed Sweety theme library")
    parser.add_argument("--cover-h", "--cover", dest="cover_h", default="", help="Horizontal/Headline cover path")
    parser.add_argument("--cover-v", default="", help="Vertical cover path (for Douyin)")
    parser.add_argument("--image", action="append", default=[], help="小红书图片路径，可按图片顺序重复传入")
    parser.add_argument("--title", help="标题")
    parser.add_argument("--author", default="", help="公众号作者名")
    parser.add_argument("--desc", default="", help="描述、摘要或社交帖正文")
    parser.add_argument("--tags", help="视频标签")
    parser.add_argument("--mode", choices=["draft", "publish"], default="draft", help="Default mode")
    parser.add_argument("--output", default="confirmed_payload.json", help="Output JSON path")
    parser.add_argument("--port", type=int, default=0, help="Port to bind")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    parser.add_argument("--cards", action="store_true", help="图文卡片模式，重复 --image 添加图片")
    parser.add_argument("--platforms", help="多选平台，英文逗号分隔")
    parser.add_argument("--variants", help="各平台的初始文案 JSON")
    parser.add_argument("--resume", help="恢复多平台备稿 JSON")
    args = parser.parse_args()
    if args.cards or args.platform == "multi" or args.platforms or args.resume or args.variants:
        from multi import run
        try:
            return run(args)
        except (ValueError, OSError, KeyError) as error:
            parser.error(str(error))
    if args.platform == "x" and args.mode != "draft":
        parser.error("X 仅支持草稿模式")
    if args.platform == "xiaohongshu" and args.mode != "draft":
        parser.error("小红书仅支持网页备稿")
    if args.platform == "bilibili" and args.mode != "draft":
        parser.error("哔哩哔哩通过网页确认投稿，请使用默认模式")
    if args.platform == "zhihu" and args.mode != "draft":
        parser.error("知乎通过网页确认发布，请使用默认模式")
    if args.platform == "zhihu" and args.cover_h:
        cover = Path(args.cover_h).resolve()
        if not cover.is_file() or cover.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
            parser.error("请用 --cover-h 提供 JPG 或 PNG 文章封面")
        args.cover_h = str(cover)
    if args.image and args.platform != "xiaohongshu":
        parser.error("--image 用于小红书图文备稿")
    if args.title is None:
        args.title = "" if args.platform in {"xiaohongshu", "bilibili", "zhihu"} else "分享：用 AI 搭建我的自动化创作发布流"
    if args.tags is None:
        args.tags = "" if args.platform in {"bilibili", "zhihu"} else "#AI工具 #效率神器 #自媒体干货"
    if args.wechat_theme and args.platform != "wechat":
        parser.error("--wechat-theme is only available for the wechat platform")
    video_preview_html = ""
    video_path = None
    video_url_path = ""
    try:
        if args.platform == "bilibili":
            video_path = Path(args.video).resolve()
            if video_path.suffix.lower() != ".mp4" or not video_path.is_file() or not video_path.stat().st_size:
                raise ValueError("请用 --video 提供可预览的 MP4 视频")
            args.video = str(video_path)
            if args.cover_h:
                cover = Path(args.cover_h)
                if not cover.is_file() or cover.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
                    raise ValueError("请用 --cover-h 提供 JPG 或 PNG 封面")
                args.cover_h = os.path.abspath(args.cover_h)
            video_url_path = f"/preview-video/{secrets.token_urlsafe(16)}"
            video_preview_html = (
                f'<video class="video-preview" aria-label="视频预览" src="{video_url_path}" '
                'controls playsinline preload="metadata"></video>'
            )
        if args.wechat_theme:
            load_wechat_theme(args.wechat_theme)
        theme_picker = render_wechat_theme_picker(args.wechat_theme) if args.platform == "wechat" else ""
        note_images = render_note_images(args.image)
    except (ValueError, OSError, KeyError) as error:
        parser.error(str(error))

    uri_h = encode_image_to_data_uri(args.cover_h)
    cover_h_html = (
        f'<img src="{uri_h}" alt="Headline/Horizontal Cover" />'
        if uri_h
        else '<div style="padding:32px;color:#646a73;font-size:12px;text-align:center;">暂无封面图<br/>(--cover-h)</div>'
    )

    uri_v = encode_image_to_data_uri(args.cover_v)
    cover_v_html = (
        f'<img src="{uri_v}" alt="Vertical Cover" />'
        if uri_v
        else '<div style="padding:32px;color:#646a73;font-size:12px;text-align:center;">暂无竖屏封面图<br/>(--cover-v)</div>'
    )

    article_html = '<p style="color:#888;">未传入 Markdown 文章文件（可通过 --markdown 指定）。</p>'
    zhihu_article_html = ""
    zhihu_base_dir = "."
    if args.platform == "zhihu":
        try:
            if args.markdown:
                source = Path(args.markdown).resolve()
                args.desc = source.read_text(encoding="utf-8-sig")
                args.markdown = str(source)
                zhihu_base_dir = str(source.parent)
            zhihu_article_html = render_zhihu_article(args.desc, zhihu_base_dir)
        except (OSError, UnicodeError) as error:
            parser.error(f"无法读取知乎文章：{error}")
    elif args.markdown and os.path.exists(args.markdown):
        with open(args.markdown, "r", encoding="utf-8") as f:
            md_raw = f.read()
        article_html = simple_md_to_wechat_html(
            md_raw, base_dir=os.path.dirname(os.path.abspath(args.markdown)),
            inline_preview=True,
        )

    asset_paths = {
        "video_path": args.video,
        "markdown_path": args.markdown,
        "cover_horizontal_path": args.cover_h,
        "cover_vertical_path": args.cover_v,
    }
    if args.platform == "wechat":
        file_fields = (("Markdown 文章", args.markdown), ("头条封面图", args.cover_h))
    elif args.platform == "douyin":
        file_fields = (("视频文件", args.video), ("横屏封面", args.cover_h), ("竖屏封面", args.cover_v))
    elif args.platform == "xiaohongshu":
        asset_paths["image_paths"] = [os.path.abspath(path) for path in args.image]
        file_fields = (
            (f"第 {index} 张", path)
            for index, path in enumerate(asset_paths["image_paths"], start=1)
        )
    elif args.platform == "bilibili":
        file_fields = (("视频文件", args.video),)
        if args.cover_h:
            file_fields += (("视频封面", args.cover_h),)
    elif args.platform == "zhihu":
        file_fields = tuple(
            (label, path)
            for label, path in (("Markdown 文章", args.markdown), ("文章封面", args.cover_h))
            if path
        )
    else:
        file_fields = ()
    values = {
        "__COVER_H_HTML__": cover_h_html,
        "__COVER_V_HTML__": cover_v_html,
        "__ARTICLE_HTML__": article_html,
        "__ZHIHU_ARTICLE_HTML__": zhihu_article_html,
        "__NOTE_IMAGES_HTML__": note_images,
        "__VIDEO_PREVIEW_HTML__": video_preview_html,
        "__WECHAT_THEME_PICKER__": theme_picker,
        "__FILE_META_HTML__": "<br/>".join(
            f"<strong>{label}：</strong>{html.escape(path or '未指定')}"
            for label, path in file_fields
        ),
        "__ASSET_PATHS__": json.dumps(asset_paths).replace("<", "\\u003c"),
        "__TITLE__": html.escape(args.title),
        "__AUTHOR__": html.escape(args.author),
        "__DESC__": ("\n" if args.platform == "zhihu" else "") + html.escape(args.desc),
        "__TAGS__": html.escape(args.tags),
        "__PLATFORM__": args.platform,
        "__MODE__": args.mode,
    }
    rendered_html = re.sub(r"__[A-Z_]+__", lambda match: values[match[0]], HTML_TEMPLATE)

    result_holder = {}
    done_event = threading.Event()
    decision_lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if video_path is not None and self.path == video_url_path:
                serve_preview_video(self, video_path)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(rendered_html.encode("utf-8"))

        def do_HEAD(self):
            if video_path is not None and self.path == video_url_path:
                serve_preview_video(self, video_path)
            else:
                self.send_error(404)

        def do_POST(self):
            if self.path == "/preview/zhihu" and args.platform == "zhihu":
                if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                    self.send_error(403)
                    return
                if self.headers.get_content_type() != "application/json":
                    self.send_error(415)
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if length < 0 or length > 2 * 1024 * 1024:
                        self.send_error(413)
                        return
                    markdown = json.loads(self.rfile.read(length))
                    if not isinstance(markdown, str):
                        self.send_error(400)
                        return
                    article = render_zhihu_article(markdown, zhihu_base_dir)
                except (OSError, ValueError):
                    self.send_error(400)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(article.encode("utf-8"))
                return
            if self.path == "/submit":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length).decode("utf-8")
                decision = json.loads(body)
                with decision_lock:
                    if "payload" in result_holder:
                        self.send_error(409, "Decision already recorded")
                        return
                    result_holder["payload"] = decision
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                try:
                    self.wfile.write(b'{"ok": true}')
                finally:
                    done_event.set()
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, format, *args):
            pass

    server_class = ThreadingHTTPServer if video_path is not None else HTTPServer
    server = server_class(("127.0.0.1", args.port), Handler)
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"

    print(f"[publish-desk] 预览地址：{url}", flush=True)
    if not args.no_browser:
        webbrowser.open(url)

    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    done_event.wait()
    server.shutdown()

    payload = result_holder.get("payload", {"confirmed": False})
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(json.dumps(payload, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
