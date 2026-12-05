---
name: publish-desk
description: 发稿台。把 Markdown 或博客文章排版、预览并存入微信公众号草稿箱，或为抖音 MP4 准备横竖双封面、标题与话题，再通过本机抖音 CLI 投递。用户提到发稿台、公众号草稿、发公众号、抖音草稿或抖音投稿时使用。
---

# 发稿台

根据素材选择流程。Markdown、博客和文章走微信公众号，MP4 走抖音。为用户准备可检查的预览，按当前请求确认后再投递。

## 微信公众号

1. 准备 Markdown、标题、作者和摘要。改编博客时沿用用户选定的标题，省略「博客原文」入口及 `content_source_url`。用户需要润色且装有 `lieflat-less-ai-tone` 时，可以用它处理文案。
2. 优先用用户提供的封面。需要生成时，默认用米白纸底、手绘墨线和淡彩，留出标题空间。避免品牌标志、火柴人和荧光下划线。头条封面用 2.35:1（900×383），可另备 1:1 分享图。
3. 用 `scripts/workbench_server.py --platform wechat` 打开预览。传入 `--markdown`、`--cover-h`、`--title`、`--author` 和需要的 `--desc`。通过「排版主题」切换本机 `sweety-markdown-to-html/themes/` 模板。用户提前指定主题时，可用 `--wechat-theme <id>` 预选。
4. 用户确认存草稿且工作台输出 `confirmed: true` 后，运行 `python3 scripts/wechat_publisher.py --payload confirmed_payload.json`。该脚本上传封面和本地正文配图，用最后选中的主题调用公众号草稿接口 `draft/add`。
5. 存草稿时检查公众号接口权限、IP 白名单以及本机账号配置。脚本支持环境变量 `WECHAT_APPID`、`WECHAT_APPSECRET` 和 `~/.creator-pub/wechat.json`，也兼容旧版的 Skill 目录内配置 `wechat_config.json`。

## 抖音

1. 准备 MP4、标题、描述、话题和双封面。横版采用 16:9 或 4:3，竖版采用 3:4。用户未给封面时，可以沿用公众号封面的手绘风格，按两种比例各自构图。
2. 用 `scripts/workbench_server.py --platform douyin` 打开预览，传入 `--video`、`--cover-h`、`--cover-v`、`--title`、`--desc` 和 `--tags`，让用户核对并确认存草稿或公开投稿。
3. 投递时检查本机抖音 CLI 和登录状态，通过 `douyin publish --help` 核对当前版本支持的参数。存草稿以平台支持的草稿功能为准。CLI 仅支持用「仅自己可见」做测试时，征得用户对该投递方式的同意。
