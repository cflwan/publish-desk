# 发稿台 Publish Desk

发文章和视频时，把封面、文案和排版放到一个预览页上。你先看成品、做调整，确认后再投递。

| 平台 | 当前支持 |
| --- | --- |
| 微信公众号 | Markdown 文章排版、封面预览、切换模板、存草稿箱 |
| 抖音 | 视频封面与文案预览，由 Agent 调用本机抖音 CLI 投递 |
| X（推特） | 短帖预览、预填网页编辑器、手动存草稿 |
| 小红书 | 图文备稿、首图和配图预览、复制文案后到官网操作 |
| 哔哩哔哩 | 播放视频、预览封面、编辑文案后打开官方投稿页 |
| 知乎 | Markdown 文章备稿、可编辑排版预览、打开知乎写文章 |

## 图文卡片与公众号贴图

```bash
python3 scripts/workbench_server.py --cards --platforms wechat,xiaohongshu,x,douyin --image 首图.jpg --image 第二张.png --title "标题" --desc "图文文案"
```

只做公众号贴图时省略 `--platforms`。可在页面多选平台，添加图片会同步到全部版本。每个平台独立调整顺序、移除图片和选择比例，首张为首图。默认微信、小红书和抖音用 3:4，X 保留原比例。可改用 1:1 或 4:5，转换时用白边补齐，保留完整画面。X 最多 4 张，微信最多 20 张，超出时请在对应版本调整。

「存本地草稿」只保存到电脑。「全部预览」确认后由助手逐个平台执行。微信贴图使用永久图片素材和 `draft/add` 创建 `newspic` 草稿，不群发。实际存稿需要公众号具备相应接口权限，以平台返回的草稿 ID 为准。其余平台生成有序图集和文案，需通过平台编辑器或授权工具完成存稿。

## 一次创作，多选平台

勾选平台，点平台名切换版本。左边编辑，右边预览，窄屏上下排列。点「全部预览」逐个核对，默认存草稿，可单独改为公开发布。

```bash
python3 scripts/workbench_server.py --platforms wechat,zhihu --markdown 文章.md --title "文章标题" --cover-h 封面.jpg
python3 scripts/workbench_server.py --platforms bilibili,douyin --video 成片.mp4 --title "视频标题"
```

- 图文可选公众号、知乎、B 站专栏、小红书和 X。前三者共用本机 sweety-markdown-to-html 主题库，未安装时使用默认排版。粘贴到第三方编辑器后部分样式可能变化。小红书可生成 3:4 标题卡片，X 支持短帖和分段短帖。
- 视频可选 B 站、抖音和小红书，分别调整封面、标题、简介和标签。可通过 `--variants` 载入助手改写的各平台文案，格式见 SKILL.md。
- 「存本地草稿」写入 `~/.publish-desk/batches/`。用 `python3 scripts/workbench_server.py --resume 路径/batch.json` 恢复。原视频、原图和正文配图需留在原位置。
- **确认后生成分平台任务，由助手执行。** 单独运行预览服务不会自动上传。平台是否支持草稿、发布和排版以账号实际能力为准。
- 助手核对回执后登记结果。用 `python3 scripts/records.py 路径/batch.json` 查看记录，加 `--retry zhihu` 重新核对失败的知乎版本。

## 安装到 Codex

需要 Python 3.9 或更新版本。安装后重新打开 Codex，让它识别 `publish-desk`。

```bash
mkdir -p ~/.codex/skills
git clone https://github.com/cflwan/publish-desk.git ~/.codex/skills/publish-desk
```

可以这样用：

- 「用发稿台把这篇 Markdown 做成公众号草稿，先让我看预览。」
- 「用发稿台预览这个抖音视频和两张封面，等我确认再存草稿。」
- 「用发稿台把这个 GitHub 项目写成一条推文，给我预览后存到 X 草稿箱。」
- 「用发稿台把这篇文章改成小红书图文笔记，先看文案和配图。」
- 「用发稿台准备这条 B 站视频，先让我看成片和封面。」
- 「用发稿台把这篇博客做成知乎文章，先看排版。」

