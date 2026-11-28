"""预约演示 / 联系表单的线索捕获（官网 Contact 表单后端）。

客户在官网提交 → `POST /leads`：
1. **始终**追加存到 `artifacts/leads.jsonl`（持久卷，绝不丢线索，即便邮件没配也能事后取）；
2. 若配了 SMTP（.env）→ 发一封通知邮件到站主邮箱（收件人由 `FORESTCARBON_LEAD_NOTIFY` 配置），
   手机/邮箱即时收到。注意：官网前台当前**不展示任何邮箱**（企业邮箱未开通，联系走电话/微信/表单），
   与此处的 SMTP 发信账号/收件箱完全独立——前台展不展示都不影响线索落盘与通知投递。

站主可 `GET /leads`（需登录）回看全部线索。公开 POST 端点做了字段长度上限防滥用。
邮件未配置时**告警但不报错**（线索已落盘，守"降级须告警"红线）。
"""
from __future__ import annotations

import json
import logging
import os
import smtplib
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth.guard import current_user

logger = logging.getLogger("forestcarbon.leads")
router = APIRouter(tags=["leads"])

# parents[4] = 仓库根（与 carbon_eye 一致）；容器内 = /app，artifacts 走持久卷 /app/artifacts，勿丢线索
_REPO_ROOT = Path(__file__).resolve().parents[4]
_LEADS_FILE = _REPO_ROOT / "artifacts" / "leads.jsonl"


class LeadIn(BaseModel):
    org: str = Field(min_length=1, max_length=200)         # 单位名称
    contact: str = Field(min_length=1, max_length=200)     # 联系人与联系方式
    project: str = Field(default="", max_length=300)       # 项目区域 / 面积
    message: str = Field(default="", max_length=2000)      # 备注（可选）
    source: str = Field(default="website", max_length=60)  # 来源标记


def _send_email(lead: dict) -> bool:
    """据 .env 的 SMTP 配置把线索发到站主邮箱。未配置→返回 False（上层告警）。

    .env 需要：FORESTCARBON_SMTP_HOST / _PORT / _USER / _PASSWORD（口令=邮箱授权码，
    非登录密码，站主自行填入，助手不经手），FORESTCARBON_LEAD_NOTIFY（收件邮箱，缺省=SMTP_USER）。
    """
    host = os.getenv("FORESTCARBON_SMTP_HOST", "").strip()
    user = os.getenv("FORESTCARBON_SMTP_USER", "").strip()
    password = os.getenv("FORESTCARBON_SMTP_PASSWORD", "").strip()
    if not (host and user and password):
        return False
    port = int(os.getenv("FORESTCARBON_SMTP_PORT", "465") or "465")
    notify = os.getenv("FORESTCARBON_LEAD_NOTIFY", "").strip() or user

    msg = EmailMessage()
    msg["Subject"] = f"【官网线索】{lead['org']} 预约演示 / 咨询"
    msg["From"] = user
    msg["To"] = notify
    msg.set_content(
        "官网收到一条新的预约/咨询线索：\n\n"
        f"单位名称：{lead['org']}\n"
        f"联系人与联系方式：{lead['contact']}\n"
        f"项目区域/面积：{lead.get('project') or '（未填）'}\n"
        f"备注：{lead.get('message') or '（无）'}\n"
        f"来源：{lead.get('source')}\n"
        f"时间：{lead['ts']}\n"
        f"编号：{lead['id']}\n"
    )
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=20) as s:
                s.login(user, password)
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=20) as s:
                s.starttls()
                s.login(user, password)
                s.send_message(msg)
        return True
    except Exception as e:  # noqa: BLE001  邮件失败不阻断（线索已落盘），仅告警
        logger.warning("线索邮件发送失败（线索已存盘，不影响）：%s", e)
        return False


@router.post("/leads")
def create_lead(lead: LeadIn) -> dict:
    """接收官网预约/联系线索：始终存盘 + 尽力邮件通知站主。公开端点。"""
    rec = {
        "id": uuid.uuid4().hex[:12],
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **lead.model_dump(),
    }
    try:
        _LEADS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with _LEADS_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception as e:  # noqa: BLE001
        logger.error("线索落盘失败：%s", e)
        raise HTTPException(status_code=500, detail="提交失败，请稍后重试或直接电话/微信联系") from e

    emailed = _send_email(rec)
    if not emailed:
        logger.warning("线索 %s 已存盘但未发邮件（SMTP 未配置或发送失败）——请在 .env 配 FORESTCARBON_SMTP_*",
                       rec["id"])
    return {"ok": True, "id": rec["id"], "emailed": emailed}


@router.get("/leads")
def list_leads(limit: int = 100, _user=Depends(current_user)) -> dict:
    """回看已收到的线索（需登录）。站主即使没配邮件也能在此取全部线索。"""
    if not _LEADS_FILE.is_file():
        return {"leads": [], "total": 0}
    lines = _LEADS_FILE.read_text(encoding="utf-8").splitlines()
    items = [json.loads(x) for x in lines if x.strip()]
    items.reverse()   # 最新在前
    return {"leads": items[: max(1, min(limit, 500))], "total": len(items)}
