# 安全报告

发现安全问题时，请从仓库的 **Security → Report a vulnerability** 提交私密报告。提供受影响的提交版本、影响说明和使用合成数据的复现步骤。可以附经脱敏的最小日志。 [GitHub 私密漏洞报告](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately)

## 部署边界

成员登录后可以阅读其他成员的可见笔记和资料。成员资格适合彼此信任的人。系统管理员可以管理账号和内容。

默认部署只向本机开放。远程访问应通过受信任的 HTTPS 入口。请保护 Compose 本地配置、数据库、正文和备份。管理员重置成员密码会使该成员已有的会话失效。

AI 处理会把需要分析的内容以及相关片段交给所选提供者。引用核对会访问公开网页。插入远程图片时，浏览器会向图片站点请求资源。
