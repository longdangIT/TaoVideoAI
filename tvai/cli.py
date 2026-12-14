"""CLI để Agent (Claude Code) điều khiển quy trình: python -m tvai <lệnh> ...

Mã thoát: 0 = xong, 1 = lỗi dùng lệnh/dữ liệu, 2 = bị chặn (cần người duyệt / hết ngân sách),
3 = lỗi từ nhà cung cấp.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from . import media
from .config import CONSISTENCY_PREFIX
from .project import (
    AVATAR_VIEW,
    DEFAULT_ASPECT,
    DEFAULT_VIEWS,
    VIEW_ASPECT,
    Project,
    ProjectError,
    keep_attempt,
    now,
    write_json,
)
from .providers import GenRequest, ProviderError, get_provider


class Blocked(Exception):
    """Cần người dùng quyết định trước khi đi tiếp."""


# Kiểu chuyển cảnh -> quyết định khung đầu và ảnh tham chiếu (xem cmd_render).
TRANSITIONS = {
    "continue": "nối liền: máy quay chưa tắt, quay tiếp từ khung cuối cảnh trước (chỉ render video)",
    "cut": "cắt sang góc khác trong CÙNG cảnh: tạo khung đầu mới, gửi kèm khung cuối cảnh trước làm tham chiếu",
    "scene_change": "đổi cảnh / địa điểm: khung đầu mới, không dùng khung cuối",
    "time_skip": "nhảy thời gian: khung đầu mới, không dùng khung cuối",
    "flashback": "hồi tưởng: khung đầu mới, được dùng phiên bản khác state.json",
    "parallel": "tuyến song song ở nơi khác: khung đầu mới, được dùng phiên bản khác state.json",
}
VERSION_EXEMPT = {"flashback", "parallel"}
REVIEW_MODES = {
    "manual": "Duyệt thủ công: mỗi ảnh nhân vật/bối cảnh và mỗi video cảnh dừng lại chờ người dùng duyệt",
    "auto": "Tự duyệt: ảnh và video cảnh tạo xong được duyệt ngay; người dùng xem bản dựng cuối và báo lỗi sau",
}


# ============================================================== helpers
def _p(msg: str = "") -> None:
    print(msg, flush=True)


def _budget_check(p: Project, cost: float) -> None:
    left = p.budget_left()
    if cost > left:
        raise Blocked(
            f"Hết ngân sách: cần {cost:g} credit nhưng chỉ còn {left:g}/{p.meta['budget']['max_credits']:g}. "
            "Hỏi người dùng có nâng ngân sách không (python -m tvai approve <slug> budget <số>)."
        )


def _generate(p: Project, req: GenRequest, ledger_info: dict) -> Path:
    provider = get_provider(p.meta["provider"])
    cost = provider.estimate_cost(req.kind)
    _budget_check(p, cost)
    try:
        res = provider.generate(req)
    except ProviderError as e:
        # Không rõ đã bị trừ credit chưa -> ghi theo ước tính cho an toàn.
        p.record({
            **ledger_info, "provider": provider.name, "kind": req.kind,
            "cost": cost if e.charged_unknown else 0, "uncertain": e.charged_unknown,
            "error": e.code, "detail": str(e)[:300],
        })
        raise
    p.record({
        **ledger_info, "provider": provider.name, "kind": req.kind, "cost": res.cost,
        "task_id": res.task_id, "server": res.server_node,
        "remaining_credits": res.remaining_credits, "file": str(res.path.relative_to(p.dir)),
    })
    return res.path


def _describe_request(req: GenRequest, p: Project) -> None:
    rel = lambda x: str(x.relative_to(p.dir)) if x.is_relative_to(p.dir) else str(x)  # noqa: E731
    _p(f"  mode={req.kind} aspect={req.aspect_ratio}")
    _p(f"  file (khung đầu): {rel(req.first_frame) if req.first_frame else '-'}")
    for r in req.references:
        _p(f"  reference_files: {rel(r)}")
    _p(f"  prompt: {req.prompt}")


# ============================================================== project
def cmd_new_project(a) -> int:
    p = Project.create(a.slug, a.title, a.provider, a.aspect, a.budget)
    _p(f"Đã tạo dự án {p.dir}")
    _p("Bước tiếp: viết story/bible.md và story/outline.md, rồi chờ người dùng duyệt outline.")
    return 0


def cmd_status(a) -> int:
    p = Project(a.slug)
    m = p.meta
    b = m["budget"]
    ap = m["approvals"]
    _p(f"# {m['title']} ({p.slug}) — provider: {m['provider']}, khung hình {m['aspect_ratio']}")
    _p(f"Outline: {'✅ đã duyệt' if ap['outline'] else '❌ chưa duyệt'}"
       f" | Checkpoint: {('mỗi ' + str(b['checkpoint_every_shots']) + ' cảnh') if b['checkpoint_every_shots'] else 'tắt'}"
       f" | Bản cuối: {'✅' if ap.get('final') else '—'}")
    _p(f"Ngân sách: đã dùng {p.spent():g} / {b['max_credits']:g} credit (còn {p.budget_left():g})"
       f" | Agent tự tạo lại: {b['max_retries_per_stage']} lần (thêm lượt khi người dùng báo lỗi)")
    _p(f"Chế độ duyệt: {p.review_mode} — {REVIEW_MODES[p.review_mode]}")
    nv = (m.get("audio", {}).get("narrator_voice") or "").strip()
    _p(f"Giọng dẫn truyện: {nv if nv else '— chưa đặt (chỉ cần nếu có narration)'}")

    blockers: list[str] = []
    if not ap["outline"]:
        blockers.append("Chờ người dùng duyệt story/outline.md")
    for kind, title in (("character", "Nhân vật"), ("location", "Bối cảnh")):
        assets = p.list_assets(kind)
        _p(f"\n## {title}")
        if not assets:
            _p("  (chưa có)")
        for asset in assets:
            parts = []
            for v in asset["versions"]:
                missing = p.missing_views(kind, asset["id"], v["id"])
                mark = "✅" if v.get("approved") else ("🖼️ chờ duyệt" if not missing else f"thiếu ảnh: {','.join(missing)}")
                parts.append(f"{v['id']} {mark}")
                if not v.get("approved") and not missing:
                    blockers.append(f"Chờ người dùng duyệt ảnh {kind} {asset['id']}/{v['id']}")
            voice = ""
            if kind == "character":
                voice = " | giọng: " + ("✅" if (asset.get("voice") or "").strip() else "❌ chưa có")
            _p(f"- {asset['id']} ({asset.get('name', '')}): " + (" | ".join(parts) or "chưa có phiên bản") + voice)

    st = p.state()
    _p("\n## Trạng thái truyện (story/state.json)")
    _p(f"Hồi {st.get('act')} — {st.get('story_time', '')}")
    if st.get("summary_so_far"):
        _p(f"Tóm tắt: {st['summary_so_far']}")
    for cid, c in st.get("characters", {}).items():
        _p(f"- {cid}: " + ", ".join(f"{k}={v}" for k, v in c.items()))
    if st.get("open_threads"):
        _p("Tuyến truyện đang mở: " + "; ".join(map(str, st["open_threads"])))
    if st.get("next_beat_hint"):
        _p(f"Gợi ý nhịp tiếp: {st['next_beat_hint']}")

    ids = p.shot_ids()
    done = p.done_shots()
    _p(f"\n## Cảnh: {len(done)} xong / {len(ids)} đã lập")
    for sid in ids[-a.last:]:
        s = p.load_shot(sid)
        _p(f"- {sid} [{s.get('status')}] ({s.get('transition') or '?'}) {s.get('beat', '')}"
           + (f" — {s['summary']}" if s.get("summary") else ""))
    unfinished = [s for s in ids if p.load_shot(s).get("status") not in ("done", "dropped")]
    if unfinished:
        _p(f"Cảnh đang dở: {', '.join(unfinished)}")
    for sid in unfinished:
        s = p.load_shot(sid)
        if s.get("status") == "video_ready" and not s.get("approved"):
            blockers.append(f"Chờ người dùng xem video cảnh {sid}: {p.shot_dir(sid) / 'video.mp4'}")
        elif s.get("status") == "video_ready" and s.get("approved"):
            _p(f"Cảnh {sid} đã được duyệt → cập nhật state.json rồi commit-shot")
        elif s.get("status") == "needs_redo" and s.get("feedback"):
            _p(f"Cảnh {sid} cần làm lại, góp ý: {s['feedback'][-1]['note']}")
    every = b["checkpoint_every_shots"]
    if every and len(done) - ap.get("checkpoint_done_count", 0) >= every:
        blockers.append(f"Checkpoint: đã xong {every} cảnh kể từ lần duyệt trước, chờ người dùng xem")

    _p("\n## Việc đang chặn")
    _p("\n".join(f"- {x}" for x in blockers) if blockers else "- Không có")
    return 0


def cmd_balance(a) -> int:
    provider = get_provider(Project(a.slug).meta["provider"] if a.slug else "tmtools")
    _p(f"Số dư {provider.name}: {provider.balance()}")
    return 0


def cmd_history(a) -> int:
    provider = get_provider(Project(a.slug).meta["provider"] if a.slug else "tmtools")
    _p(json.dumps(provider.history(a.limit), ensure_ascii=False, indent=2)[:8000])
    return 0


# ============================================================== assets
def cmd_new_asset(a) -> int:
    p = Project(a.slug)
    d = p.asset_dir(a.kind, a.id)
    if (d / "asset.json").exists():
        raise ProjectError(f"{a.kind} '{a.id}' đã có")
    asset = {
        "id": a.id, "kind": a.kind, "name": a.name or a.id,
        "role": "", "description": "", "versions": [], "created": now(),
    }
    if a.kind == "character":
        # Hồ sơ giọng (tiếng Anh), chèn y nguyên vào mọi cảnh nhân vật nói để giữ giọng đồng nhất.
        # Phiên bản nào đổi giọng (già đi, bị thương ở cổ...) thì điền "voice" trong phiên bản đó.
        asset["voice"] = ""
    p.save_asset(a.kind, asset)
    _p(f"Đã tạo {d / 'asset.json'}. Thêm phiên bản đầu: python -m tvai new-version {a.slug} {a.kind} {a.id} v1_...")
    return 0


def cmd_new_version(a) -> int:
    p = Project(a.slug)
    asset = p.load_asset(a.kind, a.id)
    if any(v["id"] == a.version for v in asset["versions"]):
        raise ProjectError(f"Phiên bản '{a.version}' đã có")
    if a.base:
        p.version(a.kind, a.id, a.base)  # kiểm tra tồn tại
    asset["versions"].append({
        "id": a.version,
        "label": "",
        "description": "",  # mô tả ngoại hình đầy đủ của phiên bản này
        "base_version": a.base,
        "from_shot": a.from_shot,
        "aspect_ratio": DEFAULT_ASPECT[a.kind],
        "prompts": {view: "" for view in DEFAULT_VIEWS[a.kind]},
        "approved": False,
        "created": now(),
    })
    p.save_asset(a.kind, asset)
    _p(f"Đã thêm {a.kind} {a.id}/{a.version}. Điền description, prompts trong asset.json rồi chạy gen-asset.")
    return 0


def cmd_gen_asset(a) -> int:
    p = Project(a.slug)
    if not p.meta["approvals"]["outline"]:
        raise Blocked("Outline chưa được duyệt — chưa được tạo ảnh.")
    v = p.version(a.kind, a.id, a.version)
    if v.get("approved"):
        raise Blocked("Phiên bản này đã duyệt nên không sửa nữa. Cần khác đi thì tạo phiên bản mới (new-version --from).")
    views = a.views.split(",") if a.views else p.missing_views(a.kind, a.id, a.version)
    if not views:
        _p("Đủ ảnh rồi. Muốn làm lại góc nào thì dùng --views front,side ...")
        return 0
    vdir = p.asset_dir(a.kind, a.id) / a.version
    for view in views:
        prompt = (v["prompts"].get(view) or "").strip()
        if not prompt:
            raise ProjectError(f"Chưa có prompt cho góc '{view}' trong asset.json")
        own = [x for x in p.version_images(a.kind, a.id, a.version) if x.stem != view]
        base = p.version_images(a.kind, a.id, v["base_version"]) if v.get("base_version") else []
        refs = own + base
        first = Path(a.seed_image) if a.seed_image else (refs.pop(0) if refs else None)
        n = len(list((vdir / "_attempts").glob(f"{view}_*.png"))) + 1
        out = vdir / "_attempts" / f"{view}_{n:02d}.png"
        aspect = VIEW_ASPECT.get(view) or v.get("aspect_ratio", "16:9")
        req = GenRequest("image", prompt, out, first, refs, aspect)
        _p(f"→ Tạo {a.kind} {a.id}/{a.version}/{view} (lần {n})")
        _describe_request(req, p)
        if a.dry_run:
            continue
        path = _generate(p, req, {"stage": "asset", "asset": f"{a.kind}/{a.id}/{a.version}/{view}"})
        keep_attempt(path, vdir / f"{view}.png")
        _p(f"  ✓ Xem ảnh: {vdir / f'{view}.png'}")
    if not a.dry_run:
        _asset_complete(p, a.kind, a.id, a.version)
    return 0


def _asset_complete(p: Project, kind: str, aid: str, version: str) -> None:
    """Phiên bản đã đủ ảnh: chế độ auto thì tự duyệt, không thì dừng chờ người dùng."""
    if p.missing_views(kind, aid, version):
        return
    if p.review_mode == "auto":
        asset = p.load_asset(kind, aid)
        for x in asset["versions"]:
            if x["id"] == version:
                x["approved"], x["approved_at"], x["approved_by"] = True, now(), "auto"
        p.save_asset(kind, asset)
        p.auto_approve(f"asset {kind}/{aid}/{version}")
        p.save_meta()
        _p("Đủ ảnh. Chế độ tự duyệt: đã duyệt phiên bản này.")
    else:
        _p("Đủ ảnh. DỪNG LẠI cho người dùng duyệt (approve asset ...).")


# ============================================================== shots
def cmd_new_shot(a) -> int:
    p = Project(a.slug)
    ids = p.shot_ids()
    unfinished = [s for s in ids if p.load_shot(s).get("status") not in ("done", "dropped")]
    if unfinished and not a.force:
        raise Blocked(f"Còn cảnh chưa xong: {', '.join(unfinished)}. Làm xong (commit-shot) hoặc bỏ (status=dropped) trước.")
    sid = f"{(int(ids[-1]) + 1) if ids else 1:03d}"
    st = p.state()
    prev = p.load_shot(ids[-1]) if ids else None
    location = dict(prev["location"]) if prev else {"id": "", "version": ""}
    if location.get("id") in st.get("locations", {}):
        location["version"] = st["locations"][location["id"]].get("version", location["version"])
    shot = {
        "id": sid,
        "status": "planned",
        "created": now(),
        "beat": "",  # một dòng: cảnh này là gì
        "duration_sec": 10,
        "location": location,
        "characters": [
            {"id": cid, "version": c.get("version", ""), "action": ""}
            for cid, c in st.get("characters", {}).items()
        ],
        "camera": "",
        "lighting": "",
        # Âm thanh (bắt buộc ambience). CLI tự ghép thành đoạn "Audio: ..." cuối video_prompt.
        "ambience": "",  # tiếng môi trường/hiệu ứng, tiếng Anh: "light rain on tin roof, distant thunder"
        "dialogue": [],  # [{"speaker": "minh", "line": "lời thoại", "delivery": "whispers, trembling"}]
        "narration": "",  # lời người dẫn truyện (giọng lấy từ project.json audio.narrator_voice)
        # BẮT BUỘC chọn: continue | cut | scene_change | time_skip | flashback | parallel
        "transition": "",
        "consistency_prefix": True,
        "keyframe_prompt": "",
        "video_prompt": "",
        "transforms": [],  # [{"kind":"character","id":"minh","to_version":"v2_...","change":"..."}]
        "attempts": {"keyframe": 0, "video": 0},
        "extra_attempts": {"keyframe": 0, "video": 0},
        "summary": "",
    }
    p.save_shot(shot)
    _p(f"Đã lập cảnh {sid}: {p.shot_dir(sid) / 'shot.json'}")
    _p("Đã điền sẵn nhân vật/bối cảnh theo state.json — xoá ai không xuất hiện, điền phần còn lại.")
    _p("Phải chọn transition:\n" + "\n".join(f"  {k}: {v}" for k, v in TRANSITIONS.items()))
    return 0


def _shot_blockers(p: Project, shot: dict) -> list[str]:
    out = []
    if not p.meta["approvals"]["outline"]:
        out.append("Outline chưa được duyệt")
    items = [("character", c) for c in shot.get("characters", [])]
    if shot.get("location", {}).get("id"):
        items.append(("location", shot["location"]))
    for kind, it in items:
        try:
            v = p.version(kind, it["id"], it["version"])
        except ProjectError as e:
            out.append(str(e))
            continue
        if not v.get("approved"):
            out.append(f"{kind} {it['id']}/{it['version']} chưa được người dùng duyệt")
    every = p.meta["budget"]["checkpoint_every_shots"]
    if every and len(p.done_shots()) - p.meta["approvals"].get("checkpoint_done_count", 0) >= every:
        out.append(f"Đến checkpoint ({every} cảnh) — chờ người dùng xem rồi approve checkpoint")
    return out


def _version_mismatches(p: Project, shot: dict) -> list[str]:
    """Phiên bản dùng trong cảnh phải khớp state.json, trừ cảnh hồi tưởng / song song."""
    if shot.get("transition") in VERSION_EXEMPT:
        return []
    st = p.state()
    out = []
    for c in shot.get("characters", []):
        cur = st.get("characters", {}).get(c["id"], {}).get("version")
        if cur and c.get("version") != cur:
            out.append(f"nhân vật {c['id']}: cảnh dùng {c.get('version')} nhưng state.json đang là {cur}")
    loc = shot.get("location", {})
    cur = st.get("locations", {}).get(loc.get("id"), {}).get("version") if loc.get("id") else None
    if cur and loc.get("version") != cur:
        out.append(f"bối cảnh {loc['id']}: cảnh dùng {loc.get('version')} nhưng state.json đang là {cur}")
    return out


def _voice(p: Project, char_id: str, version_id: str | None) -> str:
    asset = p.load_asset("character", char_id)
    if version_id:
        for v in asset["versions"]:
            if v["id"] == version_id and (v.get("voice") or "").strip():
                return v["voice"].strip()
    return (asset.get("voice") or "").strip()


def _audio_block(p: Project, shot: dict) -> str:
    """Đoạn âm thanh cuối video_prompt: tiếng môi trường, ai nói, giọng thế nào, nói gì.

    Giọng lấy y nguyên từ hồ sơ (asset.json / project.json) để mọi cảnh mô tả cùng một giọng.
    """
    audio = p.meta.get("audio", {})
    lang = audio.get("dialogue_language", "Vietnamese")
    ambience = (shot.get("ambience") or "").strip()
    if not ambience:
        raise ProjectError("Thiếu 'ambience' (tiếng môi trường / hiệu ứng) trong shot.json — cảnh nào cũng phải có.")
    parts = [f"Ambient sound and effects: {ambience.rstrip('.')}."]

    in_shot = {c["id"]: c.get("version") for c in shot.get("characters", [])}
    state_chars = p.state().get("characters", {})
    words = 0
    for d in shot.get("dialogue", []):
        spk, line = (d.get("speaker") or "").strip(), (d.get("line") or "").strip()
        if not spk or not line:
            raise ProjectError("Mỗi dòng dialogue phải có 'speaker' và 'line'.")
        version = in_shot.get(spk) or state_chars.get(spk, {}).get("version")
        voice = _voice(p, spk, version)
        if not voice:
            raise ProjectError(f"Nhân vật '{spk}' chưa có hồ sơ giọng ('voice' trong characters/{spk}/asset.json).")
        name = p.load_asset("character", spk).get("name", spk)
        where = "" if spk in in_shot else ", off-screen"
        delivery = (d.get("delivery") or "").strip()
        parts.append(
            f'{name} ({voice}{where}) speaks in {lang}{", " + delivery if delivery else ""}: "{line}"'
        )
        words += len(line.split())

    narration = (shot.get("narration") or "").strip()
    if narration:
        nv = (audio.get("narrator_voice") or "").strip()
        if not nv:
            raise ProjectError("Cảnh có narration nhưng project.json chưa có audio.narrator_voice.")
        parts.append(f'Off-screen narrator voice-over ({nv}) in {lang}: "{narration}"')
        words += len(narration.split())

    if not shot.get("dialogue") and not narration:
        parts.append("No speech, no voice-over.")
    if words > 28:
        _p(f"  ⚠️ Lời nói/lời dẫn có {words} từ, có thể không vừa 10 giây (nên ≤ 25 từ).")
    return "Audio: " + " ".join(parts)


def _shot_refs(p: Project, shot: dict, stage: str) -> list[Path]:
    """Ảnh tham chiếu của cảnh: nhân vật (theo thứ tự trong shot.json) rồi bối cảnh.

    Avatar (cận mặt) của mọi nhân vật được xếp lên trước ảnh toàn thân để engine bám khuôn mặt.
    Riêng keyframe giữ ảnh đầu tiên là ảnh chính diện toàn thân của nhân vật đầu (làm 'file', như trước).
    """
    imgs = [p.version_images("character", c["id"], c["version"]) for c in shot.get("characters", [])]
    avatars = [x for group in imgs for x in group if x.stem == AVATAR_VIEW]
    bodies = [x for group in imgs for x in group if x.stem != AVATAR_VIEW]
    refs = bodies[:1] + avatars + bodies[1:] if stage == "keyframe" else avatars + bodies
    loc = shot.get("location", {})
    if loc.get("id"):
        refs += p.version_images("location", loc["id"], loc["version"])
    return refs


def cmd_render(a) -> int:
    p = Project(a.slug)
    shot = p.load_shot(a.shot)
    sd = p.shot_dir(a.shot)
    stage = a.stage
    if shot.get("status") == "done":
        raise Blocked(f"Cảnh {a.shot} đã commit. Muốn làm lại thì đặt status khác 'done' trong shot.json.")
    blockers = _shot_blockers(p, shot)
    if blockers:
        raise Blocked("Chưa được tạo cảnh này:\n- " + "\n- ".join(blockers))

    transition = shot.get("transition", "")
    if transition not in TRANSITIONS:
        raise ProjectError(
            f"transition='{transition}' không hợp lệ. Chọn một:\n"
            + "\n".join(f"  {k}: {v}" for k, v in TRANSITIONS.items())
        )
    mismatches = _version_mismatches(p, shot)
    if mismatches:
        raise ProjectError(
            "Phiên bản không khớp state.json:\n- " + "\n- ".join(mismatches)
            + "\nSửa shot.json, hoặc cập nhật state.json nếu truyện đã đổi, "
            "hoặc đặt transition=flashback/parallel nếu đúng là cảnh như vậy."
        )
    if transition == "continue" and stage == "keyframe":
        raise ProjectError("transition=continue nối thẳng từ khung cuối cảnh trước, không cần keyframe — render video luôn.")

    b = p.meta["budget"]
    allowed = 1 + b["max_retries_per_stage"] + shot.get("extra_attempts", {}).get(stage, 0)
    used = shot.get("attempts", {}).get(stage, 0)
    if used >= allowed:
        raise Blocked(
            f"Cảnh {a.shot} đã tạo {stage} {used}/{allowed} lần. Chỉ được tạo lại khi người dùng "
            f"xem và báo lỗi (reject-shot {a.slug} {a.shot} --note \"...\")."
        )

    prompt = (shot.get(f"{stage}_prompt") or "").strip()
    if not prompt:
        raise ProjectError(f"Chưa có {stage}_prompt trong shot.json")
    refs = _shot_refs(p, shot, stage)
    if shot.get("consistency_prefix", True) and refs:
        prompt = CONSISTENCY_PREFIX + prompt
    if stage == "video":
        # Âm thanh luôn lấy từ video: luôn ghép mô tả tiếng + người nói + giọng.
        prompt = f"{prompt.rstrip()}\n{_audio_block(p, shot)}"

    prev_id = p.previous_shot(a.shot)
    prev_last = p.shot_dir(prev_id) / "last.png" if prev_id else None

    def need_prev_last() -> Path:
        if not prev_last or not prev_last.exists():
            raise ProjectError(f"transition={transition} cần khung cuối cảnh trước, nhưng chưa có (cảnh đầu tiên thì dùng scene_change).")
        return prev_last

    first: Path | None = None
    if stage == "keyframe":
        # Khung đầu mới: ảnh tham chiếu đầu tiên (thường là mặt chính diện nhân vật) làm 'file'.
        first = refs.pop(0) if refs else None
        if transition == "cut":
            refs.append(need_prev_last())  # giữ ánh sáng, đồ vật, vị trí của cảnh đang diễn ra
        kind, ext = "image", "png"
    else:
        if transition == "continue":
            first = need_prev_last()
        else:
            first = sd / "keyframe.png"
            if not first.exists():
                raise ProjectError(f"transition={transition} cần ảnh khung đầu — chạy render {a.slug} {a.shot} keyframe trước.")
        kind, ext = "video", "mp4"

    out = sd / "attempts" / f"{stage}_{used + 1:02d}.{ext}"
    req = GenRequest(kind, prompt, out, first, refs, p.meta["aspect_ratio"])
    _p(f"→ Cảnh {a.shot} / {stage} (lần {used + 1}/{allowed})")
    _describe_request(req, p)
    if a.dry_run:
        return 0

    # Kiểm tra ngân sách TRƯỚC khi tính lượt, để bị chặn vì tiền không làm mất lượt.
    _budget_check(p, get_provider(p.meta["provider"]).estimate_cost(kind))
    shot.setdefault("attempts", {})[stage] = used + 1
    p.save_shot(shot)  # tính lượt ngay cả khi lỗi, để không vòng lặp tiêu credit
    path = _generate(p, req, {"stage": stage, "shot": a.shot})
    _finish_stage(p, a.slug, a.shot, shot, stage, path)
    return 0


def _finish_stage(p: Project, slug: str, shot_id: str, shot: dict, stage: str, path: Path) -> None:
    """Đưa kết quả một bước (file trong attempts/) thành file hiện hành của cảnh và đổi trạng thái."""
    sd = p.shot_dir(shot_id)
    if stage == "keyframe":
        keep_attempt(path, sd / "keyframe.png")
        shot["status"] = "keyframe_ready"
        _p(f"  ✓ Ảnh khung đầu: {sd / 'keyframe.png'}")
        _p(f"  Tiếp: python -m tvai render {slug} {shot_id} video")
    else:
        keep_attempt(path, sd / "video.mp4")
        media.last_frame(sd / "video.mp4", sd / "last.png")  # để cảnh sau nối tiếp
        shot["status"] = "video_ready"
        shot["approved"] = False
        _p(f"  ✓ Video: {sd / 'video.mp4'}")
        if p.review_mode == "auto":
            shot["approved"], shot["approved_at"], shot["approved_by"] = True, now(), "auto"
            p.auto_approve(f"shot {shot_id}")
            p.save_meta()
            _p("Chế độ tự duyệt: đã duyệt cảnh này. Tiếp: cập nhật state.json rồi commit-shot.")
        else:
            _p("⏸ DỪNG: chờ người dùng xem video. Đạt → approve shot. Lỗi → reject-shot kèm góp ý.")
    p.save_shot(shot)


FETCH_WINDOW_SEC = 900  # tác vụ phải được tạo trong khoảng này trước lúc ghi lỗi


def _parse_time(s: str) -> datetime:
    t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return t if t.tzinfo else t.astimezone()  # giờ không múi (ledger) = giờ máy


def cmd_fetch_task(a) -> int:
    """Lấy kết quả của tác vụ ĐÃ trừ credit nhưng CLI không nhận được (hết giờ chờ, mất kết nối...).
    Chỉ dùng cho lần tạo mới nhất của đúng cảnh/bước đó, khi lần đó ghi lỗi 'có thể đã bị trừ credit'.
    Không cấp lượt mới và không tốn thêm credit: ledger chỉ ghi thêm một dòng xác nhận (cost 0)."""
    p = Project(a.slug)
    if a.asset:
        parts = a.asset.strip("/").split("/")
        if len(parts) != 4 or parts[0] not in ("character", "location"):
            raise ProjectError("--asset phải có dạng character|location/<id>/<version>/<góc>, vd location/inn/v1/wide")
        akind, aid, aver, view = parts
        v = p.version(akind, aid, aver)
        if v.get("approved"):
            raise Blocked("Phiên bản này đã duyệt, không thay ảnh được.")
        stage, kind, label = "asset", "image", f"ảnh {a.asset}"
        entries = [e for e in p.ledger() if e.get("stage") == "asset" and e.get("asset") == a.asset]
        want = (v.get("prompts", {}).get(view) or "").strip()[:200]
    else:
        if not (a.shot and a.stage):
            raise ProjectError("Cần <NNN> <keyframe|video>, hoặc --asset kind/id/version/góc")
        shot = p.load_shot(a.shot)
        stage, kind = a.stage, "image" if a.stage == "keyframe" else "video"
        label = f"{stage} của cảnh {a.shot}"
        if shot.get("status") == "done":
            raise Blocked(f"Cảnh {a.shot} đã commit, không lấy kết quả thay vào được.")
        entries = [e for e in p.ledger() if e.get("shot") == a.shot and e.get("stage") == stage]
        want = (shot.get(f"{stage}_prompt") or "").strip()[:200]
    if not entries or not entries[-1].get("uncertain"):
        raise Blocked(
            f"Lần tạo {label} gần nhất không phải lỗi 'có thể đã bị trừ credit', "
            "nên không có gì để lấy về. fetch-task không dùng để tạo lại hay thay kết quả."
        )
    err = entries[-1]
    if any(e.get("task_id") == a.task for e in p.ledger()):
        raise Blocked(f"Tác vụ {a.task} đã được ghi trong ledger rồi.")

    provider = get_provider(p.meta["provider"])
    task = provider.find_task(a.task)
    if not task:
        raise ProjectError(f"Không thấy tác vụ {a.task} trong lịch sử {provider.name} (xem `python -m tvai history {a.slug}`).")
    if task.get("mode") and task["mode"] != kind:
        raise ProjectError(f"Tác vụ {a.task} là {task['mode']}, không phải {kind}.")
    status = str(task.get("status", "")).lower()
    if status in ("processing", "pending", "queued", "running"):
        raise ProviderError("not_ready", f"Tác vụ {a.task} vẫn đang chạy ({status}). Chờ thêm rồi chạy lại lệnh này.")
    if status not in ("completed", "success", "done"):
        raise ProjectError(f"Tác vụ {a.task} không thành công (status={status}): không có kết quả để lấy.")
    if task.get("created_at"):
        created, err_at = _parse_time(task["created_at"]), _parse_time(err["at"])
        lag = (err_at - created).total_seconds()
        if not -120 <= lag <= FETCH_WINDOW_SEC:
            raise ProjectError(
                f"Tác vụ {a.task} được tạo lúc {created.astimezone():%H:%M:%S}, không khớp lần lỗi lúc "
                f"{err_at:%H:%M:%S}: không phải tác vụ của lần tạo này."
            )
    if want and want not in str(task.get("prompt", "")):
        raise ProjectError(f"Prompt của tác vụ {a.task} không khớp prompt của {label}.")

    note = {"task_id": a.task, "resolves": err["at"], "charged": float(task.get("cost") or err.get("cost", 0)),
            "note": "lấy kết quả của lần lỗi trước; credit đã tính ở dòng lỗi đó"}
    if a.asset:
        vdir = p.asset_dir(akind, aid) / aver
        n = len(list((vdir / "_attempts").glob(f"{view}_*.png"))) + 1
        out = vdir / "_attempts" / f"{view}_{n:02d}.png"
        _p(f"→ Lấy kết quả tác vụ {a.task} cho {label} (không tốn thêm credit)")
        provider.download_task(task, out)
        p.record({"stage": "asset", "asset": a.asset, "provider": provider.name, "kind": kind, "cost": 0,
                  **note, "file": str(out.relative_to(p.dir))})
        keep_attempt(out, vdir / f"{view}.png")
        _p(f"  ✓ Xem ảnh: {vdir / f'{view}.png'}")
        _asset_complete(p, akind, aid, aver)
        return 0

    used = shot.get("attempts", {}).get(stage, 0)
    out = p.shot_dir(a.shot) / "attempts" / f"{stage}_{max(used, 1):02d}.{'png' if kind == 'image' else 'mp4'}"
    _p(f"→ Lấy kết quả tác vụ {a.task} cho cảnh {a.shot} / {stage} (lần {max(used, 1)}, không tốn thêm credit)")
    provider.download_task(task, out)
    p.record({"stage": stage, "shot": a.shot, "provider": provider.name, "kind": kind, "cost": 0,
              **note, "file": str(out.relative_to(p.dir))})
    _finish_stage(p, a.slug, a.shot, shot, stage, out)
    return 0


def cmd_reject_shot(a) -> int:
    """Ghi góp ý của người dùng và cấp thêm 1 lượt tạo lại. CHỈ chạy khi người dùng báo lỗi."""
    p = Project(a.slug)
    shot = p.load_shot(a.shot)
    reopened = False
    if shot.get("status") == "done":
        if p.review_mode != "auto":
            raise ProjectError(f"Cảnh {a.shot} đã chốt. Đặt lại status trong shot.json nếu thật sự muốn làm lại.")
        reopened = True
    stages = ["keyframe", "video"] if a.redo == "keyframe" else ["video"]
    extra = shot.setdefault("extra_attempts", {})
    for st in stages:
        extra[st] = extra.get(st, 0) + 1
    shot.setdefault("feedback", []).append({"at": now(), "redo": a.redo, "note": a.note})
    shot["status"] = "needs_redo"
    shot["approved"] = False
    p.save_shot(shot)
    with open(p.shot_dir(a.shot) / "review.md", "a", encoding="utf-8") as f:
        f.write(f"\n## {now()} — người dùng báo lỗi (làm lại từ {a.redo})\n{a.note}\n")
    _p(f"Đã ghi góp ý cho cảnh {a.shot}, cấp thêm 1 lượt cho: {', '.join(stages)}.")
    if reopened:
        nxt = [s for s in p.shot_ids() if s > a.shot]
        if nxt and p.load_shot(nxt[0]).get("transition") == "continue":
            _p(f"⚠️ Cảnh {nxt[0]} nối tiếp (continue) từ khung cuối cảnh này: làm lại cảnh {a.shot} thì cảnh {nxt[0]} "
               "có thể không còn khớp. Báo người dùng.")
    _p("Tiếp: sửa shot.json theo góp ý rồi render lại.")
    return 0


def cmd_commit_shot(a) -> int:
    p = Project(a.slug)
    shot = p.load_shot(a.shot)
    sd = p.shot_dir(a.shot)
    if not (sd / "video.mp4").exists():
        raise ProjectError("Cảnh chưa có video.mp4")
    if not shot.get("approved"):
        raise Blocked(f"Cảnh {a.shot} chưa được người dùng duyệt (approve {a.slug} shot {a.shot}).")
    shot["status"] = "done"
    shot["summary"] = a.summary
    shot["committed"] = now()
    p.save_shot(shot)
    write_json(sd / "state_after.json", p.state())  # ảnh chụp trạng thái để có thể quay lui
    with open(p.dir / "story" / "log.md", "a", encoding="utf-8") as f:
        f.write(f"\n## Cảnh {a.shot} — {shot.get('beat', '')}\n{a.summary}\n")
    _p(f"Đã commit cảnh {a.shot}. Nhớ: state.json phải được cập nhật TRƯỚC khi commit.")
    for t in shot.get("transforms", []):
        _p(f"⚠️ Cảnh này đổi {t.get('kind')} {t.get('id')} → {t.get('to_version')}: "
           "tạo phiên bản mới (new-version --from ... --from-shot) rồi DỪNG chờ duyệt.")
    return 0


def cmd_frames(a) -> int:
    video = Path(a.video)
    out = Path(a.out) if a.out else video.parent / f"{video.stem}_frames"
    frames = media.extract_frames(video, out, a.every)
    _p(f"Đã cắt {len(frames)} khung vào {out}")
    return 0


def cmd_assemble(a) -> int:
    p = Project(a.slug)
    done = p.done_shots()
    if a.range:
        lo, _, hi = a.range.partition("-")
        done = [s for s in done if lo <= s <= (hi or lo)]
    out = p.dir / "renders" / f"{p.slug}_{datetime.now():%Y%m%d_%H%M}.mp4"
    media.concat([p.shot_dir(s) / "video.mp4" for s in done], out)
    _p(f"Đã ghép {len(done)} cảnh: {out}")
    return 0


def cmd_export(a) -> int:
    """Xuất bản dựng của Studio (edit.json) thành phim, theo điểm cắt người dùng đã đặt."""
    from .studio import edit as ed
    from .studio import media_cache
    p = Project(a.slug)
    medias = {sid: m for sid in p.shot_ids() if (m := media_cache.prepare(p.shot_dir(sid)))}
    clips = ed.load(p, {sid: m["duration"] for sid, m in medias.items()})["clips"]
    out = Path(a.out) if a.out else ed.export_path(p)
    out.parent.mkdir(parents=True, exist_ok=True)
    ed.export(p, clips, {sid: m["has_audio"] for sid, m in medias.items()}, a.resolution, out)
    return 0


# ============================================================== approvals
def cmd_approve(a) -> int:
    """CHỈ chạy khi người dùng nói rõ là duyệt. Agent không tự duyệt."""
    p = Project(a.slug)
    t, args = a.target, a.args
    if t == "outline":
        p.meta["approvals"]["outline"] = True
        p.log_approval("outline")
    elif t == "asset":
        if len(args) != 3:
            raise ProjectError("Dùng: approve <slug> asset <character|location> <id> <version>")
        kind, aid, vid = args
        missing = p.missing_views(kind, aid, vid)
        if missing:
            raise ProjectError(f"Còn thiếu ảnh: {', '.join(missing)}")
        asset = p.load_asset(kind, aid)
        for v in asset["versions"]:
            if v["id"] == vid:
                v["approved"], v["approved_at"] = True, now()
        p.save_asset(kind, asset)
        p.log_approval(f"asset {kind}/{aid}/{vid}")
    elif t == "shot":
        if len(args) != 1:
            raise ProjectError("Dùng: approve <slug> shot <NNN>")
        shot = p.load_shot(args[0])
        if shot.get("status") != "video_ready":
            raise ProjectError(f"Cảnh {args[0]} chưa có video mới để duyệt (status={shot.get('status')})")
        shot["approved"], shot["approved_at"] = True, now()
        p.save_shot(shot)
        p.log_approval(f"shot {args[0]}")
    elif t == "checkpoint":
        p.meta["approvals"]["checkpoint_done_count"] = len(p.done_shots())
        p.log_approval(f"checkpoint at {len(p.done_shots())} shots")
    elif t == "retry":
        if len(args) != 2:
            raise ProjectError("Dùng: approve <slug> retry <shot> <keyframe|video>")
        shot = p.load_shot(args[0])
        shot.setdefault("extra_attempts", {})[args[1]] = shot.get("extra_attempts", {}).get(args[1], 0) + 1
        p.save_shot(shot)
        p.log_approval(f"retry {args[0]} {args[1]}")
    elif t == "budget":
        if len(args) != 1:
            raise ProjectError("Dùng: approve <slug> budget <tổng credit mới>")
        p.meta["budget"]["max_credits"] = float(args[0])
        p.log_approval(f"budget {args[0]}")
    elif t == "final":
        p.meta["approvals"]["final"] = True
        p.log_approval("final")
    else:
        raise ProjectError("Mục duyệt: outline | asset | shot | checkpoint | retry | budget | final")
    p.save_meta()
    _p(f"Đã ghi nhận duyệt: {t} {' '.join(args)}")
    return 0


def cmd_mode(a) -> int:
    """Xem / đổi chế độ duyệt. CHỈ đổi khi người dùng nói rõ trong chat (hoặc tự chọn trong Studio)."""
    p = Project(a.slug)
    if not a.mode:
        _p(f"Chế độ duyệt: {p.review_mode} — {REVIEW_MODES[p.review_mode]}")
        return 0
    if a.mode == p.review_mode:
        _p(f"Đã ở chế độ {a.mode}.")
        return 0
    p.meta["review_mode"] = a.mode
    p.log_approval(f"review_mode {a.mode}")
    p.save_meta()
    _p(f"Đã đổi chế độ duyệt: {a.mode} — {REVIEW_MODES[a.mode]}")
    if a.mode == "auto":
        # Những gì đã tạo xong mà đang chờ duyệt cũng được duyệt luôn.
        for sid in p.shot_ids():
            shot = p.load_shot(sid)
            if shot.get("status") == "video_ready" and not shot.get("approved"):
                shot["approved"], shot["approved_at"], shot["approved_by"] = True, now(), "auto"
                p.save_shot(shot)
                p.auto_approve(f"shot {sid}")
                _p(f"  Tự duyệt cảnh {sid} đang chờ → cập nhật state.json rồi commit-shot.")
        for kind in ("character", "location"):
            for asset in p.list_assets(kind):
                changed = False
                for v in asset["versions"]:
                    if not v.get("approved") and not p.missing_views(kind, asset["id"], v["id"]):
                        v["approved"], v["approved_at"], v["approved_by"] = True, now(), "auto"
                        p.auto_approve(f"asset {kind}/{asset['id']}/{v['id']}")
                        _p(f"  Tự duyệt {kind} {asset['id']}/{v['id']} đang chờ.")
                        changed = True
                if changed:
                    p.save_asset(kind, asset)
        p.save_meta()
        _p("Outline, tăng ngân sách và bản cuối vẫn do người dùng duyệt. Mỗi bước vẫn chỉ tạo 1 lần.")
    return 0


def cmd_gen_thumb(a) -> int:
    """Tạo ảnh nền thumbnail YouTube bằng model ảnh, theo mục thumb_art trong youtube/youtube.json."""
    from .studio import youtube as yt

    p = Project(a.slug)
    art = next((x for x in yt.load(p)["thumb_art"] if x.get("name") == a.name), None)
    if not art or not re.fullmatch(r"[a-z0-9_]{1,40}", a.name):
        raise ProjectError(f"Chưa có mục thumb_art '{a.name}' trong {yt.meta_path(p)} (tên chỉ gồm a-z, 0-9, _)")
    prompt = (art.get("prompt") or "").strip()
    if not prompt:
        raise ProjectError(f"thumb_art '{a.name}' chưa có prompt")
    refs = [p.dir / r for r in art.get("refs", [])]
    lost = [str(r) for r in refs if not r.exists()]
    if lost:
        raise ProjectError("Không thấy ảnh tham chiếu: " + ", ".join(lost))
    current = yt.art_path(p, a.name)
    if current.exists() and not a.redo and not a.dry_run:
        raise Blocked(f"Ảnh {current.name} đã có. Chỉ làm lại (--redo) khi người dùng yêu cầu.")
    n = len(list((current.parent / "_attempts").glob(f"{current.stem}_*.png"))) + 1
    out = current.parent / "_attempts" / f"{current.stem}_{n:02d}.png"
    req = GenRequest("image", f"{CONSISTENCY_PREFIX}{prompt}" if refs else prompt, out, None, refs, "16:9")
    _p(f"→ Tạo ảnh nền thumbnail '{a.name}' (lần {n})")
    _describe_request(req, p)
    if a.dry_run:
        return 0
    path = _generate(p, req, {"stage": "thumbnail", "thumb": a.name})
    keep_attempt(path, current)
    _p(f"  ✓ Xem ảnh: {current}")
    return 0


def cmd_studio(a) -> int:
    from .studio.server import serve
    if a.slug:
        Project(a.slug)  # báo lỗi sớm nếu sai tên dự án
    serve(a.slug, a.port, open_browser=not a.no_browser)
    return 0


# ============================================================== main
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m tvai", description="Công cụ dựng video truyện AI cho Agent")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("new-project", help="Tạo dự án mới")
    s.add_argument("slug")
    s.add_argument("--title", required=True)
    s.add_argument("--provider", default="tmtools", choices=["tmtools", "fake"])
    s.add_argument("--aspect", default="16:9", choices=["16:9", "9:16", "1:1", "4:3"])
    s.add_argument("--budget", type=float, default=200, help="Tổng credit tối đa cho dự án")
    s.set_defaults(fn=cmd_new_project)

    s = sub.add_parser("status", help="Tóm tắt dự án cho Agent đọc đầu mỗi phiên")
    s.add_argument("slug")
    s.add_argument("--last", type=int, default=5)
    s.set_defaults(fn=cmd_status)

    for name, fn in (("balance", cmd_balance), ("history", cmd_history)):
        s = sub.add_parser(name)
        s.add_argument("slug", nargs="?")
        if name == "history":
            s.add_argument("--limit", type=int, default=20)
        s.set_defaults(fn=fn)

    s = sub.add_parser("new-asset", help="Tạo nhân vật / bối cảnh")
    s.add_argument("slug")
    s.add_argument("kind", choices=["character", "location"])
    s.add_argument("id")
    s.add_argument("--name")
    s.set_defaults(fn=cmd_new_asset)

    s = sub.add_parser("new-version", help="Thêm phiên bản ngoại hình")
    s.add_argument("slug")
    s.add_argument("kind", choices=["character", "location"])
    s.add_argument("id")
    s.add_argument("version")
    s.add_argument("--from", dest="base", help="Phiên bản gốc để kế thừa ảnh tham chiếu")
    s.add_argument("--from-shot", help="Cảnh làm phát sinh thay đổi")
    s.set_defaults(fn=cmd_new_version)

    s = sub.add_parser("gen-asset", help="Tạo ảnh tham chiếu cho một phiên bản")
    s.add_argument("slug")
    s.add_argument("kind", choices=["character", "location"])
    s.add_argument("id")
    s.add_argument("version")
    s.add_argument("--views", help="vd: front,side (mặc định: các góc còn thiếu)")
    s.add_argument("--seed-image", help="Ảnh làm khung gốc, vd khung cuối của cảnh biến đổi")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_gen_asset)

    s = sub.add_parser("new-shot", help="Lập cảnh tiếp theo")
    s.add_argument("slug")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_new_shot)

    s = sub.add_parser("render", help="Tạo keyframe hoặc video cho một cảnh")
    s.add_argument("slug")
    s.add_argument("shot")
    s.add_argument("stage", choices=["keyframe", "video"])
    s.add_argument("--dry-run", action="store_true", help="Chỉ in request, không gọi API")
    s.set_defaults(fn=cmd_render)

    s = sub.add_parser("fetch-task", help="Lấy kết quả tác vụ đã trừ credit khi render bị lỗi hết giờ / mất kết nối")
    s.add_argument("slug")
    s.add_argument("shot", nargs="?")
    s.add_argument("stage", nargs="?", choices=["keyframe", "video"])
    s.add_argument("--asset", help="thay cho <NNN> <stage>: character|location/<id>/<version>/<góc>")
    s.add_argument("--task", required=True, help="id tác vụ trong `history`")
    s.set_defaults(fn=cmd_fetch_task)

    s = sub.add_parser("commit-shot", help="Chốt cảnh đã đạt")
    s.add_argument("slug")
    s.add_argument("shot")
    s.add_argument("--summary", required=True)
    s.set_defaults(fn=cmd_commit_shot)

    s = sub.add_parser("reject-shot", help="Ghi lỗi người dùng báo và cấp 1 lượt làm lại")
    s.add_argument("slug")
    s.add_argument("shot")
    s.add_argument("--note", required=True, help="Góp ý của người dùng")
    s.add_argument("--redo", choices=["video", "keyframe"], default="video",
                   help="keyframe = làm lại cả ảnh khung đầu lẫn video")
    s.set_defaults(fn=cmd_reject_shot)

    s = sub.add_parser("frames", help="Cắt khung hình từ video (dùng tay khi cần)")
    s.add_argument("video")
    s.add_argument("--out")
    s.add_argument("--every", type=float, default=1.0)
    s.set_defaults(fn=cmd_frames)

    s = sub.add_parser("assemble", help="Ghép các cảnh đã xong thành phim")
    s.add_argument("slug")
    s.add_argument("--range", help="vd 001-010")
    s.set_defaults(fn=cmd_assemble)

    s = sub.add_parser("export", help="Xuất bản dựng Studio (edit.json) thành phim")
    s.add_argument("slug")
    s.add_argument("--resolution", default="720p", choices=["720p", "1080p"])
    s.add_argument("--out", help="đường dẫn file mp4 (mặc định renders/<slug>_edit_<giờ>.mp4)")
    s.set_defaults(fn=cmd_export)

    s = sub.add_parser("approve", help="Ghi nhận người dùng duyệt (Agent KHÔNG tự chạy)")
    s.add_argument("slug")
    s.add_argument("target")
    s.add_argument("args", nargs="*")
    s.set_defaults(fn=cmd_approve)

    from .batch import add_parser as add_batch_parser
    add_batch_parser(sub)

    s = sub.add_parser("mode", help="Xem / đổi chế độ duyệt: manual (thủ công) | auto (tự duyệt)")
    s.add_argument("slug")
    s.add_argument("mode", nargs="?", choices=list(REVIEW_MODES))
    s.set_defaults(fn=cmd_mode)

    s = sub.add_parser("gen-thumb", help="Tạo ảnh nền thumbnail YouTube bằng model ảnh (thumb_art trong youtube.json)")
    s.add_argument("slug")
    s.add_argument("name")
    s.add_argument("--redo", action="store_true", help="tạo lại ảnh đã có (chỉ khi người dùng yêu cầu)")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_gen_thumb)

    s = sub.add_parser("studio", help="Mở giao diện dựng phim trên trình duyệt")
    s.add_argument("slug", nargs="?")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-browser", action="store_true")
    s.set_defaults(fn=cmd_studio)
    return ap


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    a = build_parser().parse_args(argv)
    try:
        return a.fn(a)
    except Blocked as e:
        _p(f"⛔ CẦN NGƯỜI DÙNG: {e}")
        return 2
    except ProviderError as e:
        _p(f"❌ Lỗi nhà cung cấp: {e}")
        if e.charged_unknown:
            _p("   Có thể đã bị trừ credit. Chạy `python -m tvai history <slug>` để kiểm tra trước khi gửi lại.")
        elif e.retry_safe:
            _p("   Gửi lại an toàn (chưa bị trừ credit).")
        return 3
    except (ProjectError, media.MediaError, ValueError) as e:
        _p(f"❌ {e}")
        return 1
