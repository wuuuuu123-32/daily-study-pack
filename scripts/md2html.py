# -*- coding: utf-8 -*-
"""把 md 转成排版好的 HTML，供 Chrome 打印成 PDF。

用法：python md2html.py <输入.md> [输出.html]
输出默认放 build/<同名>.html
"""
import io, re, html, sys, os

# BASE 默认取脚本所在目录的上一级（即项目根），也可用环境变量覆盖
BASE = os.environ.get('PACK_ROOT') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

if len(sys.argv) < 2:
    print('usage: md2html.py <in.md> [out.html]')
    print('       PACK_ROOT=<项目根> 可覆盖默认根目录')
    sys.exit(1)

src = sys.argv[1]
if not os.path.isabs(src):
    src = os.path.join(BASE, src)

if len(sys.argv) >= 3:
    out = sys.argv[2]
    if not os.path.isabs(out):
        out = os.path.join(BASE, out)
else:
    out = os.path.join(BASE, 'build', os.path.splitext(os.path.basename(src))[0] + '.html')

os.makedirs(os.path.dirname(out), exist_ok=True)
lines = io.open(src, encoding='utf-8').read().split('\n')
title = os.path.splitext(os.path.basename(src))[0]


def inline(s):
    s = s.replace("<br>", "\u0001BR\u0001")
    s = html.escape(s, quote=False)
    s = s.replace("\u0001BR\u0001", "<br>")
    s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
    s = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', s)
    s = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', r'<a href="\2">\1</a>', s)
    return s


out_lines = []
i = 0
n = len(lines)
in_list = False
in_code = False

while i < n:
    ln = lines[i]
    s = ln.rstrip()

    if s.startswith('```'):
        if in_code:
            out_lines.append('</pre>')
            in_code = False
        else:
            out_lines.append('<pre>')
            in_code = True
        i += 1
        continue
    if in_code:
        out_lines.append(html.escape(ln, quote=False))
        i += 1
        continue

    if s.strip() == '':
        if in_list:
            out_lines.append('</ul>')
            in_list = False
        out_lines.append('')
        i += 1
        continue

    if s.lstrip().startswith('|') and i + 1 < n and re.match(r'^\s*\|[\s\-:|]+\|\s*$', lines[i + 1]):
        if in_list:
            out_lines.append('</ul>')
            in_list = False
        header = [c.strip() for c in s.strip().strip('|').split('|')]
        out_lines.append('<table>')
        out_lines.append('<thead><tr>' + ''.join('<th>%s</th>' % inline(c) for c in header) + '</tr></thead>')
        out_lines.append('<tbody>')
        i += 2
        while i < n and lines[i].lstrip().startswith('|'):
            cells = [c.strip() for c in lines[i].strip().strip('|').split('|')]
            while len(cells) < len(header):
                cells.append('')
            cells = cells[:len(header)]
            out_lines.append('<tr>' + ''.join('<td>%s</td>' % inline(c) for c in cells) + '</tr>')
            i += 1
        out_lines.append('</tbody></table>')
        continue

    if re.match(r'^\s*---+\s*$', s):
        if in_list:
            out_lines.append('</ul>')
            in_list = False
        out_lines.append('<hr>')
        i += 1
        continue

    m = re.match(r'^(#{1,4})\s+(.*)$', s)
    if m:
        if in_list:
            out_lines.append('</ul>')
            in_list = False
        lvl = len(m.group(1))
        out_lines.append('<h%d>%s</h%d>' % (lvl, inline(m.group(2)), lvl))
        i += 1
        continue

    if s.lstrip().startswith('>'):
        if in_list:
            out_lines.append('</ul>')
            in_list = False
        buf = []
        while i < n and lines[i].lstrip().startswith('>'):
            buf.append(re.sub(r'^\s*>\s?', '', lines[i]))
            i += 1
        out_lines.append('<blockquote>')
        sub = '\n'.join(buf)
        for para in sub.split('\n'):
            if para.strip() == '':
                continue
            if para.lstrip().startswith('|'):
                out_lines.append('<div class="qtable">%s</div>' % inline(para.strip()))
            else:
                out_lines.append('<p>%s</p>' % inline(para.strip()))
        out_lines.append('</blockquote>')
        continue

    m = re.match(r'^(\s*)[-*]\s+(.*)$', ln)
    if m:
        if not in_list:
            out_lines.append('<ul>')
            in_list = True
        indent = len(m.group(1))
        cls = ' class="lvl2"' if indent >= 2 else ''
        out_lines.append('<li%s>%s</li>' % (cls, inline(m.group(2))))
        i += 1
        continue

    m = re.match(r'^\s*(\d+)\.\s+(.*)$', ln)
    if m:
        if not in_list:
            out_lines.append('<ul class="num">')
            in_list = True
        out_lines.append('<li><span class="num">%s.</span> %s</li>' % (m.group(1), inline(m.group(2))))
        i += 1
        continue

    if in_list:
        out_lines.append('</ul>')
        in_list = False
    out_lines.append('<p>%s</p>' % inline(s.strip()))
    i += 1

