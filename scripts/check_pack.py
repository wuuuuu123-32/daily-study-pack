# -*- coding: utf-8 -*-
"""逐日学习包的机械校验。

用法：
    python -X utf8 check_pack.py <天目录> --minutes 270 --effective 216

八项检查（对应 SKILL.md 第 7.2 节）：
  1. 合计行       计划表里有 `合计：a + b + ... = N 分钟`，且各项之和 == N
  2. 容量红线     N/60 <= effective*0.85
  3. 节号唯一     讲义里 `## 第 X 节` 的 X 不重复
  4. 交叉引用     所有「第 X 节」的引用都能在讲义里找到
  5. 术语首现     terms.txt 里 `!` 开头的词，首次出现前 200 字内有定义标记
  6. 题目-答案对齐 习题单选/多选数量 == 答案文件里的条数
  7. PDF 文本     无 U+FFFD、无连续方块、无整页空白
  8. 页数         每个 PDF >= 2 页，讲义 >= 6 页

退出码 0 = 全过；1 = 有失败项。
"""
import io, os, re, sys, glob, subprocess, argparse, datetime

FAIL = []
PASS = []
SKIPPED = []


def ok(msg):
    PASS.append(msg)
    print('  [OK]   ' + msg)


def bad(msg):
    FAIL.append(msg)
    print('  [FAIL] ' + msg)


def skip(msg):
    """检查没执行（不是通过，也不是失败）。

    2026-12-08 加：此前「跳过」只打一行 [SKIP] 就 return，既不计入 PASS 也不计入 FAIL，
    最终汇总只写「失败 0 项」—— 读的人会当成全绿。现在跳过单独计数并在汇总里列出，
    让「这项没跑」和「这项跑过了」在输出上长得不一样。
    """
    SKIPPED.append(msg)
    print('  [SKIP] ' + msg)


def read(p):
    # utf-8-sig：吃掉 BOM。PowerShell 5.1 的 `Out-File -Encoding UTF8` 会写 BOM，
    # 而 BOM 会让第一行的 `!术语` 变成 `\ufeff!术语`，静默跳过整张表。
    return io.open(p, encoding='utf-8-sig').read()


def find(day_dir, prefix):
    """按文件名前缀找文件（md 优先，其次 pdf）。"""
    for ext in ('.md', '.pdf'):
        hits = sorted(glob.glob(os.path.join(day_dir, prefix + '*' + ext)))
        if hits:
            return hits[0]
    return None


# ---------- 1 & 2 计划表的合计行与容量 ----------

def parse_total(text):
    """支持两种写法：
       A) 合计：30 + 60 + 50 = 140 分钟
       B) markdown 表格里有一行含「合计」，其前面若干行的末列是纯数字分钟
    返回 (各项列表, 声明的合计) 或 (None, None)
    """
    m = re.search(r'合计[^\n]*?[：:]?\s*([0-9][0-9\s\+＋]*?)\s*=\s*(\d+)\s*分钟', text)
    if m:
        return [int(x) for x in re.findall(r'\d+', m.group(1))], int(m.group(2))

    # B) 表格形式：找含「合计」的行，往上收集同表格的纯数字末列
    lines = text.split('\n')
    for i, ln in enumerate(lines):
        if '合计' not in ln or not ln.strip().startswith('|'):
            continue
        nums_in_total = [int(x) for x in re.findall(r'\d+', ln)]
        if not nums_in_total:
            continue
        # 往上找同表格的行，直到表头/空行
        rows = []
        j = i - 1
        while j >= 0 and lines[j].strip().startswith('|'):
            cells = [c.strip() for c in lines[j].strip().strip('|').split('|')]
            if cells and re.fullmatch(r'\d+', cells[-1]):
                rows.append(int(cells[-1]))
            elif rows:
                break
            j -= 1
        if rows:
            return list(reversed(rows)), nums_in_total[0]
    return None, None


def check_minutes(day_dir, declared, effective):
    p = find(day_dir, '1-')
    if not p:
        bad('找不到 1- 开头的计划表文件')
        return
    if p.endswith('.pdf'):
        bad('计划表只有 PDF，无法做文本校验；请保留 .md 源文件')
        return

    text = read(p)
    nums, total = parse_total(text)
    if nums is None:
        bad('计划表里既没有 `合计：a + b + … = N 分钟`，也没有含「合计」的分钟表格')
        return
    s = sum(nums)
    if s != total:
        bad('合计各项之和 %d != 声明的 %d（各项：%s）' % (s, total, nums))
    else:
        ok('合计配平：%s = %d 分钟' % (' + '.join(map(str, nums)), total))

    if declared:
        if total != declared:
            bad('合计 %d 分钟 与 --minutes 声明的 %d 不一致' % (total, declared))
        else:
            ok('合计与声明一致：%d 分钟' % total)
    else:
        # 2026-12-08 修：旧版 --minutes 不给就什么都不做也不说，汇总仍是绿的。
        # 这是「没比对」不是「比对通过」。
        skip('没有给 --minutes，无法核对「合计是否等于计划声称的时长」')

    if effective:
        cap = int(effective * 0.85)
        if total > cap:
            bad('容量超红线：%d 分钟 > 有效时间 %d × 0.85 = %.0f 分钟'
                % (total, effective, cap))
        else:
            ok('容量在红线内：%d <= %.0f 分钟' % (total, cap))
        if total > effective:
            bad('合计 %d 分钟已超过有效时间 %d 分钟（说明没扣掉切换损耗）'
                % (total, effective))


