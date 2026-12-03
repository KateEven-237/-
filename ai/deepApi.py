"""
简易 AI 接口占位实现。

原项目在 `myApp.views.detail` 中通过:

    from ai.deepApi import *
    aiAnswer = asAssitant(request.POST.get("content"))

来获取 AI 回答。但当前仓库中缺少 `ai/deepApi.py`，会导致
`ModuleNotFoundError: No module named 'ai.deepApi'`。

为保证 Django 项目可以正常启动，这里提供一个最小可用的
`asAssitant` 实现。如果你之后需要对接真实的大模型服务，
可以在本文件中替换为真实调用逻辑。
"""

from datetime import datetime


def asAssitant(prompt: str) -> str:
    """
    占位 AI 助手函数。

    :param prompt: 用户在详情页输入的问题/内容
    :return: 简单的占位回答，提示当前未接入真实 AI 服务
    """
    if not prompt:
        return "（目前尚未接入真实 AI 服务，请输入您的问题。）"

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return (
        "【AI 占位回复】\n"
        "系统暂未配置真实的智能问答接口，因此这里返回的是本地占位回答。\n\n"
        f"时间：{now}\n"
        f"您刚才提交的问题是：\n{prompt}\n\n"
        "后续如需接入真实大模型服务，可在 `ai/deepApi.py` 中实现 "
        "`asAssitant` 函数的真正逻辑，例如调用 OpenAI、火山方舟等接口。"
    )


__all__ = ["asAssitant"]