if in_list:
    out_lines.append('</ul>')
if in_code:
    out_lines.append('</pre>')

body = '\n'.join(out_lines)

CSS = u'''
@page { size: A4; margin: 14mm 12mm 14mm 12mm; }
* { box-sizing: border-box; }
body {
  font-family: "Microsoft YaHei", "微软雅黑", "PingFang SC", sans-serif;
  font-size: 10.2pt; line-height: 1.62; color: #1a1a1a; margin: 0;
  -webkit-print-color-adjust: exact; print-color-adjust: exact;
}
h1 { font-size: 19pt; color: #b3261e; border-bottom: 3px solid #b3261e;
     padding-bottom: 6px; margin: 0 0 12px 0; letter-spacing: .5px; }
h2 { font-size: 14pt; color: #fff; background: #b3261e; padding: 6px 10px;
     margin: 20px 0 10px 0; border-radius: 3px; page-break-after: avoid; }
h3 { font-size: 11.6pt; color: #b3261e; margin: 14px 0 6px 0;
     border-left: 4px solid #b3261e; padding-left: 8px; page-break-after: avoid; }
h4 { font-size: 10.8pt; color: #444; margin: 10px 0 4px 0; }
p { margin: 4px 0; }
strong { color: #b3261e; font-weight: 700; }
code { font-family: Consolas, "Courier New", monospace; font-size: 9pt;
       background: #f4f4f4; padding: 1px 4px; border-radius: 2px; color: #333; }
table { width: 100%; border-collapse: collapse; margin: 8px 0 12px 0;
        font-size: 9.2pt; page-break-inside: auto; }
thead { display: table-header-group; }
tr { page-break-inside: avoid; }
th { background: #f2e6e5; color: #7a1a15; font-weight: 700; text-align: left;
     padding: 5px 7px; border: 1px solid #d8c4c2; }
td { padding: 5px 7px; border: 1px solid #ddd; vertical-align: top; }
tbody tr:nth-child(even) td { background: #fbfbfb; }
blockquote { margin: 8px 0; padding: 8px 12px; background: #fdf6e8;
             border-left: 4px solid #e0a800; font-size: 9.6pt; }
blockquote p { margin: 3px 0; }
blockquote strong { color: #8a5a00; }
hr { border: none; border-top: 1px dashed #ccc; margin: 14px 0; }
ul { margin: 5px 0 5px 0; padding-left: 20px; }
li { margin: 2px 0; }
ul.num { list-style: none; padding-left: 6px; }
ul.num li { margin: 3px 0; }
ul.num .num { color: #b3261e; font-weight: 700; margin-right: 4px; }
pre { background: #f7f7f7; border: 1px solid #e0e0e0; border-radius: 3px;
      padding: 8px 10px; font-size: 8.8pt; line-height: 1.45;
      font-family: Consolas, "Courier New", monospace; white-space: pre-wrap;
      page-break-inside: avoid; }
a { color: #0b57d0; text-decoration: none; }
.pb { page-break-before: always; }
'''

HTML = u'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>%s</title>
<style>%s</style></head>
<body>
%s
</body></html>''' % (html.escape(title), CSS, body)

io.open(out, 'w', encoding='utf-8', newline='\n').write(HTML)
print('HTML ->', out, len(HTML), 'chars')
