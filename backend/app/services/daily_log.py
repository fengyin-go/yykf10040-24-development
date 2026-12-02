"""作业日志领域服务。

作业日志同时承载完工日志与现场巡查记录；节点结转与日志补核只接受
本节点（按节点编号）自己的记录，D90 等其他节点的记录不能代用。
"""
from __future__ import annotations

from app.services.base import BaseModuleService


class DailyLogService(BaseModuleService):
    MODULE = "daily_log"
    ENTITY = "日志"
    OPERATION_TERM = "提交日志"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "施工日期", "施工部位", "作业内容", "施工条件", "记录类型",
        "节点编号", "监理签认", "登记编号", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["施工日期", "施工部位", "作业内容"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交日志": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values):
        entry, missing = super()._create_entry(values)
        if entry is None:
            return entry, missing
        # 记录类型缺省按普通作业日志处理；巡查/完工日志用于节点核验。
        entry["记录类型"] = entry.get("记录类型") or "作业日志"
        entry["节点编号"] = entry.get("节点编号") or ""
        entry["监理签认"] = entry.get("监理签认") or ""
        return entry, []
