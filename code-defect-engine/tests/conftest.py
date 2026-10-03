"""pytest 全局配置。

目的：
1. 离线测试环境允许使用本地路径 / file:// 作为 Git 源仓库
   （生产默认禁止，见 Settings.ALLOW_LOCAL_REPO_URLS）。
2. 默认关闭 Engine 内部鉴权，避免既有接口测试全部 401；
   内部鉴权的正/反用例在 test_engine_auth.py 中显式开启后验证。

注意：此处仅覆盖测试期内存配置，不修改 .env 文件、不影响生产行为。
"""

from app.core.config import settings

# 允许本地路径 / file:// 作为仓库地址（仅测试）
settings.ALLOW_LOCAL_REPO_URLS = True

# 测试期默认不启用内部鉴权（专测内部鉴权的用例自行 monkeypatch 打开）。
# 鉴权已改为 fail-closed：token 为空时默认 503 拒绝，
# 因此测试环境需显式打开本地开发逃生开关，既有接口测试才能正常放行。
settings.INTERNAL_TOKEN = ""
settings.ALLOW_UNAUTHENTICATED = True

# 测试期关闭仓库域名白名单限制（默认本就为空，此处显式声明意图）
settings.ALLOWED_REPO_HOSTS = []
