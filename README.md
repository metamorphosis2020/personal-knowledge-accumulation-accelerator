# Personal Knowledge Accumulation Accelerator

一套可自行部署的家庭知识库。用 Journal 随手记录，在文件夹中整理笔记，通过知识图谱发现关联。应用使用 PostgreSQL 保存索引、账号和审核记录，用 Markdown 和 Git 保存正文与历史版本。界面为简体中文。

## 功能

- 在 Journal 或笔记里写作、粘贴图片、搜索内容、查看和恢复历史版本。
- 按成员浏览家庭空间。所有者可逐篇授权编辑，笔记和文章可在接收人确认后移交。
- 在笔记和图谱中浏览双链。跨成员双链需要目标笔记的所有者同意。
- 手动用 AI 整理 Journal、改写笔记、核对公开事实，或提出归类和双链建议。建议提交给人审核，自动分析可在账号设置中另行开启。
- 可选接入 Codex 或支持 OpenAI 接口格式的模型服务。

## 本地启动

需要 Docker、Docker Compose 插件和 Python 3。在项目目录执行以下命令。

```sh
python3 scripts/init_config.py
docker compose up -d --build --wait
```

打开 [本机知识库](http://127.0.0.1:8788)。初始网页管理员是 `admin`，登录密码是新生成的 `.env` 中的 `APP_PASSWORD`。请在本机读取该文件，并在设置中更改网页密码。生成脚本为当前部署分别创建数据库密码、应用密钥和管理员密码。应用默认监听本机，PostgreSQL 留在 Compose 网络内。

基础部署即可写笔记、协作和查看图谱。要启用 AI，请参阅 [部署与备份](docs/deployment.md)。使用 AI 时，当前笔记和相关片段可能由所选提供者处理。

## 文档与开发

- [使用指南](docs/usage.md)
- [部署与备份](docs/deployment.md)
- [贡献指南](CONTRIBUTING.md)
- [安全报告](SECURITY.md)
- [第三方组件声明](THIRD_PARTY_NOTICES.md)

项目源码以 [MIT 许可证](LICENSE) 发布。第三方组件遵循各自的许可证。