# ---------- 3 & 4 讲义节号 ----------

SEC = re.compile(r'^##\s*第\s*(\d+)\s*节', re.M)


def check_sections(day_dir):
    p = find(day_dir, '2-')
    if not p:
        bad('找不到 2- 开头的讲义文件')
        return
    if p.endswith('.pdf'):
        bad('讲义只有 PDF，无法做节号校验；请保留 .md 源文件')
        return
    text = read(p)
    ids = [int(x) for x in SEC.findall(text)]
    if not ids:
        bad('讲义里没有任何 `## 第 X 节` 标题')
        return
    dup = [x for x in set(ids) if ids.count(x) > 1]
    if dup:
        bad('节号重复：%s' % sorted(dup))
    else:
        ok('节号唯一：%s' % ids)

    refs = set(int(x) for x in re.findall(r'第\s*(\d+)\s*节', text))
    # 2026-12-08 修：旧版把标题自身也算进 refs（标题里就有「第 X 节」），
    # 于是 refs-ids 恒为空，报「全部可解析（9 处）」—— 9 是标题数不是引用数。
    # 现在先从 refs 里扣掉标题行上的节号，剩下的才是真引用。
    title_ids = set()
    for line in text.splitlines():
        if re.match(r'^##\s*第\s*\d+\s*节', line.strip()):
            m = re.match(r'^##\s*第\s*(\d+)\s*节', line.strip())
            if m:
                title_ids.add(int(m.group(1)))
    refs -= title_ids
    missing = sorted(refs - set(ids))
    if missing:
        bad('讲义内部引用了不存在的节：%s' % missing)
    else:
        ok('讲义内部交叉引用全部可解析（%d 处）' % len(refs))


# ---------- 5 术语首现 ----------

def strip_md(s):
    s = re.sub(r'^#{1,6}\s*', '', s, flags=re.M)
    s = re.sub(r'[|`*_>]', ' ', s)
    return s


def blocks(text):
    """按空行切块（段落 / 表格 / 列表各自成块）。"""
    return re.split(r'\n\s*\n', text)


def is_heading(block):
    return block.lstrip().startswith('#')


def is_table(block):
    return block.lstrip().startswith('|')


def is_quote(block):
    return block.lstrip().startswith('>')


def is_enumerating(block):
    """「这一章会不断冒出你没见过的词：唯物主义、唯心主义、……」
    冒号后面是一串**短词**用顿号分隔 → 这是预告/列举，不是使用。

    ⚠️ 必须排除定义行：`- **物质**：不依赖人的意识而存在、又能被人感知的客观实在（…）`
    冒号后面虽然有顿号，但那是完整句子（带句号/括号），不是词表。
    事故：初版只看"≥3 个分片 + 总长 < 120"，把物质/意识的定义行当成列举跳过了。
    """
    m = re.search(r'[：:]\s*(.+)$', block, re.S)
    if not m:
        return False
    tail = m.group(1)
    if len(tail) >= 120:
        return False
    if any(ch in tail for ch in '。；;（()'):
        return False          # 有句号或括号 = 完整句子，是定义不是词表
    parts = [p for p in re.split(r'[、，,／/]', tail) if p.strip()]
    if len(parts) < 3:
        return False
    # 每个分片都必须很短，才像"词表"
    return all(len(p.strip()) <= 12 for p in parts)


def is_exercise_list(block):
    """真题清单 / 目标清单 / 自测题清单：整块都是"引用式提及"，不是正文使用。
    识别特征：多行列表，且多数行以「20XX 秋 ·」「第 N 题」开头，或以问号结尾的短句。"""
    lines = [l.strip() for l in block.split('\n') if l.strip()]
    if len(lines) < 2:
        return False
    hits = 0
    for l in lines:
        if re.match(r'^[-*\d\.]\s*(?:20\d\d\s*[秋冬]|[（(]?\d+[）)\.、])', l):
            hits += 1
        elif l.endswith('？') or l.endswith('?'):
            hits += 1
    return hits >= max(2, len(lines) - 1)


# 预告 / 点名措辞：出现这些说明本块是在"告诉你后面会讲到"，不是在使用
FORESHADOW = ('最先撞见', '会不断冒出', '后面会讲', '下一节讲', '稍后讲',
              '先记住这个词', '先点个名', '这里先不展开', '下文详述')


def in_quotes_only(block, w):
    """该词在块里只出现在引号 / 书名号内部 → 是引用别人的话（题干、名言），不算自己使用。

    ⚠️ 例外：块内若出现定义类措辞（意思是 / 指的是 / 什么叫 …），说明这块正是在解释它，
    引号只是给术语加引号，不能当引用跳过。事故：`"第一性"容易被读成"第一等重要"。
    它的意思是**谁是本原**…` 被误判成引用，导致真正的定义段被跳过。
    """
    if any(h in block for h in DEF_HINT):
        return False
    outside = re.sub(r'"[^"]*"|“[^”]*”|「[^」]*」|『[^』]*』|《[^》]*》', '', block)
    return (w in block) and (w not in outside)


