"""Local editor. A confirmed batch is handed to the agent, never sent by page load."""
import json
import base64
import re
import secrets
import tempfile
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import workbench_server as desk

CARDS = ["wechat", "xiaohongshu", "x", "douyin"]
ARTICLES = ["wechat", "zhihu", "bilibili_article"]
VIDEO = ["bilibili", "douyin", "xiaohongshu"]
TEXT = ARTICLES + ["xiaohongshu", "x"]
ROOT = Path(__file__).parent


def asset(path, extensions):
    if not path:
        return ""
    file = Path(path).resolve()
    if not file.is_file() or not file.stat().st_size or file.suffix.lower() not in extensions:
        raise ValueError(f"素材不可用：{file}")
    return str(file)


def initial(args):
    if args.resume:
        saved = json.loads(Path(args.resume).read_text(encoding="utf-8"))
        if saved.get("format") != "desk-v1":
            raise ValueError("请选择发稿台的 batch.json")
        selected = saved["selected"]
        if args.platforms:
            if saved["status"].get(args.platforms) != "失败":
                raise ValueError("请指定单个失败平台")
            selected = [args.platforms]
        for version in saved["versions"].values():
            version["mode"] = "draft"
        return saved["assets"], saved["versions"], selected
    video = asset(args.video, {".mp4"})
    if video and args.markdown:
        raise ValueError("请选择一份视频或一篇文章作为本次素材")
    if args.cards and (video or args.markdown or args.cover_h or args.cover_v):
        raise ValueError("图文卡片使用 --image 指定图片，--desc 指定文案")
    choices = CARDS if args.cards else VIDEO if video else TEXT
    selected = list(dict.fromkeys(p.strip() for p in args.platforms.split(","))) if args.platforms else [choices[0]]
    if not set(selected) <= set(choices):
        raise ValueError("该素材可选平台为 " + ", ".join(choices))
    md = Path(args.markdown).resolve() if args.markdown else None
    body = md.read_text(encoding="utf-8-sig") if md else args.desc
    title = args.title or (md.stem if md else Path(video).stem if video else "")
    pictures = [asset(p, {".jpg", ".jpeg", ".png"}) for p in [args.cover_h, args.cover_v, *args.image]]
    assets = dict(cards=args.cards, video=video, markdown=str(md or ""), pictures=list(dict.fromkeys(filter(None, pictures))), gallery=pictures[2:])
    plain = re.sub(r"!\[.*?\]\(.*?\)|^#+\s+|\*\*", "", body, flags=re.M).strip()
    versions = {}
    for p in choices:
        content = body
        if p == "x":
            content = (title + "\n\n" + plain).strip()
            if len(content) > 240:
                content = content[:239] + "…"
        elif p == "xiaohongshu" and not video:
            content = plain
        versions[p] = dict(title="" if p == "x" else title, body=content, tags=args.tags or "",
                           author=args.author, digest=args.desc if md else "",
                           theme=args.wechat_theme if p in ARTICLES else "",
                           cover=pictures[0] or (pictures[2] if p == "xiaohongshu" and len(pictures)>2 else ""),
                           vertical=pictures[1], mode="draft")
        if args.cards:
            versions[p].update(images=assets["pictures"].copy(), cover="", theme="", tags=(args.tags or "") if p in ("xiaohongshu", "douyin") else "",
                               ratio={"wechat":"3:4", "xiaohongshu":"3:4", "douyin":"3:4", "x":"original"}[p])
    if args.variants:
        overrides = json.loads(Path(args.variants).read_text(encoding="utf-8"))
        for p, fields in overrides.items():
            for k, value in fields.items():
                if k not in {"title", "body", "tags", "digest", "author"} or not isinstance(value, str):
                    raise ValueError("版本文件只接受文案字段")
                versions[p][k] = value
    return assets, versions, selected


def render(p, version, assets):
    md = assets["markdown"]
    return desk.simple_md_to_wechat_html(
        version["body"], base_dir=str(Path(md).parent) if md else str(ROOT / ".no-images"),
        theme_styles=desk.load_wechat_theme(version["theme"]), keep_links=p != "wechat",
        restrict_local_images=True, image_hint="需另传配图")


