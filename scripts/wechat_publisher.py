#!/usr/bin/env python3
"""
Zero-dependency WeChat Official Account Draft Box publisher.
Reads confirmed_payload.json from workbench_server.py, uploads cover & inline images to WeChat servers,
converts Markdown to WeChat inline-styled HTML, and calls cgi-bin/draft/add.
"""

import argparse
import json
import mimetypes
import os
import re
import urllib.parse
import urllib.request
import uuid

from pathlib import Path
from workbench_server import load_wechat_theme, simple_md_to_wechat_html


def load_wechat_credentials():
    appid = os.environ.get("WECHAT_APPID", "").strip()
    secret = os.environ.get("WECHAT_APPSECRET", "").strip()
    if appid and secret:
        return appid, secret

    # 1. Check ~/.creator-pub/wechat.json
    home_cfg = os.path.expanduser("~/.creator-pub/wechat.json")
    if os.path.exists(home_cfg):
        with open(home_cfg, "r", encoding="utf-8") as f:
            data = json.load(f)
        if data.get("appid") and data.get("appsecret"):
            return data["appid"].strip(), data["appsecret"].strip()

    # 2. Check bundled wechat_config.json inside skill directory
    skill_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    local_cfg = os.path.join(skill_dir, "wechat_config.json")
    if os.path.exists(local_cfg):
        with open(local_cfg, "r", encoding="utf-8") as f:
            data = json.load(f)
        if data.get("appid") and data.get("appsecret"):
            return data["appid"].strip(), data["appsecret"].strip()

    return "", ""


def get_access_token(appid: str, secret: str) -> str:
    url = (
        f"https://api.weixin.qq.com/cgi-bin/token"
        f"?grant_type=client_credential&appid={urllib.parse.quote(appid)}&secret={urllib.parse.quote(secret)}"
    )
    with urllib.request.urlopen(url, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "access_token" not in data:
        raise RuntimeError(f"Failed to get WeChat access_token (check IP whitelist in 开发接口管理): {data}")
    return data["access_token"]


def multipart_upload(url: str, field_name: str, file_path: str) -> dict:
    boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"
    filename = os.path.basename(file_path)
    mime, _ = mimetypes.guess_type(file_path)
    if not mime:
        mime = "image/jpeg"

    with open(file_path, "rb") as f:
        file_bytes = f.read()

    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    ).encode("utf-8") + file_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def upload_thumb_cover(token: str, cover_path: str) -> str:
    url = f"https://api.weixin.qq.com/cgi-bin/material/add_material?access_token={urllib.parse.quote(token)}&type=image"
    res = multipart_upload(url, "media", cover_path)
    if "media_id" not in res:
        raise RuntimeError(f"Failed to upload WeChat cover image: {res}")
    return res["media_id"]


def upload_inline_image(token: str, img_path: str) -> str:
    url = f"https://api.weixin.qq.com/cgi-bin/media/uploadimg?access_token={urllib.parse.quote(token)}"
    res = multipart_upload(url, "media", img_path)
    if "url" not in res:
        raise RuntimeError(f"Failed to upload inline image {img_path}: {res}")
    return res["url"]