def is_table_def_row(block, w):
    """表格里该词所在行，另一列以「认为 / 指 / 是」开头 → 表格本身在定义它。"""
    for line in block.split('\n'):
        if not line.strip().startswith('|') or w not in line:
            continue
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        for c in cells:
            if w in c:
                continue
            c2 = clean(c)
            if any(c2.startswith(v) for v in ('认为', '指', '是', '主张', '把', '即', '就是')):
                return True
    return False


def is_foreshadow(block):
    return any(k in block for k in FORESHADOW)


def is_code_block(block):
    """代码块（``` 围栏）不是「正文使用」——骨架图、时间线里随手写的术语
    不该被当成首次真实使用而要求就地定义。2026-12-08 加。"""
    s = block.lstrip()
    if s.startswith('```') or s.startswith('~~~'):
        return True
    # 块内出现奇数个围栏 = 块被围栏切开，也算
    return block.count('```') % 2 == 1


SKIP = (is_heading, is_table, is_quote, is_enumerating,
        is_exercise_list, is_foreshadow, is_code_block)


DEF_AFTER = ('是', '指', '即', '就是', '系', '表示', '意味着', '说的是',
             '定义为', '指的是', '本质上', '意思', '＝', '=', '：', ':')
DEF_BEFORE = ('叫', '叫做', '称为', '所谓', '就是', '即是', '指的是', '说的是',
              '又称', '简称', '即', '是', '什么是', '什么叫')
# 块内只要出现这些措辞，且该块含目标词，就认为这个块在解释它
DEF_HINT = ('意思是', '指的是', '定义为', '也就是说', '即指', '什么叫',
            '什么是', '所谓', '词源', '原意', '它指', '换言之')

WRAP = ' \t*"\'“”「」『』【】()（）：:，,。、'
# 判断「术语后面紧跟（解释）」时只能剥 markdown 与引号，不能剥括号本身
WRAP_KEEP_PAREN = ' \t*"\'“”「」『』【】,，。、'
# 术语与定义之间允许出现这些过渡语，先剥掉再看紧跟的是什么。
# ⚠️ 只放纯连接符号，绝不能放「就是 / 即 / 是指」——它们本身就是定义动词（在 DEF_AFTER 里），
# 放进来会被自己剥掉。事故：`**参照系**就是"你拿什么当基准"` 被判成没定义。
BRIDGE = ('——', '—', '--', '：', ':', '，即', '，也就是')


def clean(s):
    return s.strip(WRAP)


def clean_keep_paren(s):
    return s.strip(WRAP_KEEP_PAREN)


def strip_bridge(s):
    """剥掉术语与定义之间的过渡语（—— / ： / 即 …），只看真正开始的那个词。"""
    s = clean_keep_paren(s)
    changed = True
    while changed:
        changed = False
        for b in BRIDGE:
            if s.startswith(b):
                s = clean_keep_paren(s[len(b):])
                changed = True
    return s


def has_def(block, w):
    """术语前后 20 字内有定义动词，或本块有定义类措辞，或术语后跟（解释）。

    ⚠️ 必须先按行扫描：`**参照系**就是…` 与 `**形而上学不变论**：**认为…` 的定义
    往往在**同一行的第二、第三次出现**，而全块 find() 只取第一次（那是纯提及）。
    事故：6.2 第 1 条先说"某一参照系中没位移"，同一行的括注才给定义，
    旧实现取第一次出现就判成"没定义"。
    """
    for m in re.finditer(re.escape(w), block):
        raw_after = block[m.end(): m.end() + 28]
        # 术语后直接跟（解释）——必须在剥引号之前判断，剥完括号就看不出来了
        if re.match(r'^[\s*"\'“”「」『』]*[（(]', raw_after):
            return True
        after_raw = clean_keep_paren(raw_after)
        after = strip_bridge(raw_after)
        # 两种都试：`**术语**：**认为…` 的冒号本身就是定义信号，
        # 但 strip_bridge 会把冒号剥掉，所以必须先看未剥的那一份。
        if any(after_raw.startswith(v) or after.startswith(v) for v in DEF_AFTER):
            return True
        before = clean(block[max(0, m.start() - 20): m.start()])
        if any(before.endswith(v) for v in DEF_BEFORE):
            return True
    # 2026-12-08 收紧：旧版是 `w in block and any(h in block for h in DEF_HINT)` ——
    # 块内任何位置出现「意思是/指的是」就判本块所有术语都有定义。
    # 子代理 case28 实测：辨析列表里「否定就是全盘抛弃」让同一块里的「扬弃」也判成有定义。
    # 现在要求定义措辞出现在术语附近（前后 120 字窗口内）。
    for m in re.finditer(re.escape(w), block):
        win = block[max(0, m.start() - 120): m.end() + 120]
        if any(h in win for h in DEF_HINT):
            return True
    if is_table_def_row(block, w):
        return True
    return False


