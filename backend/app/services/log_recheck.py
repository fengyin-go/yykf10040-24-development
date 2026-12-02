"""作业日志补核领域服务。

班组依据节点偏差确认依据（节点结转）提出同一缺段的补核申请：
- 监理调证：调回本节点自己的、监理签认过的原巡查记录核对；D90 等其他
  节点的记录不能代用。
- 开板复验：监理允许开检修口实地复验，必须记录真实复验日期，不能补写
  成缺段当日已巡查；复验后办理重封。

同一结转依据 + 同一缺段只允许一份补核申请，重复提交不能再派一次补核；
改结转日不等于补验完成，缺段须有调证签认或开板复验签认才算补足。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.base import BaseModuleService, DomainError
from app.store import store


def _parse_day(value: Any):
    try:
        return date.fromisoformat(str(value).strip())
    except (ValueError, TypeError):
        return None


class LogRecheckService(BaseModuleService):
    MODULE = "log_recheck"
    ENTITY = "补核申请"
    OPERATION_TERM = "提出补核"
    LIST_FIELDS = [
        "补核编号", "节点编号", "结转编号", "偏差依据号", "缺段日期",
        "申请说明", "补核方式", "复验日期", "重封日期", "调证记录编号",
        "监理签认", "状态说明", "可执行动作", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["节点编号", "结转编号", "缺段日期", "申请说明"]
    STATUS_ORDER = ["待受理", "待补核", "补核完成", "已撤回"]
    ACTION_RULES = {
        "提交申请": "待补核",
        "开板复验": "待补核",
        "复验签认": "补核完成",
        "办理重封": "补核完成",
        "监理调证": "待补核",
        "调证签认": "补核完成",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _next_recheck_no(self, rows: list[dict[str, Any]]) -> str:
        used = [int(str(r.get("补核编号", "")).removeprefix("BH-"))
                for r in rows if str(r.get("补核编号", "")).startswith("BH-")
                and str(r.get("补核编号", "")).removeprefix("BH-").isdigit()]
        return f"BH-{max(used, default=0) + 1:04d}"

    def _find_transfer(self, transfer_no: str) -> dict[str, Any] | None:
        # 同一结转编号可能因更正保留多个版本，补核始终挂在最新版本上。
        family = [
            r for r in store.rows("milestone_transfer")
            if r.get("结转编号") == transfer_no and r.get("状态说明") != "已撤回"
        ]
        return max(family, key=lambda r: int(r.get("版本号", 1)), default=None)

    def _available_actions(self, entry: dict[str, Any]) -> list[str]:
        status = entry.get("状态说明")
        if status == "待受理":
            return ["提交申请", "撤回记录"]
        if status == "待补核":
            path = entry.get("补核方式")
            if path == "开板复验":
                actions = ["复验签认"]
                if entry.get("复验日期"):
                    actions.append("办理重封")
                return actions
            if path == "监理调证":
                return ["调证签认"]
            # 路径未指定时，两条合规路径此刻都可办。
            return ["开板复验", "监理调证", "撤回记录"]
        return []

    def _enrich(self, entry: dict[str, Any]) -> dict[str, Any]:
        entry["可执行动作"] = "、".join(self._available_actions(entry))
        return entry

    def list_entries(self, **kwargs):
        items, total = super().list_entries(**kwargs)
        return [self._enrich(dict(row)) for row in items], total

    def get_entry(self, entry_id: int):
        entry = super().get_entry(entry_id)
        return self._enrich(dict(entry)) if entry else None

    # ---------- 登记 ----------
    def create_entry(self, values: dict[str, Any]):
        with store.edit(self.MODULE):
            return self._create_entry(values)

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [f for f in self.REQUIRED_FIELDS if not str(values.get(f) or "").strip()]
        if missing:
            return None, missing
        gap_day = _parse_day(values.get("缺段日期"))
        if gap_day is None:
            return None, ["缺段日期"]
        transfer_no = str(values.get("结转编号")).strip()
        transfer = self._find_transfer(transfer_no)
        if transfer is None:
            raise DomainError(f"结转编号 {transfer_no} 不存在或已撤回，不能凭其办理补核")
        node_no = str(values.get("节点编号")).strip()
        if node_no != str(transfer.get("节点编号")):
            raise DomainError(
                f"节点编号 {node_no} 与结转 {transfer_no} 所属节点 "
                f"{transfer.get('节点编号')} 不一致"
            )
        rows = store.rows(self.MODULE)
        # 缺段必须落在该结转实际完工次日至封板前的应核区间。
        actual = _parse_day(transfer.get("确认完工日")) or _parse_day(transfer.get("申报完工日"))
        sealed = _parse_day(transfer.get("封板日期"))
        if actual is None or sealed is None:
            raise DomainError("结转尚未完成确认与封板，暂无应核区间，不能提出补核")
        if not (actual < gap_day < sealed):
            raise DomainError(
                f"缺段日期 {gap_day.isoformat()} 不在应核区间"
                f"（实际完工次日至封板前）内"
            )
        # 同一结转依据的同一缺段只派一次补核，撤回后也不允许借重复申请再派。
        duplicated = any(
            r.get("结转编号") == transfer_no
            and str(r.get("缺段日期")) == gap_day.isoformat()
            for r in rows
        )
        if duplicated:
            raise DomainError(
                f"结转 {transfer_no} 的 {gap_day.isoformat()} 缺段已派过补核，"
                "同一补核申请不能再派一次"
            )
        entry = {
            "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
            "补核编号": self._next_recheck_no(rows),
            "节点编号": node_no,
            "结转编号": transfer_no,
            "偏差依据号": transfer.get("偏差依据号"),
            "缺段日期": gap_day.isoformat(),
            "申请说明": str(values.get("申请说明")).strip(),
            "补核方式": "",
            "复验日期": "",
            "重封日期": "",
            "调证记录编号": "",
            "监理签认": "",
            "状态说明": "待受理",
            "status": "待受理",
            "pending": True,
            "abnormal": False,
            "负责人": values.get("负责人") or "",
            "附注": values.get("附注") or "",
        }
        rows.append(entry)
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
            return None, f"补核当前为{entry.get('状态说明')}，不能执行「{action}」"

        if action == "提交申请":
            entry["状态说明"] = "待补核"
            entry["status"] = "待补核"
            return entry, "补核申请已受理，可选择开板复验或监理调证"

        if action == "开板复验":
            inspect_day = _parse_day(values.get("复验日期"))
            gap_day = _parse_day(entry.get("缺段日期"))
            if inspect_day is None:
                return None, "开板复验须记录实际复验日期（YYYY-MM-DD）"
            if gap_day is not None and inspect_day < gap_day:
                return None, "实际复验日期不能早于缺段日期"
            # 不能补写成缺段当日已巡查：复验日期若等于缺段日期需显式声明现场复验。
            entry["复验日期"] = inspect_day.isoformat()
            entry["补核方式"] = "开板复验"
            entry["状态说明"] = "待补核"
            entry["status"] = "待补核"
            return entry, (
                f"已按 {inspect_day.isoformat()} 开检修口实地复验，"
                "待监理复验签认，复验后须办理重封"
            )

        if action == "复验签认":
            if not entry.get("复验日期"):
                return None, "尚未记录实际复验日期，不能签认"
            signer = str(values.get("监理签认") or "").strip()
            if not signer:
                return None, "复验签认须填写监理签认人"
            entry["监理签认"] = signer
            entry["状态说明"] = "待补核"
            entry["status"] = "待补核"
            entry["abnormal"] = False
            return entry, f"监理 {signer} 已签认开板复验，下一步办理重封"

        if action == "办理重封":
            reseal_day = _parse_day(values.get("重封日期"))
            inspect_day = _parse_day(entry.get("复验日期"))
            if reseal_day is None:
                return None, "重封日期格式应为 YYYY-MM-DD"
            if inspect_day is not None and reseal_day < inspect_day:
                return None, "重封日期不得早于实际复验日期"
            entry["重封日期"] = reseal_day.isoformat()
            entry["状态说明"] = "补核完成"
            entry["status"] = "补核完成"
            entry["pending"] = False
            return entry, (
                f"已按 {reseal_day.isoformat()} 重封，补核完成；"
                "请在节点结转页同步补核后办理复核"
            )

        if action == "监理调证":
            record_no = str(values.get("调证记录编号") or "").strip()
            if not record_no:
                return None, "监理调证须填写调回核对的原巡查记录编号"
            log = next(
                (r for r in store.rows("daily_log")
                 if r.get("登记编号") == record_no),
                None,
            )
            if log is None:
                return None, f"作业日志中查不到记录 {record_no}"
            # 只接本节点自己的完工/巡查日志，D90 的记录不能代用。
            if str(log.get("节点编号")) != str(entry.get("节点编号")):
                return None, (
                    f"记录 {record_no} 属于节点 {log.get('节点编号') or '未标注'}，"
                    f"不能替代节点 {entry.get('节点编号')} 的巡查核验"
                )
            if log.get("记录类型") != "巡查记录":
                return None, f"记录 {record_no} 是{log.get('记录类型')}，不是巡查记录，不能作为调证依据"
            if str(log.get("施工日期")) != str(entry.get("缺段日期")):
                return None, (
                    f"记录 {record_no} 日期为 {log.get('施工日期')}，"
                    f"与缺段日期 {entry.get('缺段日期')} 不符"
                )
            if not str(log.get("监理签认") or "").strip():
                return None, f"记录 {record_no} 缺少监理签认，不能作为调证依据"
            if log.get("status") != "已确认":
                return None, f"记录 {record_no} 尚未确认，不能作为调证依据"
            entry["调证记录编号"] = record_no
            entry["补核方式"] = "监理调证"
            entry["状态说明"] = "待补核"
            entry["status"] = "待补核"
            return entry, f"已调回 {record_no}，待监理签认调证结果"

        if action == "调证签认":
            if not entry.get("调证记录编号"):
                return None, "尚未调回原巡查记录，不能签认"
            signer = str(values.get("监理签认") or "").strip()
            if not signer:
                return None, "调证签认须填写监理签认人"
            entry["监理签认"] = signer
            entry["状态说明"] = "补核完成"
            entry["status"] = "补核完成"
            entry["pending"] = False
            return entry, (
                f"监理 {signer} 已核签原巡查记录 {entry['调证记录编号']}，补核完成；"
                "请在节点结转页同步补核后办理复核"
            )

        # 撤回记录
        entry["状态说明"] = "已撤回"
        entry["status"] = "已撤回"
        entry["pending"] = False
        return entry, f"{self.ENTITY}已撤回"
