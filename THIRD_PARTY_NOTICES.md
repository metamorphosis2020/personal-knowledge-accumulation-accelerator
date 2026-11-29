# 第三方组件

根目录的 MIT 许可证适用于项目自有代码。第三方软件继续适用其各自许可证和版权声明。

- 前端直接依赖包括 Tiptap、Force Graph 和 Lucide。版本和下载地址由 `frontend/package-lock.json` 锁定。构建会收集前端依赖的许可证，输出 `app/static/build/THIRD_PARTY_NOTICES.txt`，并保留在应用镜像中。
- 后端直接依赖见 `requirements.txt`。应用镜像在 `/usr/share/doc/pkaa/PYTHON_NOTICES.txt` 提供安装的 Python 软件包及其随包附带的声明。镜像内的项目许可证见同目录的 `LICENSE`。
- Debian 用户空间、Git、PostgreSQL 和基础镜像的许可与源码要求由对应上游决定。若分发预构建镜像，请保留这些组件的原有声明，并按对应许可证履行分发义务。

上游项目与许可证可从锁文件的包名定位。 [Tiptap](https://github.com/ueberdosis/tiptap) · [Force Graph](https://github.com/vasturiano/force-graph) · [Lucide](https://github.com/lucide-icons/lucide) · [Psycopg](https://github.com/psycopg/psycopg) · [Debian](https://www.debian.org/legal/licenses/)