def has_hint(block, w):
    """弱线索：同段出现过该词且有任何定义类措辞（用于分 WARN / FAIL）。"""
    return w in block and any(h in block for h in DEF_HINT)


DAY_MARK = re.compile(r'^#\s*=+\s*$|^#\s*(D\d+)\s+(\d+\.\d+)', re.M)


def split_terms_by_day(text):
    """terms.txt 支持按天分段：

        # ======
        # D2 12.8 辩证法
        # ======

    返回 {天标签: [词...]}，天标签形如 'D2'；第一个天标记之前的词归 'ALL'（每天都查）。
    ⚠️ 必须支持分段：D1 正文里会提前用到"实践""生产力"这类后几天的词，
    它们在 D1 本来就不该定义，混在一起查会把正常内容判成缺陷。
    """
    out = {'ALL': []}
    cur = 'ALL'
    for ln in text.split('\n'):
        s = ln.strip()
        if not s:
            continue
        if s.startswith('#'):
            m = re.match(r'^#\s*(D\d+)\s+\d+\.\d+', s)
            if m:
                cur = m.group(1)
                out.setdefault(cur, [])
            continue
        if s.startswith('!'):
            out.setdefault(cur, []).append(('hard', s[1:].strip()))
        elif s.startswith('~'):
            out.setdefault(cur, []).append(('soft', s[1:].strip()))
        else:
            out.setdefault(cur, []).append(('soft', s))
    return out


def check_terms(day_dir, terms_file):
    if not terms_file or not os.path.exists(terms_file):
        skip('没有 terms.txt，术语检查未执行')
        return
    p = find(day_dir, '2-')
    if not p or p.endswith('.pdf'):
        bad('术语检查需要讲义 .md')
        return

    raw = read(p)
    bs = blocks(raw)

    # 预览区 = 第一个 `## 第 X 节` 之前的部分（读前必看）。
    # 预览区允许"先点名、后定义"；正文区要求首次使用即定义。
    split_at = len(bs)
    for k, b in enumerate(bs):
        if re.match(r'^##\s*第\s*\d+\s*节', b.strip()):
            split_at = k
            break
    body = bs[split_at:]

    # 按天分段：本目录只查 'ALL' + 当天（D1-12.7 → D1）的词
    dm = re.match(r'^(D\d+)', os.path.basename(day_dir.rstrip('\\/')))
    day_key = dm.group(1) if dm else None
    table = split_terms_by_day(read(terms_file))
    must, soft = [], []
    for tag, items in table.items():
        if tag != 'ALL' and day_key and tag != day_key:
            continue
        for kind, w in items:
            (must if kind == 'hard' else soft).append(w)
    if day_key and day_key not in table:
        print('  [WARN] terms.txt 里没有 %s 分段，只查了通用段' % day_key)

    if not must and not soft:
        skip('terms.txt 里没有 `!` 或 `~` 开头的词，术语检查未执行')
        return

    def first_real(seq, w):
        """返回 (块号, 块)；跳过标题/表格/引用/列举/真题清单/预告，
        以及"该词只出现在引号内部"的块（那是引用题干或名言，不是自己使用）。"""
        for k, b in enumerate(seq):
            if any(f(b) for f in SKIP):
                continue
            if w not in b:
                continue
            if in_quotes_only(b, w):
                continue
            yield k, b

    miss_hard, miss_soft, unused = [], [], []
    for w in must + soft:
        # 正文里第一次"真实使用"的块（表格/引用/清单不算使用）
        hit = next(first_real(body, w), None)
        if hit is not None:
            k, _ = hit
            # 定义可以出现在任何地方：前文所有块（含表格、引用块、第 0 节）
            # + 当前块 + 后两块。事故：4.3 的「两种错误倾向」表格定义了
            # 唯意志论/宿命论/机械决定论，但表格被 SKIP 跳过，定义就查不到了。
            scope = bs[:split_at + k] + body[k:k + 3]
            if not any(has_def(b, w) for b in scope):
                (miss_hard if w in must else miss_soft).append(w)
            continue
        # 正文里没出现（可能只在预览区点名）→ 要求全文某处有定义
        if any(has_def(b, w) for b in bs):
            continue
        if w in raw:   # 确实出现过，但从没定义
            (miss_hard if w in must else miss_soft).append(w)
        else:
            # 2026-12-08 修：词表里登记了、正文一个字没写 → 旧版静默放行（case4）。
            # 这不是「定义得不好」，是「这个知识点根本没讲」。必须报出来。
            unused.append(w)

    if miss_hard:
        bad('正文首次使用处（本段及后两段）没有定义：%s' % '、'.join(miss_hard))
    if miss_soft:
        bad('允许预告式出现，但全文找不到定义：%s' % '、'.join(miss_soft))
    if unused:
        bad('terms.txt 登记了、但讲义正文里根本没出现：%s（要么补进讲义，要么从词表删掉）'
            % '、'.join(unused))
    if not miss_hard and not miss_soft and not unused:
        ok('术语首现全部有定义（硬 %d / 预告 %d）' % (len(must), len(soft)))