## 微信公众号

预览可以直接打开。存草稿需要有 `draft/add` 接口权限的公众号，以及该账号的 AppID、AppSecret 和 IP 白名单。把账号配置放到本机 `~/.creator-pub/wechat.json`，或通过环境变量 `WECHAT_APPID`、`WECHAT_APPSECRET` 提供。

```json
{
  "appid": "YOUR_WECHAT_APPID",
  "appsecret": "YOUR_WECHAT_APPSECRET"
}
```

安装 [Sweety 公众号排版 Skill](https://github.com/threerocks/sweety-skills/tree/main/skills/sweety-markdown-to-html) 到同一 Skills 目录后，「排版主题」会列出本机可用的模板。选择时即时预览，确认后沿用该主题存草稿。没有安装主题库时仍可使用默认排版。

也可以在终端运行。先打开工作台，确认后再执行第二条命令。

```bash
cd ~/.codex/skills/publish-desk
python3 scripts/workbench_server.py --platform wechat \
  --markdown /path/to/article.md --cover-h /path/to/cover.jpg \
  --title "文章标题" --author "作者名"
python3 scripts/wechat_publisher.py --payload confirmed_payload.json
```

## 抖音

需要本机安装并登录抖音 CLI。准备 MP4、横竖两张封面、标题和话题后，发稿台会打开预览。你确认后，Codex 按本机 CLI 支持的方式存草稿或投稿。

## X（推特）

使用已登录的 X 网页账号即可。工作台可以编辑和预览正文，带着文案打开 X，无需 API 密钥。

```bash
cd ~/.codex/skills/publish-desk
python3 scripts/workbench_server.py --platform x --desc "这里是推文正文和链接"
```

核对后点「带文案打开 X」，在 X 里点编辑窗口左上角的「× → 保存」。草稿可以在「未发送的帖子 → 草稿」找到。如果登录后文案没有自动带入，回到预览页点击「复制文案」。[X 网页草稿说明](https://help.x.com/en/using-x/how-to-post)

## 小红书

工作台可以编辑笔记标题和正文，按上传顺序预览首图和配图。用「复制标题」和「复制正文」，然后打开小红书创作平台，上传图片、粘贴文案，在平台上存草稿或发布。

```bash
cd ~/.codex/skills/publish-desk
python3 scripts/workbench_server.py --platform xiaohongshu \
  --title "笔记标题" --desc "正文和话题" \
  --image /path/to/cover.jpg --image /path/to/detail.png
```

每张图传一个 `--image`。预览支持 JPG、PNG、WebP 和 GIF，上传时以小红书网页提示为准。[小红书创作平台](https://creator.xiaohongshu.com/)

## 哔哩哔哩

工作台可播放本地 MP4，预览 JPG 或 PNG 封面，编辑并复制标题、简介和标签。

```bash
cd ~/.codex/skills/publish-desk
python3 scripts/workbench_server.py --platform bilibili \
  --video /path/to/video.mp4 --cover-h /path/to/cover.jpg \
  --title "视频标题" --desc "视频简介" --tags "视频标签"
```

封面可选。核对后点「打开 B 站视频投稿」，在创作中心上传原视频和封面、填写分区和创作声明，再确认投稿。网页流程无需开放平台 API 密钥。[B 站视频投稿页](https://member.bilibili.com/platform/upload/video/frame)

## 知乎

导入 Markdown，在工作台修改标题或正文，点击「更新排版预览」核对标题、列表、链接和代码块等基础格式。

```bash
cd ~/.codex/skills/publish-desk
python3 scripts/workbench_server.py --platform zhihu \
  --markdown /path/to/article.md --title "文章标题" \
  --cover-h /path/to/cover.jpg
```

封面可选。复制标题和 Markdown 后，在「打开知乎写文章」里粘贴，按编辑器提示解析 Markdown，再上传封面及本地配图。草稿保存或发布在知乎完成。[知乎创作者指南](https://event.zhihu.com/tech-creator-guide/)
