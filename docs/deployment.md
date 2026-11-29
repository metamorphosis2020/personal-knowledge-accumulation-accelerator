# 部署与备份

## Compose 部署

从项目目录运行 `python3 scripts/init_config.py` 生成独立的本地配置。可以用 `--port` 选择本机端口。再次运行生成脚本会保留现有配置。Compose 使用 `db-data` 保存 PostgreSQL 数据，用 `knowledge-data` 保存 Markdown、图片、资料和 Git 历史。

默认只监听本机。若采用 HTTPS 反向代理，保持应用监听回环地址，并在本地配置中启用 `COOKIE_SECURE=1`。数据库只由应用和后台任务连接。初始化网页账号和数据库连接角色各自使用独立的密码。

更新源码后运行 `docker compose up -d --build --wait`。迁移按顺序应用。修改持久化设置前，请保留数据库与正文卷的一致备份。

## 配置 AI

### OpenAI 兼容 API

管理员在「设置 → AI 提供者」填写服务商的 Base URL、模型 ID、接口格式和所需的 API Key。支持 Chat Completions 和 Responses 格式。Responses 的联网功能需要服务商支持相应工具。API Key 由应用加密存储。恢复部署时需要原有应用密钥才能读取先前保存的 Key。

### 可选的 Codex 本机桥接

在运行 Docker 的 Linux 主机上安装 Codex CLI，并为运行桥接的操作系统账号完成 ChatGPT 登录。桥接服务使用该账号的登录状态。应用通过 Unix socket 提交受限的结构化任务。保持 socket 目录只对运行账号和获授权的容器读取。 [Codex CLI](https://developers.openai.com/codex/cli)

在项目目录打开终端并运行桥接服务。

```sh
install -d -m 0750 .local/codex
python3 integrations/codex/bridge.py --directory "$PWD/.local/codex"
```

在安装生成的本地配置文件中，设置 `CODEX_BRIDGE_DIR` 为刚创建目录的绝对路径，并将 `CODEX_BRIDGE_GROUP` 设为桥接账号的数字组 ID。另开一个终端启动 Compose。

```sh
docker compose -f compose.yaml -f compose.codex.yaml up -d --build --wait
```

选择 Codex 时，设置页会显示桥接报告的模型和推理强度。任务使用 `high`。连接状态可在网页上查看。

## 备份和恢复

先暂停 app 和 worker，分别导出 PostgreSQL 和正文数据卷，然后启动服务。备份路径应位于 Git 工作区外，并限制访问。

```sh
umask 077
backup_dir="$(mktemp -d)"
docker compose stop worker app
docker compose exec -T db pg_dump -U knowledge -d knowledge -Fc > "$backup_dir/knowledge.dump"
docker compose run --rm --no-deps -T app tar -C /data -czf - . > "$backup_dir/libraries.tar.gz"
docker compose up -d --wait
```

同时安全保存原部署的应用密钥。恢复时，在独立的 Compose 项目中用 `pg_restore` 导入空数据库，把正文卷归档解包到新卷，再启动应用验证笔记、历史、资料和审核记录。

## 旧笔记导入

在只读目录挂载中预览导入。默认导入选定的日记目录，`--whole-vault` 包含普通 Markdown 和资料。核对预览后添加 `--apply`。导入文件按相对路径保存，原件可通过网页下载。

```sh
docker compose run --rm --no-deps -T \
  --volume "/path/to/export:/imports/notes:ro" \
  app flask --app app import-journal /imports/notes --owner admin --whole-vault
```