# ---------- 6 题目与答案对齐 ----------

# 题号行的三种写法都要认：'1.'、'**1.**'、'**第 1 题 → C**'
QNUM = re.compile(r'^[\s*]*?(?:第\s*)?(\d+)\s*[\*]*\s*(?:题)?\s*[\.、．→]')

# 标题行判定：只要出现「单选」「多选」就切换区段（兼容 ### 单选 / ### 一、单选题 / ## 二、多选题答案）
# 2026-12-08 放宽：此前只认「单\s*选」，写成「单项选择题」「单选题（10 道）」里的
# 「单项选择」会匹配不到 → 整项检查静默跳过却算通过（假绿）。现在把「单项选择」「多项选择」
# 也算进来，并额外接受「选择」+「题」的写法。
H_SINGLE = re.compile(r'^#+\s*(?:[一二三四五六七八九十]+\s*[、.．]\s*)?(?:单\s*选|单项选择)', re.M)
H_MULTI = re.compile(r'^#+\s*(?:[一二三四五六七八九十]+\s*[、.．]\s*)?(?:多\s*选|多项选择)', re.M)
H_ANY = re.compile(r'^#+\s', re.M)

# 自测卷的判据：有大量下划线填空、且几乎没有 ABCD 选项行。
# D7 的自测卷：290 处填空、0 行选项；D2 选择题卷：36 处填空（表格里）、72 行选项。
# ⚠️ 只用填空数判断会误判 —— 选择题卷里也可能有几十处下划线。
BLANK = re.compile(r'_{3,}')
OPTION_LINE = re.compile(r'^\s*[*\-]?\s*[A-D]\s*[\.、．]', re.M)


HEAD_LVL = re.compile(r'^(#+)')
DECLARED = re.compile(r'[（(]\s*(\d+)\s*道')


def count_questions(text):
    """返回 (单选数, 多选数)。

    按行扫描而不是正则截断：旧版用 `re.search(end_pat, rest)` 却没开 re.M，
    `^##` 永远匹配不到行首，段落从不截断，于是把后面的主观题、逐题解析全数进去。

    ⚠️ 2026-12-08 修第四次（子代理实测 case2 / case8 / case14 暴露）：
    旧版任何 `#+` 标题都会把 cur 置 None。单选段中间插一句 `### 小提示`，
    后面 6 道题就全被丢掉 —— 题数从 10 变 4，答案核对跟着「自洽」通过，exit 0。
    现在只有 `##`（章节级）及更高级标题才重置区段；`###` 以下的子标题
    （小提示、逐题解析、解题思路）不改变当前区段。
    """
    single = multi = 0
    cur = None
    for line in text.splitlines():
        h = HEAD_LVL.match(line)
        if h:
            lvl = len(h.group(1))
            if H_SINGLE.match(line):
                cur = 's'
            elif H_MULTI.match(line):
                cur = 'm'
            elif lvl <= 2:
                cur = None
            # lvl >= 3 且不是单选/多选 → 子标题，保持当前区段
            continue
        if cur and QNUM.match(line):
            if cur == 's':
                single += 1
            else:
                multi += 1
    return single, multi


def declared_count(text, pat):
    """从「### 一、单选题（10 道，每题 1 分）」里读出声明的题数；读不到返回 None。

    为什么要读它：题数统计被任何内容打断都会变少，而变少之后答案核对自动「自洽」。
    用标题自己声明的道数当交叉校验，打断就立刻暴露。
    """
    m = pat.search(text)
    if not m:
        return None
    eol = text.find('\n', m.start())
    head = text[m.start(): eol if eol >= 0 else len(text)]
    d = DECLARED.search(head)
    return int(d.group(1)) if d else None


def count_answer_keys(text):
    """数答案文件里覆盖到的题号（去重）。

    答案文件的写法各家不同：表格 `| 1 | C |`、行首 `1. C`、逐题解析 `**第 3 题 → C**`。
    三种都扫、取并集 —— 取「命中最多的那一种」会漏：表格只列了部分题、
    逐题解析列全了，取到表格就少算（子代理 case25 的成因之一）。

    ⚠️ 2026-12-08 修：`第\\s*(\\d+)\\s*题` 原来没有行首锚定，会把正文里
    「2024 单选第 1 题考过」这种引用也算成一道题的答案 —— 题号被凭空补位。
    现在要求它出现在行首附近（行首 12 个字符以内），且该行不含「考过/真题/年」这类引用措辞。
    """
    keys = set()

    # ① **第 3 题 → C**  /  第 3 题：C  —— 必须在行首附近，且不是真题引用
    for m in re.finditer(r'^[\s*>\-|]{0,12}第\s*(\d+)\s*题', text, re.M):
        line_end = text.find('\n', m.start())
        line = text[m.start(): line_end if line_end >= 0 else len(text)]
        if re.search(r'(考过|真题|考到|原题)', line):
            continue
        keys.add(int(m.group(1)))

    # ② 表格 | 1 | C | —— 只认第一列是纯数字、且第二列像选项的行
    for m in re.finditer(r'^\s*\|\s*(\d+)\s*\|\s*([A-D]|对|错|√|×|正确|错误)\s*[\|｜]', text, re.M):
        keys.add(int(m.group(1)))

    # ③ 行首 1. C
    for m in re.finditer(r'^\s*\*{0,2}(\d+)\s*[\.、．]\s*\*{0,2}\s*([A-D]|对|错)', text, re.M):
        keys.add(int(m.group(1)))

    return keys


