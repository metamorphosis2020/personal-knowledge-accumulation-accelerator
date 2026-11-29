# 贡献指南

欢迎提交可在空数据库复现的问题和改进。请用合成账号、示例笔记和离线模型响应复现。公开问题只包含必要的环境版本、操作步骤、预期行为和实际行为。使用合成样例替换私人正文、服务器地址、账号标识、日志和凭据。

## 开发与验证

先启用仓库提供的提交检查。

```sh
git config --local core.hooksPath .githooks
python3 scripts/check_release.py --history
```

首次设置本地测试环境可运行 `python3 scripts/init_config.py`。同机运行其他实例时，可用 `--port` 选择端口，用 Compose 的 `-p` 选项隔离数据库和数据卷。测试工程只使用样例数据。

```sh
npm --prefix frontend ci
npm --prefix frontend run build
python3 -m compileall -q app integrations scripts tests
```

[验证工作流](.github/workflows/verify.yml) 使用临时 Docker 项目运行 HTTP 冒烟、AI 模拟和正文图片测试。涉及登录、审核、文件写入和所有权的修改应核对授权行为与持久化。

新依赖请确认许可证与使用场景。把第三方版权和许可证文本保留在分发物中。提交前确认所有暂存文件均可公开。

## 发布维护

发布前检查全部 Git 历史、作者元数据和附加文件。为 GitHub 公共仓库启用私密漏洞报告、依赖告警与秘密扫描推送保护。保留分支检查，并在合并前运行验证工作流。 [GitHub 社区资料](https://docs.github.com/en/communities/setting-up-your-project-for-healthy-contributions/about-community-profiles-for-public-repositories) · [推送保护](https://docs.github.com/en/code-security/concepts/secret-security/push-protection)
