"""文案占位：移植模块里的 tr() 只做格式化。候选项在接口里以结构化字段返回，由前端按语言显示。"""


def tr(message: str, **fields) -> str:
    return message.format(**fields) if fields else message