def split_answer_sections(text):
    """把答案文件按「单选段 / 多选段」切开，返回 {'s': 段文本, 'm': 段文本}。

    为什么必须分段：单选与多选**各自从 1 编号**。若把两份答案的题号并成一个集合，
    单选第 7 题漏了答案、多选第 7 题在，并集里仍有 7 —— 缺题就被掩盖。
    分段后各数各的，才能发现「单选缺 7」。

    ⚠️ 2026-12-08 修第五次（子代理 case29 暴露）：旧版遇到
    「### 逐题解析」「## 三、错题归因表」「### 自评表」都不重置 cur，
    于是自评表的 `| 8 |`、归因表的有序列表全被算进「多选段」，
    其编号正好补上缺失的题号 —— 答案整段丢了还是绿的。
    现在：任何 `##` 级标题都把 cur 置 None（= 离开该区段）；
    `###` 级只有「逐题解析 / 解析 / 详解 / 答案」这类才算区段内的子标题。
    """
    INNER = re.compile(r'(逐题|解析|详解|答案|参考答案|思路|提示|技巧|小结)')
    lines = text.splitlines()
    cur = None
    buf = {'s': [], 'm': []}
    for line in lines:
        h = HEAD_LVL.match(line)
        if h:
            lvl = len(h.group(1))
            if H_SINGLE.match(line):
                cur = 's'
            elif H_MULTI.match(line):
                cur = 'm'
            elif lvl <= 2:
                cur = None          # 章节级标题 → 离开答案区段
            elif not INNER.search(line):
                cur = None          # ### 级但不是解析类 → 也算离开
            # ### 逐题解析 之类：保持当前区段
            continue
        if cur:
            buf[cur].append(line)
    return {'s': '\n'.join(buf['s']), 'm': '\n'.join(buf['m'])}


def check_alignment(day_dir):
    """核对 3- 习题与 4- 答案的题号覆盖。

    不做「两边各数一遍再比数字」——答案文件的排版各家不同（表格、行首编号、逐题解析
    「**第 3 题 → C**」），数出来的数字并不可靠，反而会制造假红。改成问一个更本质的问题：
    **习题里出现的每一个题号，答案里有没有对应的一行？**

    2026-12-08 修第三次：此前「习题卷不是选择题结构」走的是 ok()，等于用「跳过」冒充「通过」。
    现在必须先**正面证明**它确实不是选择题卷（有大量下划线填空 = 自测卷），才允许 skip；
    证明不了就判 FAIL，逼着人来看标题为什么没被识别。
    """
    q = find(day_dir, '3-')
    a = find(day_dir, '4-')
    if not q or not a:
        bad('缺少 3- 习题 或 4- 答案')
        return
    if q.endswith('.pdf') or a.endswith('.pdf'):
        bad('题目/答案对齐检查需要 .md 源文件')
        return

    qt = read(q)
    at = read(a)

    has_s = bool(H_SINGLE.search(qt))
    has_m = bool(H_MULTI.search(qt))

    if not has_s or not has_m:
        # 唯一的合法例外：填空自测卷。必须**证明**两件事，不能只数下划线：
        #   ① 填空够多（>= 20 处）；② 几乎没有 ABCD 选项行（< 5 行）。
        # 只数下划线会误判：选择题卷里也常有几十处下划线（D2 就有 36 处），
        # 那会让「标题写错」的选择题卷被当成自测卷放行 —— 第一版反向测试 case D 就是这么漏的。
        nblank = len(BLANK.findall(qt))
        nopt = len(OPTION_LINE.findall(qt))
        if nblank >= 20 and nopt < 5:
            skip('习题卷是填空自测卷（%d 处填空、%d 行选项、无单选/多选分节），题号对齐不适用'
                 % (nblank, nopt))
            return
        bad('习题卷找不到「单选」或「多选」标题（单选标题 %s / 多选标题 %s；'
            '填空 %d 处、选项行 %d 行）：既不是标准选择题卷、也证明不了是填空自测卷。'
            '请把标题改成「### 一、单选题」这种写法，或确认这份卷子确实不需要题号对齐'
            % ('有' if has_s else '无', '有' if has_m else '无', nblank, nopt))
        return

    s, m = count_questions(qt)
    if s == 0 or m == 0:
        bad('习题题号数不出来（单选 %d / 多选 %d）：检查标题是否写成「### 单选题」、题号是否形如「**1.**」' % (s, m))
        return

    # 交叉校验：标题自己写了几道，实际数到几道。
    # 题数变少会让答案核对自动「自洽」通过（少数的题当然都能对上），所以必须单独抓。
    ds = declared_count(qt, H_SINGLE)
    dm = declared_count(qt, H_MULTI)
    mismatch = []
    if ds is not None and ds != s:
        mismatch.append('单选标题声明 %d 道，实际数到 %d 道' % (ds, s))
    if dm is not None and dm != m:
        mismatch.append('多选标题声明 %d 道，实际数到 %d 道' % (dm, m))
    if mismatch:
        bad('题数与标题声明不符：%s（题号是否被段内小标题打断？题号是否形如「**1.**」？）'
            % '；'.join(mismatch))
        return

    # 分段核对（单选段对单选数、多选段对多选数）
    secs = split_answer_sections(at)
    ks = count_answer_keys(secs['s']) if secs['s'].strip() else set()
    km = count_answer_keys(secs['m']) if secs['m'].strip() else set()

    # 2026-12-08 修第六次：旧版 `if ks and km:` 任一为空就退并集兜底，
    # 而并集用 range(1, max(s,m)+1) —— 多选答案整段丢失仍报「覆盖 1 到 10」（case23）。
    # 现在两段都必须存在；缺哪段就判哪段，并集只作为提示，不作为通过依据。
    if not ks or not km:
        lack = []
        if not ks:
            lack.append('单选段（应有 %d 题）' % s)
        if not km:
            lack.append('多选段（应有 %d 题）' % m)
        bad('答案缺整段：%s —— 找不到「## 一、单选题答案」「## 二、多选题答案」这类分段标题，'
            '或该段里一个题号都没有。无法分段就不能核对题号，请把答案按单选/多选分成两段'
            % '、'.join(lack))
        return

    miss_s = sorted(set(range(1, s + 1)) - ks)
    miss_m = sorted(set(range(1, m + 1)) - km)
    if miss_s or miss_m:
        parts = []
        if miss_s:
            parts.append('单选缺 %s' % '、'.join(str(x) for x in miss_s[:12]))
        if miss_m:
            parts.append('多选缺 %s' % '、'.join(str(x) for x in miss_m[:12]))
        bad('答案缺题号：%s（习题：单选 %d / 多选 %d）' % ('；'.join(parts), s, m))
    else:
        ok('单选 %d 题 / 多选 %d 题，两段答案各自覆盖 1 到各自题数' % (s, m))