def save(folder, assets, versions, selected, confirm, card=None):
    cards = assets.get("cards")
    choices = CARDS if cards else VIDEO if assets["video"] else TEXT
    if not selected or not set(selected) <= set(choices) or set(versions) != set(choices):
        raise ValueError("请检查平台选择")
    tasks = []
    for p in selected:
        v = versions[p]
        if v["mode"] not in ("draft", "publish") or any(v[k] not in ["", *assets["pictures"]] for k in ("cover", "vertical")):
            raise ValueError("请检查封面和投递方式")
        if confirm and ((p != "x" and not v["title"].strip()) or (not assets["video"] and not v["body"].strip())):
            raise ValueError("请补全所选平台的标题和正文")
        if confirm and not cards and p == "wechat" and not v["cover"]:
            raise ValueError("公众号需要封面，请先添加图片")
        task = dict(platform=p, confirmed=confirm, mode=v["mode"], title=v["title"],
                    description=v["body"], tags=v["tags"], theme=v["theme"],
                    cover_horizontal_path=v["cover"] if p != "x" else "",
                    video_path=assets["video"])
        if cards:
            images = v["images"]
            if not isinstance(images, list) or any(i not in assets["pictures"] for i in images):
                raise ValueError("图片不在本次素材中")
            if v["ratio"] not in ("original", "3:4", "1:1", "4:5"):
                raise ValueError("请选择图片比例")
            if confirm and not images:
                raise ValueError("每个平台至少需要一张图片")
            if confirm and ((p == "wechat" and len(images)>20) or (p == "x" and len(images)>4)):
                raise ValueError("公众号贴图最多 20 张，X 最多 4 张，请调整对应版本")
            if p == "wechat" and v["mode"] != "draft":
                raise ValueError("公众号贴图仅支持草稿")
            task.update(article_type="newspic" if p == "wechat" else "cards", ratio=v["ratio"],
                        image_paths=images, author=v["author"])
            tasks.append(task)
            continue
        if p == "douyin":
            task["cover_vertical_path"] = v["vertical"]
        if p == "xiaohongshu" and not assets["video"]:
            task["image_paths"] = list(dict.fromkeys(filter(None, [v["cover"], *assets["gallery"]])))
        if p in ARTICLES:
            task.update(markdown_path=assets["markdown"], article_body=v["body"], html=render(p, v, assets))
        if p == "wechat":
            task.update(wechat_theme=v["theme"], author=v["author"], description=v["digest"])
        tasks.append(task)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = Path(tempfile.mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=folder))
    for task in tasks:
        if cards and task["image_paths"]:
            if task["ratio"] != "original":
                task["image_paths"] = [assets["fitted"][task["ratio"]][i] for i in task["image_paths"]]
            task["cover_horizontal_path"] = task["image_paths"][0]
        if task["platform"] == "xiaohongshu" and not assets["video"] and task["theme"]:
            png = base64.b64decode(card or "", validate=True)
            if not png.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("小红书卡片生成失败")
            cover = target / "card.png"
            cover.write_bytes(png)
            task["image_paths"].insert(0, str(cover))
            task["cover_horizontal_path"] = str(cover)
        (target / (task["platform"] + ".json")).write_text(json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8")
    batch = dict(format="desk-v1", assets=assets, versions=versions, selected=selected,
                 confirmed=confirm, status={p: "待执行" if confirm else "本地草稿" for p in selected})
    path = target / "batch.json"
    path.write_text(json.dumps(batch, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def run(args):
    assets, versions, selected = initial(args)
    directory = Path.home() / ".publish-desk" / "batches"
    key = "/" + secrets.token_urlsafe(20) + "/"
    themes = {f.stem: json.loads(f.read_text(encoding="utf-8")).get("name", f.stem)
              for f in sorted(desk.WECHAT_THEME_DIR.glob("*.json"))}
    for p, v in versions.items():
        if p in ARTICLES and v["theme"]:
            desk.load_wechat_theme(v["theme"])
    data = dict(assets=assets, versions=versions, selected=selected, themes=themes)
    template = (ROOT / "multi.html").read_text(encoding="utf-8")
    page = template.replace("__INITIAL__", json.dumps(data).replace("<", "\\u003c")).encode()
    lock = threading.Lock()
    finished = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, content, mime="application/json", code=200):
            self.send_response(code)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self):
            if self.headers.get("Host") != host or not self.path.startswith(key):
                return self.send_error(404)
            route = self.path[len(key):]
            if not route:
                self.reply(page, "text/html; charset=utf-8")
            elif route == "video" and assets["video"]:
                desk.serve_preview_video(self, Path(assets["video"]))
            elif route.isdigit() and int(route) < len(assets["pictures"]):
                file = Path(assets["pictures"][int(route)])
                self.reply(file.read_bytes(), "image/png" if file.suffix.lower() == ".png" else "image/jpeg")
            else:
                self.send_error(404)

        def do_POST(self):
            if self.headers.get("Host") != host or self.headers.get("Origin") != "http://" + host or not self.path.startswith(key):
                return self.send_error(403)
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 16000000:
                    raise ValueError("文件过大或为空")
                body = self.rfile.read(size)
                route = self.path[len(key):]
                if route == "picture" or route.startswith("fit/"):
                    if route != "picture":
                        _, ratio, index = route.split("/")
                        if ratio not in ("3:4", "1:1", "4:5") or not index.isdigit() or int(index)>=len(assets["pictures"]):
                            raise ValueError("无效的图片或比例")
                    ext = ".png" if body.startswith(b"\x89PNG\r\n\x1a\n") else ".jpg" if body.startswith(b"\xff\xd8\xff") else ""
                    if not ext:
                        raise ValueError("请选择 PNG 或 JPG")
                    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
                    file = directory / (secrets.token_hex(10) + ext)
                    file.write_bytes(body)
                    if route != "picture":
                        original = assets["pictures"][int(index)]
                        assets.setdefault("fitted", {}).setdefault(ratio, {})[original] = str(file)
                        return self.reply(json.dumps(str(file)).encode())
                    assets["pictures"].append(str(file))
                    return self.reply(json.dumps(assets["pictures"]).encode())
                obj = json.loads(body)
                if route == "render":
                    return self.reply(render(obj["p"], obj["v"], assets).encode(), "text/html; charset=utf-8")
                if route not in ("save", "confirm"):
                    return self.send_error(404)
                with lock:
                    if finished.is_set():
                        raise ValueError("本次任务已确认")
                    path = save(directory, assets, obj["versions"], obj["selected"], route == "confirm", obj.get("card"))
                    print(route, path, flush=True)
                    self.reply(json.dumps(str(path)).encode())
                    if route == "confirm":
                        finished.set()
            except (ValueError, KeyError, TypeError, OSError) as exc:
                self.reply(str(exc).encode(), "text/plain; charset=utf-8", 400)

    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        host = f"127.0.0.1:{server.server_port}"
        url = "http://" + host + key
        print(url, flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        server.timeout = .3
        while not finished.is_set():
            server.handle_request()