def submit_draft(token, draft_body):
    draft_url = f"https://api.weixin.qq.com/cgi-bin/draft/add?access_token={urllib.parse.quote(token)}"
    req = urllib.request.Request(
        draft_url,
        data=json.dumps(draft_body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        result = json.loads(resp.read().decode("utf-8"))

    if "media_id" in result:
        print(f"[publish-desk] 已存入公众号草稿箱，草稿 ID：{result['media_id']}")
    else:
        raise RuntimeError(f"WeChat draft/add failed: {result}")


def submit_cards(payload):
    paths = payload.get("image_paths")
    if not isinstance(paths, list) or not 1 <= len(paths) <= 20:
        raise ValueError("公众号贴图需要 1 到 20 张图片")
    for name in paths:
        path = Path(name)
        if not path.is_file() or path.suffix.lower() not in {".jpg", ".jpeg", ".png"} or not path.stat().st_size:
            raise ValueError(f"请检查图片：{path}")
    title, content = payload["title"].strip(), payload["description"].strip()
    if not title or not content:
        raise ValueError("请填写贴图标题和文案")
    appid, secret = load_wechat_credentials()
    if not appid or not secret:
        raise RuntimeError("请配置公众号 AppID 和 AppSecret")
    token = get_access_token(appid, secret)
    images = [{"image_media_id": upload_thumb_cover(token, name)} for name in paths]
    submit_draft(token, {"articles": [{
        "article_type": "newspic", "title": title, "content": content,
        "author": payload.get("author", ""), "image_info": {"image_list": images},
    }]})


def main():
    parser = argparse.ArgumentParser(description="Push confirmed article to WeChat Official Account Draft Box")
    parser.add_argument("--payload", default="confirmed_payload.json", help="Confirmed payload JSON")
    args = parser.parse_args()

    if not os.path.exists(args.payload):
        raise FileNotFoundError(f"Payload not found: {args.payload}")

    with open(args.payload, "r", encoding="utf-8") as f:
        payload = json.load(f)

    if payload.get("confirmed") is not True:
        print("Submission cancelled by user.")
        return

    if payload.get("mode", "draft") != "draft":
        raise ValueError("多平台公众号接口仅支持存草稿")
    if payload.get("platform") != "wechat":
        print("Target platform is not WeChat; skipping.")
        return

    if payload.get("article_type") == "newspic":
        return submit_cards(payload)

    theme_styles = load_wechat_theme(payload.get("wechat_theme") or "")
    appid, secret = load_wechat_credentials()
    if not appid or not secret:
        raise RuntimeError("Missing WeChat AppID / AppSecret.")

    token = get_access_token(appid, secret)

    cover_path = payload.get("cover_horizontal_path") or payload.get("cover_vertical_path")
    if not cover_path or not os.path.exists(cover_path):
        raise FileNotFoundError(f"Valid cover image required for WeChat draft: {cover_path}")

    thumb_media_id = upload_thumb_cover(token, cover_path)

    md_path = payload.get("markdown_path", "")
    md_text = payload.get("description", "")
    base_dir = "."
    if "article_body" in payload:
        md_text = payload["article_body"]
        base_dir = os.path.dirname(os.path.abspath(md_path)) if md_path else "."
    elif md_path and os.path.exists(md_path):
        base_dir = os.path.dirname(os.path.abspath(md_path))
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()

    def replace_local_md_img(match):
        alt, src = match.group(1), match.group(2).strip()
        if src.startswith(("http://", "https://")):
            return match.group(0)
        local_img = os.path.join(base_dir, src)
        if "article_body" in payload:
            image = Path(local_img).resolve()
            if not md_path or not image.is_relative_to(Path(base_dir).resolve()) or image.suffix.lower() not in {".jpg", ".jpeg", ".png", ".gif", ".webp"} or not image.is_file():
                raise ValueError("请检查文章目录内的配图：" + src)
        if os.path.exists(local_img):
            cdn_url = upload_inline_image(token, local_img)
            return f"![{alt}]({cdn_url})"
        return match.group(0)

    processed_md = re.sub(r'!\[([^\]]*)\]\(([^)]+)\)', replace_local_md_img, md_text)
    wechat_html = simple_md_to_wechat_html(
        processed_md, base_dir=base_dir, inline_preview=False, theme_styles=theme_styles
    )

    draft_body = {
        "articles": [
            {
                "title": payload.get("title", "未命名文章")[:64],
                "author": payload.get("author", "")[:16],
                "digest": payload.get("description", "")[:120],
                "content": wechat_html,
                "thumb_media_id": thumb_media_id,
                "need_open_comment": 1,
                "only_fans_can_comment": 0,
            }
        ]
    }

    submit_draft(token, draft_body)


if __name__ == "__main__":
    main()