def _find_tool(name):
    """找 poppler 工具（pdfinfo / pdftotext）。

    不能写死路径：本机 poppler 在 Calibre 的 app\\bin 下，换台机器就没了。
    顺序：PATH → Calibre → TeX Live → poppler 常见安装位置。
    找不到时返回 None，由调用方报「页数读不出来」，而不是抛 NameError 被 except 吞掉
    —— 吞掉会变成「每份 PDF 都读不出来」，看起来像文件坏了，实际是工具没找到。
    """
    import shutil
    hit = shutil.which(name)
    if hit:
        return hit
    cands = [
        r'C:\Program Files\Calibre2\app\bin',
        r'C:\Program Files\Calibre2',
        r'D:\texlive\2025\bin\windows',
        r'C:\Program Files\poppler\bin',
        r'C:\Program Files (x86)\poppler\bin',
    ]
    for d in cands:
        p = os.path.join(d, name + '.exe')
        if os.path.exists(p):
            return p
    return None


PDFINFO = _find_tool('pdfinfo')
PDFTOTEXT = _find_tool('pdftotext')


def pdf_pages(p):
    if not PDFINFO:
        return None
    try:
        out = subprocess.run([PDFINFO, p], capture_output=True, text=True,
                             encoding='utf-8', errors='replace').stdout
        m = re.search(r'Pages:\s+(\d+)', out)
        return int(m.group(1)) if m else None
    except Exception:
        return None


def pdf_text(p):
    if not PDFTOTEXT:
        return ''
    try:
        out = subprocess.run([PDFTOTEXT, '-enc', 'UTF-8', p, '-'],
                             capture_output=True, text=True,
                             encoding='utf-8', errors='replace').stdout
        return out
    except Exception:
        return ''


def check_files(day_dir):
    """五文件必须齐全（0 先看这页 / 1 计划 / 2 讲义 / 3 习题 / 4 答案）。
    每份都要 .md 源 + .pdf 成品：只有 PDF 无法做文本校验，只有 md 说明没出片。"""
    want = ['0-', '1-', '2-', '3-', '4-']
    for w in want:
        p = find(day_dir, w)
        if not p:
            bad('缺 %s 开头的文件' % w)
            continue
        stem = os.path.splitext(p)[0]
        for ext in ('.md', '.pdf'):
            if not os.path.exists(stem + ext):
                bad('%s 缺 %s（.md 源与 .pdf 成品必须都在）'
                    % (os.path.basename(stem), ext))


