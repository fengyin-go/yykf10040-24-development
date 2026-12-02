"""节点结转领域服务。

节点结转把「计划日期直接算偏差」升级为可持久保存确认依据的业务流程：
班组凭完工日志申报实际完工日，项目经理确认后形成带版本号的节点偏差确认
依据；封板后若实际完工日被更正，原版本（含 13 日、两天偏差、原签认与
实际封板信息）仍按原结转编号可查，新版本按 12 日、一天偏差办理复核。

结转只接受本节点自己的作业日志；应核区间为实际完工次日起至封板前一日，
区间内每一天都要有监理签认的巡查记录或补核签认，缺段未补足不得放行下一道
工序。作业日志侧的补核通过同步动作回写到节点复核。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.base import BaseModuleService, DomainError
from app.store import store


def _parse_day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value).strip())
    except (ValueError, TypeError):
        return None


def _range_days(start: date, end: date) -> list[str]:
    return [date.fromordinal(start.toordinal() + offset).isoformat()
            for offset in range((end - start).days + 1)]


class MilestoneTransferService(BaseModuleService):
    MODULE = "milestone_transfer"
    ENTITY = "节点结转"
    OPERATION_TERM = "办理节点结转"
    LIST_FIELDS = [
        "节点编号", "节点名称", "计划完工日", "申报完工日", "确认完工日",
        "偏差天数", "版本号", "结转编号", "偏差依据号", "状态说明",
        "封板日期", "应核区间", "缺段日期", "可执行动作", "放行依据",
        "同步补核", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["节点编号", "节点名称", "计划完工日", "申报完工日"]
    STATUS_ORDER = [
        "待确认", "已确认", "已封板", "待复核确认", "复核完成",
        "已放行", "已撤回",
    ]
    ACTION_RULES = {
        "提交结转": "待确认",
        "确认偏差": "已确认",
        "办理封板": "已封板",
        "更正结转": "待复核确认",
        "同步补核": "待复核确认",
        "复核确认": "复核完成",
        "放行下一道工序": "已放行",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["更正结转", "撤回记录"]

    # ---------- 基础工具 ----------
    @staticmethod
    def basis_no(transfer_no: str, version: int) -> str:
        return f"{transfer_no}-V{version}"

    def _next_transfer_no(self, rows: list[dict[str, Any]]) -> str:
        used = [int(str(r.get("结转编号", "")).removeprefix("JZ-"))
                for r in rows if str(r.get("结转编号", "")).startswith("JZ-")
                and str(r.get("结转编号", "")).removeprefix("JZ-").isdigit()]
        return f"JZ-{max(used, default=0) + 1:04d}"

    # ---------- 应核区间与覆盖核验 ----------
    def _gap_window(self, entry: dict[str, Any]) -> list[str]:
        """实际完工次日起至封板前一日；未封板时没有应核区间。"""
        actual = _parse_day(entry.get("确认完工日"))
        sealed = _parse_day(entry.get("封板日期"))
        if actual is None or sealed is None or sealed <= actual:
            return []
        return _range_days(
            date.fromordinal(actual.toordinal() + 1),
            date.fromordinal(sealed.toordinal() - 1),
        )

    def _coverage(self, entry: dict[str, Any]) -> dict[str, list[str]]:
        """返回应核区间内已覆盖/缺段日期。巡查记录与补核签认都算覆盖。"""
        window = self._gap_window(entry)
        if not window:
            return {"covered": [], "missing": []}
        node_no = str(entry.get("节点编号", ""))
        logs = store.rows("daily_log")
        # 应核区间核验的是现场巡查：只认本节点已确认且监理签认的巡查记录；
        # 完工日志用于完工申报，不能替代巡查覆盖。
        patrol_days = {
            str(row.get("施工日期"))
            for row in logs
            if str(row.get("节点编号")) == node_no
            and row.get("记录类型") == "巡查记录"
            and row.get("status") == "已确认"
            and str(row.get("监理签认", "")).strip()
        }
        rechecks = store.rows("log_recheck")
        # 补核覆盖限定在同一结转编号家族（含其更正版本），不同结转不串用。
        recheck_days = {
            str(row.get("缺段日期"))
            for row in rechecks
            if str(row.get("节点编号")) == node_no
            and str(row.get("结转编号")) == str(entry.get("结转编号"))
            and row.get("status") == "补核完成"
        }
        covered = [day for day in window if day in patrol_days or day in recheck_days]
        missing = [day for day in window if day not in covered]
        return {"covered": covered, "missing": missing}

    def _enrich(self, entry: dict[str, Any]) -> dict[str, Any]:
        """读时补全应核区间、缺段、可执行动作与放行依据，供两个页面直接展示。"""
        window = self._gap_window(entry)
        coverage = self._coverage(entry) if window else {"covered": [], "missing": []}
        entry["应核区间"] = "、".join(window)
        entry["缺段日期"] = "、".join(coverage["missing"])
        entry["可执行动作"] = "、".join(self._available_actions(entry))
        if entry.get("状态说明") == "已放行":
            entry["放行依据"] = "缺段已补足，准予放行下一道工序"
        elif window and not coverage["missing"]:
            entry["放行依据"] = "应核区间已全部覆盖，可放行"
        elif window:
            entry["放行依据"] = f"缺段 {entry['缺段日期']} 未补足，不得放行"
        else:
            entry["放行依据"] = "封板后生成应核区间"
        return entry

    def _available_actions(self, entry: dict[str, Any]) -> list[str]:
        status = entry.get("状态说明")
        table = {
            "待确认": ["确认偏差", "撤回记录"],
            "已确认": ["办理封板", "撤回记录"],
            "已封板": ["更正结转", "同步补核"],
            "待复核确认": ["同步补核", "复核确认"],
            "复核完成": ["放行下一道工序", "更正结转"],
            "已放行": [],
            "已撤回": [],
            "已更正版本": [],
        }
        return table.get(status, [])

    def _set_state(self, entry: dict[str, Any], state: str, *, pending: bool = False) -> None:
        """同步业务状态与通用 status/pending 字段，列表过滤与概览统计均依赖后者。"""
        entry["状态说明"] = state
        entry["status"] = state
        entry["pending"] = pending

    def list_entries(self, **kwargs):
        items, total = super().list_entries(**kwargs)
        return [self._enrich(dict(row)) for row in items], total

    def get_entry(self, entry_id: int):
        entry = super().get_entry(entry_id)
        return self._enrich(dict(entry)) if entry else None

    # ---------- 登记 ----------
    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [f for f in self.REQUIRED_FIELDS if not str(values.get(f) or "").strip()]
        if missing:
            return None, missing
        planned = _parse_day(values.get("计划完工日"))
        declared = _parse_day(values.get("申报完工日"))
        if planned is None or declared is None:
            return None, ["计划完工日", "申报完工日"]
        rows = store.rows(self.MODULE)
        node_no = str(values.get("节点编号")).strip()
        open_family = [r for r in rows if r.get("节点编号") == node_no
                       and r.get("状态说明") not in ("已撤回", "已更正版本", "已放行")]
        if open_family:
            raise DomainError("该节点已有在办结转，重复提交原结转不能再派一次补核")
        entry_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        transfer_no = self._next_transfer_no(rows)
        entry = {
            "id": entry_id,
            "节点编号": node_no,
            "节点名称": str(values.get("节点名称")).strip(),
            "计划完工日": planned.isoformat(),
            "申报完工日": declared.isoformat(),
            "确认完工日": "",
            "偏差天数": "",
            "版本号": 1,
            "结转编号": transfer_no,
            "偏差依据号": self.basis_no(transfer_no, 1),
            "状态说明": "待确认",
            "封板日期": "",
            "应核区间": "",
            "缺段日期": "",
            "放行依据": "",
            "同步补核": "",
            "负责人": values.get("负责人") or "",
            "附注": values.get("附注") or "",
            "历史版本": [],
            "status": "待确认",
            "pending": True,
            "abnormal": False,
        }
        rows.append(entry)
        return entry, []

    def create_entry(self, values):
        with store.edit(self.MODULE):
            entry, missing = self._create_entry(values)
            if missing:
                return None, missing
            return entry, []

    # ---------- 动作流转 ----------
    def _run_action(self, entry_id: int, action: str, values: dict[str, Any] | None = None):
        values = values or {}
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action not in self.ACTION_RULES:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        if action not in self._available_actions(entry):
            return None, f"结转当前为{entry.get('状态说明')}，不能执行「{action}」"

        if action == "确认偏差":
            actual = _parse_day(values.get("确认完工日")) or _parse_day(entry.get("申报完工日"))
            planned = _parse_day(entry.get("计划完工日"))
            if actual is None or planned is None:
                return None, "确认完工日格式应为 YYYY-MM-DD"
            entry["确认完工日"] = actual.isoformat()
            entry["偏差天数"] = (actual - planned).days
            self._set_state(entry, "已确认")
            entry["abnormal"] = entry["偏差天数"] > 0
            return entry, f"已按 {actual.isoformat()} 确认偏差 {entry['偏差天数']} 天，依据 {entry['偏差依据号']}"

        if action == "办理封板":
            sealed = _parse_day(values.get("封板日期"))
            actual = _parse_day(entry.get("确认完工日"))
            if sealed is None:
                return None, "封板日期格式应为 YYYY-MM-DD"
            if actual is None or sealed < actual:
                return None, "封板日期不得早于实际完工日"
            entry["封板日期"] = sealed.isoformat()
            self._set_state(entry, "已封板")
            window = self._gap_window(entry)
            return entry, f"已按 {sealed.isoformat()} 封板，应核区间：{'、'.join(window) or '无'}"

        if action == "更正结转":
            new_actual = _parse_day(values.get("确认完工日"))
            if new_actual is None:
                return None, "更正完工日格式应为 YYYY-MM-DD"
            if new_actual.isoformat() == entry.get("确认完工日"):
                return None, "更正完工日与当前确认完工日相同，无需更正"
            rows = store.rows(self.MODULE)
            old_snapshot = {k: entry.get(k) for k in (
                "确认完工日", "偏差天数", "封板日期", "应核区间", "偏差依据号",
                "状态说明", "节点编号", "计划完工日",
            )}
            old_snapshot["更正原因"] = values.get("更正原因") or "项目经理更正实际完工日"
            history = list(entry.get("历史版本", [])) + [old_snapshot]
            entry["历史版本"] = history
            self._set_state(entry, "已更正版本")

            planned = _parse_day(entry.get("计划完工日"))
            new_version = int(entry.get("版本号", 1)) + 1
            transfer_no = entry["结转编号"]
            new_entry = dict(entry)
            new_entry["历史版本"] = list(history)
            new_entry["id"] = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            new_entry["版本号"] = new_version
            new_entry["偏差依据号"] = self.basis_no(transfer_no, new_version)
            new_entry["确认完工日"] = new_actual.isoformat()
            new_entry["偏差天数"] = (new_actual - planned).days
            # 板不能当作尚未盖上：新版本承接实际封板，重封日期可随后续补核更新。
            self._set_state(new_entry, "待复核确认", pending=True)
            new_entry["同步补核"] = ""
            new_entry["放行依据"] = ""
            new_entry["abnormal"] = new_entry["偏差天数"] > 0
            new_entry["附注"] = values.get("附注") or entry.get("附注") or ""
            rows.append(new_entry)
            return new_entry, (
                f"已生成新版本 {new_entry['偏差依据号']}：完工日 {new_actual.isoformat()}，"
                f"偏差 {new_entry['偏差天数']} 天；原版本 {old_snapshot['偏差依据号']} 留存可查"
            )

        if action == "同步补核":
            rechecks = [
                r for r in store.rows("log_recheck")
                if str(r.get("节点编号")) == str(entry.get("节点编号"))
                and str(r.get("结转编号")) == str(entry.get("结转编号"))
                and r.get("status") == "补核完成"
            ]
            if not rechecks:
                return None, "作业日志侧尚无补核完成的记录，无法同步节点复核"
            synced = [f"{r.get('补核编号')}（{r.get('缺段日期')}）" for r in rechecks]
            entry["同步补核"] = "；".join(synced)
            # 开板复验并重封时，以实际重封日期刷新封板信息。
            reseal_dates = [
                _parse_day(r.get("重封日期")) for r in rechecks if r.get("重封日期")
            ]
            reseal_dates = [d for d in reseal_dates if d is not None]
            if reseal_dates:
                entry["封板日期"] = max(reseal_dates).isoformat()
            coverage = self._coverage(entry)
            entry["缺段日期"] = "、".join(coverage["missing"])
            # 已封板结转首次同步即进入复核确认环节；更正后的新版本本就在该环节。
            self._set_state(entry, "待复核确认", pending=True)
            return entry, f"已同步 {len(synced)} 项补核到节点复核：{entry['同步补核']}"

        if action == "复核确认":
            coverage = self._coverage(entry)
            if not entry.get("同步补核"):
                return None, "尚未同步作业日志补核，不能办理复核确认"
            if coverage["missing"]:
                return None, f"缺段 {'、'.join(coverage['missing'])} 未补足，不能复核确认"
            self._set_state(entry, "复核完成")
            entry["缺段日期"] = ""
            return entry, (
                f"已按 {entry.get('确认完工日')}、偏差 {entry.get('偏差天数')} 天办理复核，"
                f"依据 {entry.get('偏差依据号')}"
            )

        if action == "放行下一道工序":
            coverage = self._coverage(entry)
            window = self._gap_window(entry)
            if window and coverage["missing"]:
                return None, (
                    f"缺段 {'、'.join(coverage['missing'])} 未补足，未补足缺段不得放行下一道工序"
                )
            open_recheck = [
                r for r in store.rows("log_recheck")
                if str(r.get("节点编号")) == str(entry.get("节点编号"))
                and str(r.get("结转编号")) == str(entry.get("结转编号"))
                and r.get("status") not in ("补核完成", "已撤回")
            ]
            if open_recheck:
                return None, "该节点仍有在办补核申请，不能放行下一道工序"
            self._set_state(entry, "已放行")
            entry["放行依据"] = (
                f"应核区间 {'、'.join(window) or '无'} 已全部覆盖，准予放行下一道工序"
            )
            return entry, "下一道工序已放行"

        # 撤回记录
        self._set_state(entry, "已撤回")
        return entry, f"{self.ENTITY}已撤回"
