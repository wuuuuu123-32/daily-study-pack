"""只读抽查项目或单个日包的实际 PDF。0 已查无命中，1 有问题待复核，3 未检查。"""
import argparse
from collections import defaultdict
from pathlib import Path
import re
import sys

DAY = re.compile(r"D([1-9]\d*)-(\d{1,2})\.(\d{1,2})(?:-.*)?$")
CARD = re.compile(r"0-上一天(?:\(D([1-9]\d*)\)|（D([1-9]\d*)）)知识点与公式速复习卡\.pdf", re.I)
SLOT = re.compile(r"D([1-9]\d*)[ \t]*[-（(]\s*(\d{1,2})\.(\d{1,2})(?!\d|h|小时)")
LEAK = re.compile(
    r"(?<![无选])(?:正确|参考|标准)?答案(?:是|为|[:：])[:：]?(?![_＿\s])[^_＿，。；]|"
    r"【(?:参考|正确)?答案】[^_＿]|(?:勘误值|修正值|正确选项|应选)(?:为|是|[:：])?[-+A-H0-9√×]|"
    r"(?:标准解答|参考解答|答案解析)[:：]|故选[A-H]"
)
TRACE = re.compile(r"(?im)^\s*(?:#\s*(?:verify|check)\b|Traceback \(most recent call last\)|"
                   r"print\s*\(|assert\s+.{2,}|from\s+\w+\s+import\s+|if __name__\s*==)")
MOVE = re.compile(r"(拓展[①-⑳\d]*)(?:[^。；]{0,40}?)(?:移至|转至|迁至|移入|汇总到|移到|改至|调整到)[^。；]{0,15}?([ED]\d+)")
LINK = re.compile(r"([1-4]-[\w\u4e00-\u9fff（）()、·+＋\-]{1,55}\.pdf)", re.I)


def scan_page(role, text):
    compact = re.sub(r"\s+", "", text)
    if role in ("1", "3"):
        hit = LEAK.search(compact)
        if hit:
            # 不回显答案，避免检查结果本身剧透。
            yield "疑似提前给出答案"
    if TRACE.search(text):
        yield "疑似验算代码或调试输出"


def read_pages(path):
    import pymupdf
    # 即使坏文件在构造阶段抛错，Windows 也不应继续锁住原件。
    with pymupdf.open(stream=path.read_bytes(), filetype="pdf") as doc:
        if not doc.is_pdf or doc.needs_pass or not doc.page_count:
            raise ValueError("PDF 无效、加密或无页面")
        return [p.get_text() for p in doc]


def layout(folder):
    roles = {}
    issues = []
    day = DAY.fullmatch(folder.name)
    for f in sorted(folder.iterdir()):
        if not f.is_file():
            continue
        card = CARD.fullmatch(f.name)
        if card:
            role = "0"
            if day and int(card[1] or card[2]) != int(day[1]) - 1:
                issues.append(f"{f.name} 与前一天不符")
        elif re.fullmatch(r"[1-4]-.+\.pdf", f.name, re.I):
            role = f.name[0]
        else:
            issues.append(f"额外文件 {f.name}")
            continue
        if role in roles:
            issues.append(f"重复角色 {role} 号")
        else:
            roles[role] = f
    for role in "1234":
        if role not in roles:
            issues.append(f"缺少 {role} 号")
    return roles, issues


def schedule(pages):
    rows = defaultdict(list)
    for page, text in enumerate(pages, 1):
        # 先识别日期再去空白，避免表格下一格的 3.5h 被吞进日期。
        flat = text
        matches = list(SLOT.finditer(flat))
        for i, m in enumerate(matches):
            end = matches[i+1].start() if i+1 < len(matches) else len(flat)
            segment = re.sub(r"\s+", "", flat[m.end():end])[:120]
            rows[int(m[1])].append(((int(m[2]), int(m[3])), page, segment))
    return rows


def compare(day, date, plan, rows):
    head = re.match(r"D(\d+)(?:[｜|]今日计划)?[（(-](\d{1,2})\.(\d{1,2})", plan)
    if head and tuple(map(int, head.groups())) != (day, *date):
        yield "failed", "计划标题的日序或日期与目录不符"
    if not rows:
        yield "not_checked", "总纲未找到可核对的日程"
        return
    for other, page, segment in rows:
        if date != other:
            yield "failed", f"总纲第 {page} 页的日期 {other[0]}.{other[1]} 与目录不符"
        for topic, destination in set(MOVE.findall(plan)):
            if topic in segment and destination not in segment and not re.search(
                    r"(?:移至|移入|调整到|已移|取消|不含|另排|不再安排)", segment):
                yield "failed", f"总纲第 {page} 页仍列 {topic}，日计划已转到 {destination}"


def audit(root, overview=None):
    one = DAY.fullmatch(root.name)
    base = root.parent if one else root
    folders = [root] if one else sorted(d for d in base.iterdir() if d.is_dir() and DAY.fullmatch(d.name))
    if not folders:
        print("not_checked 未找到 D序号-月.日 目录")
        return 3
    issues, skipped = set(), set()
    rows = {}
    maps = [overview] if overview else list(base.glob("00-*.pdf"))
    if len(maps) == 1:
        try:
            rows = schedule(read_pages(maps[0]))
        except Exception as exc:
            skipped.add(f"总纲读取失败 {exc}")
    else:
        skipped.add("缺少或有多份总纲，可用 --overview 指定")
    opened = cards = 0
    for folder in folders:
        day, month, date = map(int, DAY.fullmatch(folder.name).groups())
        roles, errors = layout(folder)
        issues.update(f"{folder.name} {err}" for err in errors)
        cards += int("0" in roles)
        for role, f in roles.items():
            try:
                pages = read_pages(f)
                opened += 1
            except Exception as exc:
                skipped.add(f"{folder.name}/{f.name} {exc}")
                continue
            for page, text in enumerate(pages, 1):
                label = f"{folder.name}/{f.name} p{page}"
                if not text.strip():
                    skipped.add(f"{label} 无可抽取文字，需看图")
                for msg in scan_page(role, text):
                    issues.add(f"{label} {msg}")
            if role == "1":
                body = "".join(pages)
                for name in set(LINK.findall(body)):
                    if not (folder / name).is_file():
                        issues.add(f"{folder.name} 计划引用的文件不存在 {name}")
                plan = re.sub(r"\s+", "", body)
                for status, detail in compare(day, (month, date), plan, rows.get(day)):
                    (issues if status == "failed" else skipped).add(f"{folder.name} {detail}")
    for msg in sorted(issues):
        print("复核", msg)
    for msg in sorted(skipped):
        print("未查", msg)
    status = "failed" if issues else "not_checked" if skipped else "passed"
    print(f"{status} 日包 {len(folders)}，昨日卡 {cards}，已打开日包 PDF {opened}，"
          f"待复核 {len(issues)}，未查 {len(skipped)}。仅检查可提取文字和结构。")
    return 1 if issues else 3 if skipped else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--overview", type=Path, help="默认查找项目根唯一的 00-*.pdf")
    args = parser.parse_args()
    try:
        sys.exit(audit(args.root.resolve(), args.overview))
    except OSError as exc:
        print("not_checked", exc)
        sys.exit(3)