def check_date(day_dir, exam, today, allow_past=False):
    """目录名形如 D1-12.7 / D3-12.9 → 解析出日期，与考试日期比，报告剩余天数。

    事故背景：包是按 12.7 到 12.13 排的，但 12.7 整段过去后包还是"完整"的，
    校验器全绿——它根本不知道日期已经过期。必须让它报出来。
    `allow_past=True` 只用于**用户明确说过"过期也照样执行、我自己补"**的场合，
    放行时仍然打印一行 WARN，让这件事留在日志里。
    """
    base = os.path.basename(day_dir.rstrip('\\/'))
    m = re.search(r'(\d{1,2})\.(\d{1,2})', base)
    if not m:
        bad('目录名里没有日期（应形如 D1-12.7）')
        return
    md, dd = int(m.group(1)), int(m.group(2))
    if not (1 <= md <= 12 and 1 <= dd <= 31):
        bad('目录名里的日期不合法：%d.%d' % (md, dd))
        return
    year = today.year
    try:
        this = datetime.date(year, md, dd)
    except ValueError:
        bad('目录名日期不存在：%d.%d' % (md, dd))
        return
    left = (exam - today).days
    if today > this:
        msg = ('这一天（%d.%d）已经过去了 %d 天'
               % (md, dd, (today - this).days))
        if allow_past:
            print('  [WARN] %s——已按用户确认放行（--allow-past），内容照样执行'
                  % msg)
        else:
            bad(msg + '——内容需要并入后续或明确作废')
    else:
        ok('日期 %d.%d，距今 %d 天' % (md, dd, (this - today).days))
    ok('距考试 %d 天（%s）' % (left, exam.isoformat()))
    if left < 0:
        bad('考试日期已过')


def check_pdfs(day_dir, pages_expected=None):
    pdfs = sorted(glob.glob(os.path.join(day_dir, '*.pdf')))
    if not pdfs:
        bad('目录里没有 PDF')
        return
    for p in pdfs:
        name = os.path.basename(p)
        n = pdf_pages(p)
        if n is None:
            bad('%s 页数读不出来' % name)
            continue
        if n < 2:
            bad('%s 只有 %d 页（< 2）' % (name, n))
        else:
            ok('%s %d 页' % (name, n))
        if name.startswith('2-') and n < 6:
            bad('%s 只有 %d 页，讲义通常 >= 6 页（可能讲得太薄）' % (name, n))
        # 页数契约：--pages "0=2,1=5,2=17,3=7,4=7" 精确匹配
        if pages_expected:
            key = name[0]
            if key in pages_expected and pages_expected[key] != n:
                bad('%s 页数 %d 与契约 %d 不符（内容增删后请同步契约）'
                    % (name, n, pages_expected[key]))

        t = pdf_text(p)
        if not t.strip():
            bad('%s 抽不出文本（可能是空页或全是图）' % name)
            continue
        if '\ufffd' in t:
            bad('%s 含 U+FFFD 替换字符（字体缺字）' % name)
        if re.search(r'[□▯]{2,}', t):
            bad('%s 含连续方块字符（字体缺字）' % name)


# ---------- main ----------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('day_dir')
    ap.add_argument('--minutes', type=int, default=0, help='声明这一天的分钟数')
    ap.add_argument('--effective', type=int, required=True,
                    help='有效学习分钟数（墙上时间×0.8）。必填：不填就等于不做容量检查，'
                         '会给出假绿。')
    ap.add_argument('--terms', default=None, help='terms.txt 路径，默认取项目根')
    ap.add_argument('--pages', default=None,
                    help='页数契约，形如 "0=2,1=5,2=17,3=7,4=7"')
    ap.add_argument('--exam', default=None, help='考试日期 YYYY-MM-DD，用于算剩余天数')
    ap.add_argument('--allow-past', action='store_true',
                    help='目录日期已过但用户明确要求照样执行时放行（会打 WARN）')
    args = ap.parse_args()

    d = os.path.abspath(args.day_dir)
    if not os.path.isdir(d):
        print('目录不存在：' + d)
        sys.exit(2)
    terms = args.terms or os.path.join(os.path.dirname(d), 'terms.txt')

    pages_expected = None
    if args.pages:
        pages_expected = {}
        for part in args.pages.split(','):
            k, v = part.split('=')
            pages_expected[k.strip()] = int(v)

    print('校验目录：' + d)
    print('')
    print('[0] 五文件齐全 + 日期')
    check_files(d)
    if args.exam:
        check_date(d, datetime.date.fromisoformat(args.exam),
                   datetime.date.today(), args.allow_past)
    else:
        skip('没给 --exam，日期检查未执行')
    print('[1/2] 计划表合计与容量')
    check_minutes(d, args.minutes, args.effective)
    print('[3/4] 讲义节号与交叉引用')
    check_sections(d)
    print('[5] 术语首现')
    check_terms(d, terms)
    print('[6] 题目与答案对齐')
    check_alignment(d)
    print('[7/8] PDF 页数与文本')
    check_pdfs(d, pages_expected)

    print('')
    print('通过 %d 项，失败 %d 项，跳过 %d 项' % (len(PASS), len(FAIL), len(SKIPPED)))
    if SKIPPED:
        print('')
        print('跳过（= 没检查，不是通过，请人工确认这些确实不适用）：')
        for s in SKIPPED:
            print('  - ' + s)
    if FAIL:
        print('')
        print('需要修：')
        for f in FAIL:
            print('  - ' + f)
        sys.exit(1)


if __name__ == '__main__':
    main()
