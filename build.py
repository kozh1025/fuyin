# -*- coding: utf-8 -*-
"""
分隊入口網 建置腳本

掃描 content/ 目錄結構，產出 docs/（GitHub Pages 根目錄）。

目錄約定
--------
content/<區塊>/<類別>/
  區塊、類別的資料夾名可加數字前綴控制排序，顯示時會去掉：
    10-生活/  →  顯示「生活」，排在 20-公務 前面

類別型態（由該類別資料夾內的 _index.md 的 type: 決定，預設 gallery）
  gallery  圖片卡片牆。掃描 *.jpg/*.png，同名 .md 為選配的補充資料
           （frontmatter 可寫 phone: 電話，會顯示在卡片標題下方並可點擊撥打）。
           類別 _index.md 寫 share: false，卡片就不顯示「傳到 LINE」。
  doc      業務說明頁。_index.md 為內文，files/ 內的檔案成為附件下載區。
  files    純檔案清單。files/ 內的檔案（沒有的話就掃類別資料夾本身）。
  work     文字範本卡片牆。_index.md 內文用 `## 標題` 切成多張卡，
           每張卡附一顆「複製文字」按鈕，直接複製該段原始文字。
  embed    整頁嵌入。_index.md 寫 src: 檔名，把資料夾內那支獨立網頁
           （例如懶到底）用 iframe 嵌在內容區，不跳頁、程式碼也不用合併。

區塊資料夾的 _index.md 可寫 hide_label: true，側欄就不顯示該區塊小標題
（用來把單一項目直接貼在側欄最上面）。

新增一個業務 = 開一個資料夾，不需要改這支腳本。
"""
import html
import json
import re
import shutil
from pathlib import Path
from urllib.parse import quote

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

BASE = Path(__file__).parent
CONTENT = BASE / 'content'
DOCS = BASE / 'docs'
ASSETS = DOCS / 'assets'

IMAGE_EXT = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}
THUMB_WIDTH = 480
THUMB_QUALITY = 74
DOC_IMG_WIDTH = 1600
DOC_IMG_QUALITY = 82
DOC_IMG_SIZE_THRESHOLD = 400 * 1024

ORDER_RE = re.compile(r'^(\d+)[-_](.+)$')


# --------------------------------------------------------------------------
# 目錄名稱：數字前綴 → 排序權重
# --------------------------------------------------------------------------

def parse_name(name: str):
    """'10-生活' → (10, '生活')；沒有前綴的排到最後，依名稱排。"""
    m = ORDER_RE.match(name)
    if m:
        return int(m.group(1)), m.group(2)
    return 9999, name


def sorted_dirs(d: Path):
    subs = [p for p in d.iterdir() if p.is_dir() and not p.name.startswith(('_', '.'))]
    return sorted(subs, key=lambda p: (parse_name(p.name), p.name))


# --------------------------------------------------------------------------
# Frontmatter：不依賴 PyYAML，只支援 key: value 與逗號分隔的 tags
# --------------------------------------------------------------------------

LIST_KEYS = {'tags'}


def parse_frontmatter(text: str):
    """回傳 (meta_dict, body_markdown)。沒有 frontmatter 就回 ({}, 全文)。"""
    if not text.startswith('---'):
        return {}, text
    parts = text.split('---', 2)
    if len(parts) < 3:
        return {}, text
    meta = {}
    for line in parts[1].strip().splitlines():
        line = line.strip()
        if not line or line.startswith('#') or ':' not in line:
            continue
        key, _, val = line.partition(':')
        key, val = key.strip(), val.strip()
        if key in LIST_KEYS:
            meta[key] = [t.strip() for t in val.split(',') if t.strip()]
        else:
            meta[key] = val
    return meta, parts[2].strip()


def read_md(p: Path):
    if not p.exists():
        return {}, ''
    return parse_frontmatter(p.read_text(encoding='utf-8').strip())


# --------------------------------------------------------------------------
# Mini markdown → HTML（夠用於業務說明：標題、清單、粗體、連結、引言、程式碼）
# --------------------------------------------------------------------------

def inline_md(s: str) -> str:
    s = html.escape(s)
    s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
    s = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', s)
    s = re.sub(r'(?<!\*)\*([^*]+)\*(?!\*)', r'<em>\1</em>', s)
    s = re.sub(
        r'\[([^\]]+)\]\(([^)]+)\)',
        lambda m: f'<a href="{html.escape(m.group(2), quote=True)}" '
                  f'target="_blank" rel="noopener">{m.group(1)}</a>',
        s,
    )
    return s


def render_md(text: str) -> str:
    """有序清單會被渲染成帶編號的步驟卡片，這是業務說明的主要用途。"""
    if not text.strip():
        return ''
    out, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # 圍欄程式碼區塊：整段原樣輸出，不做任何 inline 解析
        if stripped.startswith('```'):
            i += 1
            buf = []
            while i < len(lines) and not lines[i].strip().startswith('```'):
                buf.append(lines[i])
                i += 1
            i += 1  # 跳過收尾的 ```
            out.append(f'<pre><code>{html.escape(chr(10).join(buf))}</code></pre>')
            continue

        m = re.match(r'^(#{1,4})\s+(.*)', stripped)
        if m:
            lv = len(m.group(1))
            out.append(f'<h{lv}>{inline_md(m.group(2))}</h{lv}>')
            i += 1
            continue

        # 有序清單 → 步驟
        if re.match(r'^\d+[.)]\s+', stripped):
            steps = []
            while i < len(lines) and re.match(r'^\d+[.)]\s+', lines[i].strip()):
                steps.append(re.sub(r'^\d+[.)]\s+', '', lines[i].strip()))
                i += 1
            items = ''.join(
                f'<li><span class="step-num">{n}</span>'
                f'<div class="step-text">{inline_md(s)}</div></li>'
                for n, s in enumerate(steps, 1)
            )
            out.append(f'<ol class="steps">{items}</ol>')
            continue

        # 無序清單
        if re.match(r'^[-*+]\s+', stripped):
            items = []
            while i < len(lines) and re.match(r'^[-*+]\s+', lines[i].strip()):
                items.append(re.sub(r'^[-*+]\s+', '', lines[i].strip()))
                i += 1
            body = ''.join(f'<li>{inline_md(x)}</li>' for x in items)
            out.append(f'<ul class="bullets">{body}</ul>')
            continue

        # 引言 → 注意事項
        if stripped.startswith('>'):
            quote_lines = []
            while i < len(lines) and lines[i].strip().startswith('>'):
                quote_lines.append(lines[i].strip().lstrip('>').strip())
                i += 1
            out.append(f'<blockquote>{inline_md(" ".join(quote_lines))}</blockquote>')
            continue

        # 段落
        para = []
        while i < len(lines) and lines[i].strip() and not re.match(
            r'^(#{1,4}\s|[-*+]\s|\d+[.)]\s|>|```)', lines[i].strip()
        ):
            para.append(lines[i].strip())
            i += 1
        if para:
            out.append(f'<p>{inline_md(" ".join(para))}</p>')

    return '\n'.join(out)


def parse_works(text: str):
    """work 型：用 `## 標題` 切段，每段的原始文字整段保留（供直接複製），不跑 inline_md。"""
    works = []
    title, buf = None, []
    for line in text.splitlines():
        m = re.match(r'^##\s+(.+)', line.strip())
        if m:
            if title is not None:
                works.append({'title': title, 'text': '\n'.join(buf).strip('\n')})
            title, buf = m.group(1).strip(), []
        elif title is not None:
            buf.append(line)
    if title is not None:
        works.append({'title': title, 'text': '\n'.join(buf).strip('\n')})
    return works


def extract_copy_blocks(text: str):
    """doc/files 型內文可用 `## 📋 標題` 標記一段可直接複製文字的卡片（放在頁面最上面）。
    回傳 (卡片清單, 拿掉這些區塊後剩下的內文)，剩下的內文照樣跑 render_md。"""
    works, body_lines = [], []
    lines, i = text.splitlines(), 0
    while i < len(lines):
        m = re.match(r'^##\s+📋\s*(.+)', lines[i].strip())
        if not m:
            body_lines.append(lines[i])
            i += 1
            continue
        title, buf = m.group(1).strip(), []
        i += 1
        while i < len(lines) and not re.match(r'^#{1,4}\s+', lines[i].strip()):
            buf.append(lines[i])
            i += 1
        works.append({'title': title, 'text': '\n'.join(buf).strip('\n')})
    return works, '\n'.join(body_lines)


# --------------------------------------------------------------------------
# 資產：複製原檔 + 產生縮圖
# --------------------------------------------------------------------------

_stats = {'copied': 0, 'thumbed': 0, 'skipped': 0}
_written = set()  # 這次建置實際產出的資產（用來清掉孤兒檔）


def copy_asset(src: Path, rel_dir: str) -> str:
    """複製到 docs/assets/<rel_dir>/，回傳給 HTML 用的 URL。"""
    dest_dir = ASSETS / rel_dir
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    if not dest.exists() or src.stat().st_mtime > dest.stat().st_mtime:
        shutil.copy2(src, dest)
        _stats['copied'] += 1
    else:
        _stats['skipped'] += 1
    _written.add(dest.resolve())
    return 'assets/' + quote(f'{rel_dir}/{src.name}')


def make_thumb(src: Path, rel_dir: str) -> str:
    """產生縮圖；沒有 Pillow 就退回原圖（只是比較吃流量，不會壞）。"""
    if not HAS_PIL:
        return copy_asset(src, rel_dir)
    dest_dir = ASSETS / rel_dir / 'thumbs'
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / (src.stem + '.webp')
    if not dest.exists() or src.stat().st_mtime > dest.stat().st_mtime:
        with Image.open(src) as im:
            im = im.convert('RGB')
            w, h = im.size
            if w > THUMB_WIDTH:
                im = im.resize(
                    (THUMB_WIDTH, round(h * THUMB_WIDTH / w)), Image.LANCZOS
                )
            im.save(dest, 'WEBP', quality=THUMB_QUALITY, method=6)
        _stats['thumbed'] += 1
    _written.add(dest.resolve())
    return 'assets/' + quote(f'{rel_dir}/thumbs/{dest.name}')


def make_doc_image(src: Path, rel_dir: str) -> str:
    """doc 頁內嵌大圖：超過門檻才縮寬＋轉 JPEG 壓縮，避免手機讀圖太慢；
    本來就夠小的原圖（掃描件、截圖）直接原樣複製，不重壓一次。"""
    if not HAS_PIL or src.stat().st_size <= DOC_IMG_SIZE_THRESHOLD:
        return copy_asset(src, rel_dir)
    dest_dir = ASSETS / rel_dir
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / (src.stem + '.jpg')
    if not dest.exists() or src.stat().st_mtime > dest.stat().st_mtime:
        with Image.open(src) as im:
            im = im.convert('RGB')
            w, h = im.size
            if w > DOC_IMG_WIDTH:
                im = im.resize(
                    (DOC_IMG_WIDTH, round(h * DOC_IMG_WIDTH / w)), Image.LANCZOS
                )
            im.save(dest, 'JPEG', quality=DOC_IMG_QUALITY, optimize=True)
        _stats['copied'] += 1
    _written.add(dest.resolve())
    return 'assets/' + quote(f'{rel_dir}/{dest.name}')


def human_size(n: int) -> str:
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024:
            return f'{n:.0f} {unit}' if unit == 'B' else f'{n:.1f} {unit}'
        n /= 1024
    return f'{n:.1f} TB'


def collect_files(d: Path, rel_dir: str):
    if not d.exists():
        return []
    out = []
    for f in sorted(d.iterdir()):
        if not f.is_file() or f.name.startswith(('_', '.')):
            continue
        out.append({
            'name': f.name,
            'stem': f.stem,
            'ext': f.suffix.lstrip('.').upper(),
            'size': human_size(f.stat().st_size),
            'url': copy_asset(f, rel_dir),
        })
    return out


# --------------------------------------------------------------------------
# 掃描 content/
# --------------------------------------------------------------------------

def build_gallery(cat_dir: Path, rel_dir: str, path_id: str, share: bool = True):
    items = []
    def _ord(f):
        try:
            return (int(read_md(f.with_suffix('.md'))[0].get('order', 50)), f.name)
        except ValueError:
            return (50, f.name)
    for f in sorted(cat_dir.iterdir(), key=_ord):
        if not f.is_file() or f.suffix.lower() not in IMAGE_EXT:
            continue
        if f.name.startswith(('_', '.')):
            continue
        meta, body = read_md(f.with_suffix('.md'))
        title = meta.get('title', f.stem)
        # 圖旁邊的同名資料夾 = 這張圖的附件（懶人包的可下載檔案）
        attach = cat_dir / f.stem
        files = collect_files(attach, f'{rel_dir}/{f.stem}') if attach.is_dir() else []
        items.append({
            'id': f'{path_id}/{f.stem}',
            'title': title,
            'img': copy_asset(f, rel_dir),
            'thumb': make_thumb(f, rel_dir),
            'share': share,
            'group': meta.get('group', ''),
            'phone': meta.get('phone', ''),
            'address': meta.get('address', ''),
            'tags': meta.get('tags', []),
            'note': render_md(body),
            'files': files,
            'search': ' '.join([
                title, meta.get('group', ''), meta.get('address', ''),
                ' '.join(meta.get('tags', [])), body,
                ' '.join(x['name'] for x in files),
            ]).lower(),
        })
    return items


def build_category(sec_slug: str, cat_dir: Path):
    order, cat_name = parse_name(cat_dir.name)
    meta, body = read_md(cat_dir / '_index.md')
    cat_slug = meta.get('title', cat_name)
    path_id = f'{sec_slug}/{cat_slug}'
    rel_dir = f'{sec_slug}/{cat_slug}'
    ctype = meta.get('type', 'gallery')

    cat = {
        'id': path_id,
        'name': cat_slug,
        'icon': meta.get('icon', ''),
        'type': ctype,
        'desc': meta.get('desc', ''),
        'body': render_md(body),
        'items': [],
        'files': [],
        'images': [],
        'works': [],
        'embed': '',
    }

    if ctype == 'gallery':
        # _index.md 寫 share: false → 這個類別的卡片不顯示「傳到 LINE」
        share = meta.get('share', 'true').strip().lower() != 'false'
        cat['items'] = build_gallery(cat_dir, rel_dir, path_id, share)
        cat['count'] = len(cat['items'])
    elif ctype == 'work':
        # work 型：整份 _index.md 用 `## 標題` 切成多個可直接複製文字的項目卡。
        cat['works'] = parse_works(body)
        cat['body'] = ''
        cat['count'] = len(cat['works'])
    elif ctype == 'embed':
        # embed 型：把資料夾內一支獨立的網頁（src: 檔名）整頁嵌在內容區，
        # 用來把懶到底這種自己有 JS/資料庫的小 app 併進站內，不跳頁也不混程式碼。
        src_name = meta.get('src', '')
        src = cat_dir / src_name
        if not src_name or not src.is_file():
            raise SystemExit(f'{cat_dir / "_index.md"} 的 type: embed 需要 src: 指到資料夾內的網頁檔')
        cat['embed'] = copy_asset(src, rel_dir)
        # 同層的 data/：網頁需要時才下載的大檔案（模型、照片），原樣複製
        if (cat_dir / 'data').is_dir():
            for f in sorted((cat_dir / 'data').iterdir()):
                copy_asset(f, f'{rel_dir}/data')
        # height: full → 內嵌框佔滿視窗高度（3D 模擬這類整頁 app 用），不依內容量高
        cat['embedFull'] = meta.get('height', '').strip().lower() == 'full'
        cat['count'] = 0
    else:
        # `## 📋 標題` 區塊抽成可複製文字卡，顯示在頁面最上面；剩下的內文才跑一般 markdown。
        cat['works'], rest_body = extract_copy_blocks(body)
        cat['body'] = render_md(rest_body)
        files_dir = cat_dir / 'files'
        if files_dir.exists():
            cat['files'] = collect_files(files_dir, f'{rel_dir}/files')
        elif ctype == 'files':
            cat['files'] = collect_files(cat_dir, f'{rel_dir}/files')
        # doc 頁可把資料夾內的圖片依序直接內嵌顯示（例如公文掃描頁）
        if ctype == 'doc':
            for f in sorted(cat_dir.iterdir()):
                if (f.is_file() and f.suffix.lower() in IMAGE_EXT
                        and not f.name.startswith(('_', '.'))):
                    cat['images'].append({
                        'full': make_doc_image(f, rel_dir),
                        'alt': parse_name(f.stem)[1],
                    })
        cat['count'] = len(cat['files'])

    cat['search'] = ' '.join(
        [cat_slug, meta.get('desc', ''), body]
        + [f['name'] for f in cat['files']]
        + [im['alt'] for im in cat['images']]
    ).lower()
    return cat


def scan():
    if not CONTENT.exists():
        raise SystemExit(f'找不到 content/ 目錄：{CONTENT}')
    sections = []
    for sec_dir in sorted_dirs(CONTENT):
        _, sec_name = parse_name(sec_dir.name)
        smeta, _ = read_md(sec_dir / '_index.md')
        sec_slug = smeta.get('title', sec_name)
        cats = [build_category(sec_slug, c) for c in sorted_dirs(sec_dir)]
        cats = [c for c in cats if c['count'] or c['body'] or c['images'] or c['embed']]
        if cats:
            sections.append({
                'id': sec_slug,
                'name': sec_slug,
                'icon': smeta.get('icon', ''),
                # hide_label: true → 側欄不顯示這個區塊的小標題，項目直接貼在最上面
                'hideLabel': smeta.get('hide_label', '').lower() == 'true',
                'categories': cats,
            })
    return sections


# --------------------------------------------------------------------------
# HTML
# --------------------------------------------------------------------------

TEMPLATE = r'''<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>分隊資訊站</title>
<meta name="theme-color" content="#fafafa">
<script>try{if(localStorage.getItem('fendui-theme')==='dark')document.documentElement.dataset.theme='dark'}catch(e){}</script>
<style>
  *,*::before,*::after{box-sizing:border-box;margin:0;padding:0}
  body{
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Microsoft JhengHei","PingFang TC",sans-serif;
    color:var(--c-text);line-height:1.6;
    -webkit-font-smoothing:antialiased;
  }
  .layout{display:flex;min-height:100vh}

  /* ---------- Sidebar ---------- */
  .sidebar{
    width:250px;flex-shrink:0;
    background:var(--c-side);border-right:1px solid var(--c-line);
    padding:24px 12px;position:sticky;top:0;height:100vh;overflow-y:auto;
    transition:margin-left .2s;
  }
  body.sidebar-toggled .sidebar{margin-left:-250px}
  .brand{
    display:flex;align-items:center;gap:8px;
    font-size:16px;font-weight:600;color:var(--c-ink);padding:44px 10px 18px 10px;
  }
  .sec-label{
    font-size:11px;font-weight:700;color:var(--c-mute);
    letter-spacing:.08em;padding:14px 12px 6px;text-transform:uppercase;
  }
  .nav-item{
    display:flex;align-items:center;gap:10px;
    padding:10px 12px;margin-bottom:2px;border-radius:8px;cursor:pointer;
    font-size:14.5px;color:var(--c-text2);user-select:none;
    transition:background .15s,color .15s;
  }
  .nav-item:hover{background:var(--c-hover)}
  .nav-item.active{background:var(--c-abg);color:var(--c-accent);font-weight:600}
  .nav-icon{width:18px;text-align:center;flex-shrink:0;font-size:15px}
  .nav-count{margin-left:auto;color:var(--c-mute);font-size:12.5px}
  .nav-item.active .nav-count{color:var(--c-accent)}
  .sidebar-toggle{
    display:flex;position:fixed;top:10px;left:14px;z-index:10000;
    width:34px;height:34px;border-radius:8px;background:var(--c-card);
    border:1px solid var(--c-line);align-items:center;justify-content:center;
    cursor:pointer;font-size:17px;color:var(--c-ink);box-shadow:0 1px 4px rgba(0,0,0,.1);
  }
  .sidebar-toggle:hover{background:var(--c-hover)}

  /* ---------- Main ---------- */
  .main{flex:1;min-width:0;padding:30px 40px 60px;max-width:1400px}
  .top-bar{display:flex;align-items:center;gap:16px;margin-bottom:8px}
  .page-title{font-size:22px;font-weight:600;color:var(--c-ink);display:flex;align-items:baseline;gap:10px}
  .page-title .count{font-size:14px;color:var(--c-mute);font-weight:400}
  .page-desc{color:var(--c-sub);font-size:14px;margin-bottom:22px}
  .search{position:relative;flex:1;max-width:400px;margin-left:auto}
  .search-icon{position:absolute;left:14px;top:50%;transform:translateY(-50%);color:var(--c-mute);font-size:15px;pointer-events:none}
  .search input{
    width:100%;padding:10px 16px 10px 40px;
    border:1px solid var(--c-line2);border-radius:10px;font-size:14px;
    background:var(--c-card);font-family:inherit;transition:border-color .15s,box-shadow .15s;
  }
  .search input:focus{outline:none;border-color:var(--c-focus);box-shadow:0 0 0 3px rgba(245,158,11,.12)}

  /* ---------- Gallery ---------- */
  /* 一排最多 6 張：每欄至少是容器寬度的 1/6（扣掉 5 個間距），再寬也不會擠出第 7 欄 */
  .gallery-group{grid-column:1/-1;margin:14px 0 -4px;padding:6px 0 8px;font-size:17px;font-weight:700;color:var(--c-text);border-bottom:2px solid var(--c-line3)}
  .gallery-group:first-child{margin-top:0}
  .gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(max(160px,calc((100% - 100px)/6)),1fr));gap:20px}
  .card{
    background:var(--c-card);border:1px solid var(--c-line);border-radius:12px;overflow:hidden;
    display:flex;flex-direction:column;transition:box-shadow .2s,transform .2s;
  }
  .card:hover{box-shadow:0 4px 16px rgba(0,0,0,.06);transform:translateY(-2px)}
  .card-image-wrap{aspect-ratio:3/4;background:var(--c-hover);overflow:hidden;cursor:zoom-in;position:relative}
  .card-image{width:100%;height:100%;object-fit:cover;display:block;transition:transform .3s}
  .card:hover .card-image{transform:scale(1.03)}
  .dl-badge{
    position:absolute;top:8px;right:8px;
    background:rgba(17,24,39,.82);color:#fff;font-size:12px;font-weight:600;
    padding:3px 9px;border-radius:99px;
  }
  .card-body{padding:14px 16px 16px;display:flex;flex-direction:column;gap:8px;flex:1}
  .card-title{font-size:15px;font-weight:600;color:var(--c-ink)}
  .card-meta{font-size:12.5px;color:var(--c-sub);display:flex;flex-direction:column;gap:3px}
  .card-meta a{color:var(--c-accent);text-decoration:none}
  .card-meta a:hover{text-decoration:underline}
  .tags{display:flex;flex-wrap:wrap;gap:5px}
  .tag{background:var(--c-abg);color:var(--c-accent);font-size:11px;padding:2px 8px;border-radius:99px;font-weight:500}
  .card-note{font-size:12.5px;color:var(--c-sub);border-top:1px solid var(--c-soft);padding-top:8px}
  .card-note p{margin:0}
  .card-files{display:flex;flex-direction:column;gap:6px;margin-top:auto}
  .chip{
    display:flex;align-items:center;gap:9px;padding:8px 10px;width:100%;
    border:1px solid var(--c-line2);border-radius:8px;background:var(--c-card);cursor:pointer;
    font-family:inherit;text-align:left;
    transition:border-color .15s,background .15s;
  }
  .chip:hover{border-color:#06c755;background:var(--c-okbg)}
  .chip-ext{
    flex-shrink:0;font-size:10px;font-weight:700;color:var(--c-accent);background:var(--c-abg);
    padding:3px 6px;border-radius:5px;min-width:36px;text-align:center;
  }
  .chip-name{font-size:13px;color:var(--c-text2);font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .chip-line{
    margin-left:auto;flex-shrink:0;white-space:nowrap;
    font-size:12px;font-weight:700;color:#fff;background:#06c755;
    padding:5px 10px;border-radius:6px;
  }
  .card-actions{display:flex;gap:8px;margin-top:auto;padding-top:4px}
  .btn{
    display:inline-flex;align-items:center;justify-content:center;gap:5px;
    padding:8px 12px;border-radius:8px;font-size:13px;font-weight:500;
    cursor:pointer;border:1px solid transparent;text-decoration:none;
    font-family:inherit;flex:1;transition:background .15s,border-color .15s;
  }
  .btn-line{background:#06c755;color:#fff}
  .btn-line:hover{background:#05a648}
  .btn-copy{background:var(--c-card);color:var(--c-text3);border-color:var(--c-line2)}
  .btn-copy:hover{background:var(--c-hover2);border-color:var(--c-line4)}
  .btn.copied{background:#10b981;color:#fff;border-color:#10b981}

  /* ---------- Doc ---------- */
  .doc{background:var(--c-card);border:1px solid var(--c-line);border-radius:12px;padding:32px 36px;max-width:820px}
  .doc h1{font-size:20px;margin:26px 0 12px;color:var(--c-ink);font-weight:600}
  .doc h2{font-size:18px;margin:28px 0 12px;color:var(--c-ink);font-weight:600}
  .doc h1:first-child,.doc h2:first-child{margin-top:0}
  .doc h3{font-size:15.5px;margin:20px 0 8px;color:var(--c-text2);font-weight:600}
  .doc h4{font-size:14.5px;margin:16px 0 6px;color:var(--c-text3);font-weight:600}
  .doc p{margin:10px 0;color:var(--c-text2);font-size:14.5px}
  .doc code{background:var(--c-soft);padding:2px 6px;border-radius:4px;font-size:13px;font-family:ui-monospace,Menlo,Consolas,monospace}
  .doc pre{
    background:var(--c-pre);padding:14px 16px;border-radius:8px;
    overflow-x:auto;margin:14px 0;
  }
  .doc pre code{
    background:none;padding:0;color:#e5e7eb;font-size:12.5px;line-height:1.7;
    white-space:pre;
  }
  .doc a{color:var(--c-accent)}
  .doc blockquote{
    border-left:3px solid var(--c-focus);background:var(--c-qbg);
    padding:12px 16px;margin:16px 0;border-radius:0 8px 8px 0;
    color:var(--c-qink);font-size:14px;
  }
  .bullets{margin:10px 0 10px 20px;color:var(--c-text2);font-size:14.5px}
  .bullets li{margin:5px 0}
  .steps{list-style:none;margin:16px 0;display:flex;flex-direction:column;gap:2px}
  .steps li{display:flex;gap:14px;padding:12px 0;border-bottom:1px solid var(--c-soft)}
  .steps li:last-child{border-bottom:none}
  .step-num{
    flex-shrink:0;width:26px;height:26px;border-radius:50%;
    background:var(--c-abg);color:var(--c-accent);font-size:13px;font-weight:700;
    display:flex;align-items:center;justify-content:center;margin-top:1px;
  }
  .step-text{font-size:14.5px;color:var(--c-text2);padding-top:2px}

  /* ---------- Doc inline images ---------- */
  .doc-images{display:flex;flex-direction:column;gap:16px;max-width:820px;margin-top:20px}
  .doc-image{
    width:100%;height:auto;display:block;background:var(--c-hover);
    border:1px solid var(--c-line);border-radius:10px;cursor:zoom-in;
  }

  /* ---------- Embed（整頁嵌入的小 app）---------- */
  /* 高度由 fitEmbed() 依內頁實際內容調整，讓它看起來就是這一頁的內容而不是一個黑框 */
  .embed-frame{display:block;color-scheme:light;width:100%;height:320px;border:0;background:transparent}
  .embed-frame.full{height:calc(100dvh - 170px);min-height:480px;border-radius:12px}

  /* ---------- Work ---------- */
  .work-list{display:grid;grid-template-columns:repeat(2,1fr);gap:14px;max-width:820px}
  .work-card{background:var(--c-card);border:1px solid var(--c-line);border-radius:12px;padding:16px 18px}
  .work-card-head{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px}
  .work-card-title{font-size:15px;font-weight:600;color:var(--c-ink)}
  .work-card-head .btn{flex:none}
  .work-text{
    white-space:pre-wrap;word-break:break-word;
    font-size:13.5px;color:var(--c-text2);line-height:1.7;
  }

  /* ---------- Files ---------- */
  .files{margin-top:28px;max-width:820px}
  .files-head{font-size:13px;font-weight:700;color:var(--c-mute);letter-spacing:.06em;margin-bottom:10px}
  .file-row{
    display:flex;align-items:center;gap:14px;background:var(--c-card);
    border:1px solid var(--c-line);border-radius:10px;padding:13px 16px;margin-bottom:8px;
    color:inherit;
  }
  .file-ext{
    flex-shrink:0;width:44px;height:44px;border-radius:8px;background:var(--c-abg);
    color:var(--c-accent);font-size:10.5px;font-weight:700;
    display:flex;align-items:center;justify-content:center;
  }
  .file-info{flex:1;min-width:0}
  .file-name{font-size:14.5px;color:var(--c-ink);font-weight:500}
  .file-size{font-size:12.5px;color:var(--c-mute);margin-top:1px}
  .btn-fileline{
    flex-shrink:0;font-size:13px;font-weight:700;color:#fff;background:#06c755;
    border:none;border-radius:8px;padding:9px 16px;cursor:pointer;font-family:inherit;
  }
  .btn-fileline:hover{background:#05a648}

  /* ---------- Search results ---------- */
  .result-group{margin-bottom:28px}
  .result-label{
    font-size:12px;font-weight:700;color:var(--c-mute);letter-spacing:.06em;
    margin-bottom:10px;padding-bottom:6px;border-bottom:1px solid var(--c-line);
  }

  /* ---------- Modal ---------- */
  .modal{display:none;position:fixed;inset:0;background:rgba(0,0,0,.92);z-index:1000;justify-content:center;align-items:center;padding:24px}
  .modal.open{display:flex}
  .modal-inner{display:flex;flex-direction:column;gap:14px;align-items:center;max-width:100%;max-height:100%}
  .modal-inner img{max-width:100%;max-height:calc(100vh - 150px);border-radius:6px;object-fit:contain}
  .modal-files{display:flex;flex-wrap:wrap;gap:8px;justify-content:center;max-width:680px}
  .chip-dark{background:rgba(255,255,255,.08);border-color:rgba(255,255,255,.18)}
  .chip-dark:hover{background:rgba(255,255,255,.16);border-color:#06c755}
  .chip-dark .chip-name{color:#f3f4f6}
  .chip-dark .chip-ext{background:rgba(245,158,11,.2);color:#fcd34d}
  .modal-close{
    position:absolute;top:16px;right:20px;color:#fff;font-size:32px;line-height:1;
    background:none;border:none;cursor:pointer;width:44px;height:44px;border-radius:50%;
    display:flex;align-items:center;justify-content:center;transition:background .15s;
  }
  .modal-close:hover{background:rgba(255,255,255,.12)}

  .empty{text-align:center;padding:80px 20px;color:var(--c-mute);font-size:15px}
  .toast{
    position:fixed;bottom:32px;left:50%;transform:translateX(-50%) translateY(100px);
    background:var(--c-toast);color:var(--c-toastink);padding:12px 20px;border-radius:8px;font-size:14px;
    z-index:2000;opacity:0;transition:opacity .2s,transform .2s;pointer-events:none;
  }
  .toast.show{opacity:1;transform:translateX(-50%) translateY(0)}

  /* ---------- 日夜主題：兩套顏色 ---------- */
  @property --c-bg{syntax:'<color>';inherits:true;initial-value:#fafafa}
  @property --c-side{syntax:'<color>';inherits:true;initial-value:#ffffff}
  @property --c-card{syntax:'<color>';inherits:true;initial-value:#ffffff}
  @property --c-line{syntax:'<color>';inherits:true;initial-value:#eeeeee}
  @property --c-line2{syntax:'<color>';inherits:true;initial-value:#e5e7eb}
  @property --c-line3{syntax:'<color>';inherits:true;initial-value:#dddddd}
  @property --c-line4{syntax:'<color>';inherits:true;initial-value:#d1d5db}
  @property --c-soft{syntax:'<color>';inherits:true;initial-value:#f3f4f6}
  @property --c-hover{syntax:'<color>';inherits:true;initial-value:#f5f5f5}
  @property --c-hover2{syntax:'<color>';inherits:true;initial-value:#f9fafb}
  @property --c-ink{syntax:'<color>';inherits:true;initial-value:#111111}
  @property --c-text{syntax:'<color>';inherits:true;initial-value:#1f2937}
  @property --c-text2{syntax:'<color>';inherits:true;initial-value:#374151}
  @property --c-text3{syntax:'<color>';inherits:true;initial-value:#4b5563}
  @property --c-sub{syntax:'<color>';inherits:true;initial-value:#6b7280}
  @property --c-mute{syntax:'<color>';inherits:true;initial-value:#9ca3af}
  @property --c-accent{syntax:'<color>';inherits:true;initial-value:#c2410c}
  @property --c-abg{syntax:'<color>';inherits:true;initial-value:#fff4ea}
  @property --c-focus{syntax:'<color>';inherits:true;initial-value:#f59e0b}
  @property --c-okbg{syntax:'<color>';inherits:true;initial-value:#f0fdf4}
  @property --c-qbg{syntax:'<color>';inherits:true;initial-value:#fffbeb}
  @property --c-qink{syntax:'<color>';inherits:true;initial-value:#92400e}
  @property --c-toast{syntax:'<color>';inherits:true;initial-value:#111111}
  @property --c-toastink{syntax:'<color>';inherits:true;initial-value:#ffffff}
  @property --c-pre{syntax:'<color>';inherits:true;initial-value:#1f2937}
  :root{--c-bg:#fafafa;--c-side:#ffffff;--c-card:#ffffff;--c-line:#eeeeee;--c-line2:#e5e7eb;--c-line3:#dddddd;--c-line4:#d1d5db;--c-soft:#f3f4f6;--c-hover:#f5f5f5;--c-hover2:#f9fafb;--c-ink:#111111;--c-text:#1f2937;--c-text2:#374151;--c-text3:#4b5563;--c-sub:#6b7280;--c-mute:#9ca3af;--c-accent:#c2410c;--c-abg:#fff4ea;--c-focus:#f59e0b;--c-okbg:#f0fdf4;--c-qbg:#fffbeb;--c-qink:#92400e;--c-toast:#111111;--c-toastink:#ffffff;--c-pre:#1f2937}
  :root[data-theme="dark"]{color-scheme:dark;--c-bg:#0b0c10;--c-side:#101217;--c-card:#15181e;--c-line:#262a33;--c-line2:#343a46;--c-line3:#3a404c;--c-line4:#4a5160;--c-soft:#20242d;--c-hover:#1d2028;--c-hover2:#1d2028;--c-ink:#f5f6f8;--c-text:#e4e7ec;--c-text2:#ccd1da;--c-text3:#b8bfca;--c-sub:#a0a8b5;--c-mute:#8b94a3;--c-accent:#ff9d5c;--c-abg:#2c1d12;--c-focus:#f5a623;--c-okbg:#10271a;--c-qbg:#251e0f;--c-qink:#f3d08c;--c-toast:#e9ebef;--c-toastink:#111111;--c-pre:#090a0d}
  :root.theming{transition:--c-bg .55s,--c-side .55s,--c-card .55s,--c-line .55s,--c-line2 .55s,--c-line3 .55s,--c-line4 .55s,--c-soft .55s,--c-hover .55s,--c-hover2 .55s,--c-ink .55s,--c-text .55s,--c-text2 .55s,--c-text3 .55s,--c-sub .55s,--c-mute .55s,--c-accent .55s,--c-abg .55s,--c-focus .55s,--c-okbg .55s,--c-qbg .55s,--c-qink .55s,--c-toast .55s,--c-toastink .55s,--c-pre .55s}
  .theming :is(.nav-item,.search input,.chip,.btn,.card){transition:none!important}
  html{background:var(--c-bg)}
  [data-theme="dark"] .search input{color:var(--c-ink)}
  .sky{position:fixed;inset:0;z-index:-1;pointer-events:none;overflow:hidden}
  .sky::before,.sky canvas{position:absolute;inset:0;width:100%;height:100%;transition:opacity .8s}
  .sky::before{content:'';background:radial-gradient(640px 420px at 100% 0,rgba(255,214,130,.30),rgba(255,214,130,0))}
  .sky canvas{opacity:0}
  [data-theme="dark"] .sky::before{opacity:0}
  [data-theme="dark"] .sky canvas{opacity:1}
  .fx{position:fixed;inset:0;width:100%;height:100%;z-index:10001;pointer-events:none}
  [data-theme="dark"] .doc-image,[data-theme="dark"] .card-image{filter:brightness(.88)}

  /* ---------- 日蝕開關 ---------- */
  .daynight{
    position:relative;z-index:10002;flex:none;width:92px;height:48px;padding:4px;border:0;background:none;
    cursor:pointer;-webkit-tap-highlight-color:transparent;border-radius:24px;
  }
  .daynight:focus-visible{outline:3px solid var(--c-accent);outline-offset:1px}
  .dn-track{
    display:block;position:relative;width:84px;height:40px;border-radius:20px;background:#eceae6;
    box-shadow:inset 0 2px 5px rgba(80,60,30,.34),inset 0 -1px 2px #fff,0 1px 0 #fff,0 0 0 1px rgba(80,60,30,.08);
    transition:background .5s,box-shadow .5s;
  }
  .dn-sun{
    position:absolute;right:3px;top:3px;width:34px;height:34px;border-radius:50%;
    background:radial-gradient(circle,#fffef0 0 38%,#fff3a8 66%,#ffd75e 100%);
    box-shadow:0 0 10px 2px rgba(255,214,96,.85),0 0 30px 8px rgba(255,206,110,.42);
    transition:background .5s,box-shadow .5s;
  }
  .dn-moon{
    position:absolute;left:3px;top:3px;width:34px;height:34px;border-radius:50%;
    transition:transform .52s cubic-bezier(.55,0,.25,1),box-shadow .5s;box-shadow:2px 2px 5px rgba(60,50,40,.4);
  }
  .dn-moon canvas{display:block;width:100%;height:100%;border-radius:50%}
  .dn-moon::after{content:'';position:absolute;inset:0;border-radius:50%;opacity:0;transition:opacity .45s;
    background:radial-gradient(circle at 42% 40%,#1b1e26,#07080b 72%)}
  .daynight:hover .dn-moon{transform:translateX(4px)}
  .daynight.night .dn-moon{transform:translateX(44px);box-shadow:0 0 0 1.4px #fff,0 0 7px 2px rgba(255,255,255,.75),0 0 24px 7px rgba(190,205,255,.34)}
  .daynight.night:hover .dn-moon{transform:translateX(40px)}
  .daynight.night .dn-moon::after{opacity:.96}
  .daynight.night .dn-sun{background:#ff9f3e;box-shadow:0 0 8px rgba(255,150,60,.5)}
  .daynight.night .dn-track{background:#08090c;box-shadow:inset 0 2px 5px #000,0 0 0 1px rgba(255,255,255,.17)}
  @media(max-width:768px){.daynight{position:absolute;top:3px;right:8px}}
  @media(prefers-reduced-motion:reduce){.daynight *,.sky::before,.sky canvas,:root.theming{transition:none!important}}

  /* ---------- Mobile ---------- */
  @media(max-width:768px){
    .layout{display:block}
    .sidebar{
      position:fixed;left:0;top:0;width:250px;height:100vh;
      margin-left:-250px;
      z-index:9999;box-shadow:2px 0 14px rgba(0,0,0,.18);
    }
    body.sidebar-toggled .sidebar{margin-left:0 !important}
    body.sidebar-toggled::after{
      content:'';position:fixed;inset:0;background:rgba(0,0,0,.35);z-index:9998;
    }
    .main{padding:60px 14px 40px}
    .top-bar{flex-direction:column;align-items:stretch;gap:10px}
    .search{max-width:none;margin-left:0}
    .gallery{grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:12px}
    .card-body{padding:12px}
    .doc{padding:22px 18px}
    .work-list{grid-template-columns:1fr}
    .work-card-head{flex-wrap:wrap}
    .btn{padding:7px 8px;font-size:12px}
  }
</style>
</head>
<body>

<div class="sky" aria-hidden="true"><canvas id="sky"></canvas></div>
<button class="sidebar-toggle" id="sidebarToggle" aria-label="切換選單" title="切換選單">☰</button>
<div class="layout">
  <aside class="sidebar">
    <div class="brand"><span>🚒</span><span>分隊資訊站</span></div>
    <nav id="nav"></nav>
  </aside>

  <main class="main">
    <div class="top-bar">
      <div class="page-title">
        <span id="pageTitle"></span>
        <span class="count" id="pageCount"></span>
      </div>
      <div class="search">
        <span class="search-icon">🔍</span>
        <input type="text" id="searchInput" placeholder="搜尋全站（店家、業務、表單…）" autocomplete="off">
      </div>
      <button class="daynight" id="themeBtn" type="button" role="switch" aria-checked="false" aria-label="黑底模式"><span class="dn-track"><span class="dn-sun"></span><span class="dn-moon"><canvas></canvas></span></span></button>
    </div>
    <div class="page-desc" id="pageDesc"></div>
    <div id="content"></div>
    <div class="empty" id="empty" style="display:none">找不到符合的項目</div>
  </main>
</div>

<div class="modal" id="modal">
  <button class="modal-close" id="modalClose" aria-label="關閉">×</button>
  <div class="modal-inner">
    <img id="modalImg" src="" alt="">
    <div class="modal-files" id="modalFiles"></div>
  </div>
</div>
<div class="toast" id="toast"></div>

<script>
const DATA = __DATA__;

const $ = id => document.getElementById(id);
const nav = $('nav'), content = $('content'), empty = $('empty');
const pageTitle = $('pageTitle'), pageCount = $('pageCount'), pageDesc = $('pageDesc');
const modal = $('modal'), modalImg = $('modalImg'), modalFiles = $('modalFiles'), toast = $('toast');

// 攤平成 id → category，id 是「區塊/類別」這種語意路徑，跟排序脫鉤。
const CATS = {};
DATA.forEach(sec => sec.categories.forEach(c => { CATS[c.id] = { ...c, section: sec.name }; }));

let currentCat = DATA[0]?.categories[0]?.id || '';
let currentQuery = '';

const esc = s => String(s).replace(/[&<>"']/g, c =>
  ({ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' })[c]);

/* ---------- 日夜主題 ---------- */
// 開關＝月亮滑過去蓋住太陽（日蝕）：變黑時星流從太陽邊緣旋出，變白時往回收。
const Theme = (() => {
  const KEY = 'fendui-theme', root = document.documentElement, btn = $('themeBtn');
  const calm = matchMedia('(prefers-reduced-motion:reduce)');
  let cur = root.dataset.theme === 'dark' ? 'dark' : 'light';
  let raf = 0, swapT = 0, endT = 0, fx = null;
  const rand = (seed => () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; })(20261229);

  // 月面：隨機種子固定，每次長一樣
  (() => {
    const c = btn.querySelector('canvas'), S = c.width = c.height = 136, g = c.getContext('2d');
    g.beginPath(); g.arc(S/2, S/2, S/2, 0, 7); g.clip();
    g.fillStyle = '#c9c9c8'; g.fillRect(0, 0, S, S);
    for (const [x, y, r] of [[.33,.3,.2],[.5,.24,.13],[.27,.53,.17],[.46,.5,.12],[.62,.42,.1],[.4,.72,.09]]) {
      const q = g.createRadialGradient(x*S, y*S, 0, x*S, y*S, r*S);
      q.addColorStop(0, 'rgba(112,114,120,.75)'); q.addColorStop(.6, 'rgba(120,122,128,.5)'); q.addColorStop(1, 'rgba(120,122,128,0)');
      g.fillStyle = q; g.fillRect(0, 0, S, S);
    }
    for (let i = 0; i < 46; i++) {
      const x = rand()*S, y = rand()*S, r = 1 + rand()*rand()*9;
      g.fillStyle = 'rgba(95,97,104,.32)'; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill();
      g.strokeStyle = 'rgba(255,255,255,.6)'; g.lineWidth = Math.max(.7, r*.2); g.beginPath(); g.arc(x, y, r, .3, 2.6); g.stroke();
    }
    const s = g.createLinearGradient(0, 0, S, S*.35);
    s.addColorStop(0, 'rgba(30,32,42,.5)'); s.addColorStop(.6, 'rgba(30,32,42,.08)'); s.addColorStop(1, 'rgba(255,250,235,.4)');
    g.fillStyle = s; g.fillRect(0, 0, S, S);
  })();

  // 黑底的星空：只畫一次，不持續動，不耗電
  const sky = $('sky');
  function stars() {
    const w = innerWidth, h = innerHeight, d = Math.min(devicePixelRatio || 1, 2);
    if (sky.width === Math.round(w*d) && Math.abs(sky.height - h*d) < 160*d) return;   // 手機網址列伸縮不重畫
    sky.width = Math.round(w*d); sky.height = Math.round(h*d);
    const g = sky.getContext('2d'); g.scale(d, d);
    for (let i = 0, n = Math.round(w*h/7500); i < n; i++) {
      const x = rand()*w, y = rand()*h, b = rand();
      g.fillStyle = `rgba(${b > .7 ? '190,205,255' : '255,250,240'},${.14 + b*b*.5})`;
      g.beginPath(); g.arc(x, y, .45 + b*b*.85, 0, 7); g.fill();
    }
  }
  stars(); addEventListener('resize', stars);

  // 內嵌頁跟著換；頁面自己寫的「跟隨系統深色」規則改聽本站開關
  const media = new WeakMap();
  function frameTheme(f) {
    let d; try { d = f.contentDocument; } catch (e) { return; }
    if (!d || !d.documentElement) return;
    d.documentElement.dataset.theme = cur;
    const set = media.get(d) || new Set(); media.set(d, set);
    for (const s of d.styleSheets) {
      try { for (const r of s.cssRules) if (r.media && /prefers-color-scheme:\s*dark/.test(r.media.mediaText)) set.add(r); } catch (e) {}
    }
    set.forEach(r => { r.media.mediaText = cur === 'dark' ? 'all' : 'not all'; });
  }
  const frames = () => document.querySelectorAll('.embed-frame').forEach(frameTheme);
  function watchFrame(f) {
    const t = setInterval(() => { if (f.isConnected) frameTheme(f); else clearInterval(t); }, 60);
    f.addEventListener('load', () => { clearInterval(t); frameTheme(f); });
  }

  function label() {
    const n = cur === 'dark';
    btn.classList.toggle('night', n);
    btn.setAttribute('aria-checked', n);
    btn.title = n ? '切換成白底' : '切換成黑底';
  }
  function paint() {
    root.dataset.theme = cur;
    document.querySelector('meta[name=theme-color]').content = cur === 'dark' ? '#0b0c10' : '#fafafa';
    frames();
  }
  function stop() {
    cancelAnimationFrame(raf); clearTimeout(swapT); clearTimeout(endT);
    if (fx) fx.remove(); fx = null; root.classList.remove('theming');
  }

  const NIGHT = [[255,246,205],[255,205,105],[255,140,72],[240,92,125],[165,125,255],[205,218,255]];
  const DAY   = [[255,240,215],[255,190,120],[245,120,80],[225,75,85],[215,95,110],[235,170,150]];
  const mix = (P, k) => {
    k = Math.max(0, Math.min(.999, k)) * (P.length - 1); const i = k | 0, f = k - i;
    return P[i].map((v, j) => Math.round(v + (P[i+1][j] - v) * f)).join(',');
  };
  function burst(toDark) {
    const W = innerWidth, H = innerHeight, d = Math.min(devicePixelRatio || 1, 1.5);
    const b = btn.querySelector('.dn-sun').getBoundingClientRect(), X = b.left + b.width/2, Y = b.top + b.height/2, R = b.width/2;
    fx = document.createElement('canvas'); fx.className = 'fx'; fx.width = W*d; fx.height = H*d; document.body.appendChild(fx);
    const g = fx.getContext('2d'), far = Math.hypot(Math.max(X, W-X), Math.max(Y, H-Y));
    const N = W < 769 ? 700 : 1700, DUR = toDark ? 2.5 : 1.7, P = [];
    for (let i = 0; i < N; i++) {
      const a = Math.random()*Math.PI*2, z = Math.random();
      P.push({ a, far: R + 20 + Math.pow(z, 1.15)*far*1.05, spin: 2.1 + Math.random()*1.2,
        wait: toDark ? .2 + .16*(1 - Math.cos(a))/2 + Math.random()*.34 : Math.random()*.22,
        life: toDark ? 1.0 + Math.random()*.95 : .75 + Math.random()*.65, w: .6 + Math.random()*1.2, len: 7 + Math.random()*17, hue: Math.random()*.16 });
    }
    const pos = (p, t) => {                       // 由 0→1 的進度直接算位置，不累積誤差
      const e = 1 - Math.pow(1 - t, 2.6);
      const r = toDark ? R + (p.far - R)*e : p.far*(1 - .42*e), th = p.a + p.spin*e*(toDark ? 1 : .8);
      return [X + Math.cos(th)*r, Y + Math.sin(th)*r];
    };
    // 時間照畫面累加、每格最多算 50 毫秒：裝置忙的時候只會變慢，不會跳掉中段
    let t = 0, last = 0, swapped = false;
    const step = now => {
      if (!fx) return;
      if (last) t += Math.min(50, now - last)/1000;
      last = now;
      if (!swapped && t >= .23) { swapped = true; clearTimeout(swapT); paint(); }
      g.setTransform(d, 0, 0, d, 0, 0); g.clearRect(0, 0, W, H);
      // 暮色：左側藍紫、太陽附近橘
      const k = Math.max(0, t < .26 ? t/.26 : 1 - (t - .26)/.62);
      if (k > 0) {
        const q = g.createRadialGradient(X, Y, 0, X, Y, far);
        q.addColorStop(0, `rgba(226,140,84,${.62*k})`); q.addColorStop(.35, `rgba(128,112,150,${.55*k})`); q.addColorStop(1, `rgba(72,84,128,${.6*k})`);
        g.fillStyle = q; g.fillRect(0, 0, W, H);
      }
      g.globalCompositeOperation = toDark && t > .3 ? 'lighter' : 'source-over'; g.lineCap = 'round';
      for (const p of P) {
        const u = (t - p.wait)/p.life; if (u <= 0 || u >= 1) continue;
        const [x1, y1] = pos(p, u); let [x0, y0] = pos(p, Math.max(0, u - .03));
        const L = Math.hypot(x1 - x0, y1 - y0); if (L > p.len) { x0 = x1 + (x0 - x1)*p.len/L; y0 = y1 + (y0 - y1)*p.len/L; }
        const al = Math.min(1, u*9)*Math.pow(1 - u, .8);
        g.strokeStyle = `rgba(${mix(toDark ? NIGHT : DAY, u*.95 + p.hue)},${al})`; g.lineWidth = p.w;
        g.beginPath(); g.moveTo(x0, y0); g.lineTo(x1, y1); g.stroke();
      }
      // 鑽石環：剛好蓋滿那一瞬間的亮點
      const f = toDark ? Math.max(0, 1 - Math.abs(t - .47)/.24) : 0;
      if (f > 0) {
        const fxX = X + R*.94, q = g.createRadialGradient(fxX, Y, 0, fxX, Y, 95);
        q.addColorStop(0, `rgba(255,255,245,${f})`); q.addColorStop(.12, `rgba(255,225,150,${.75*f})`); q.addColorStop(1, 'rgba(255,170,80,0)');
        g.fillStyle = q; g.fillRect(fxX - 95, Y - 95, 190, 190);
      }
      g.globalCompositeOperation = 'source-over';
      if (t < DUR) raf = requestAnimationFrame(step); else stop();
    };
    raf = requestAnimationFrame(step);
    endT = setTimeout(stop, 8000);                // 分頁在背景時畫面不更新，用計時收尾
  }

  function toggle() {
    stop();
    cur = cur === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem(KEY, cur); } catch (e) {}
    label();
    if (calm.matches) { paint(); return; }
    root.classList.add('theming');
    swapT = setTimeout(paint, 1200);              // 保險：畫面沒在更新也一定換得過去
    burst(cur === 'dark');
  }
  btn.addEventListener('click', toggle);
  addEventListener('storage', e => { if (e.key === KEY && e.newValue && e.newValue !== cur) { stop(); cur = e.newValue === 'dark' ? 'dark' : 'light'; label(); paint(); } });
  label(); paint();
  return { watchFrame };
})();

/* ---------- Sidebar ---------- */
nav.innerHTML = DATA.map(sec => `
  ${sec.hideLabel ? '' : `<div class="sec-label">${esc(sec.name)}</div>`}
  ${sec.categories.map(c => `
    <div class="nav-item" data-cat="${esc(c.id)}">
      <span class="nav-icon">${c.icon || '•'}</span>
      <span>${esc(c.name)}</span>
      <span class="nav-count">${(c.type === 'gallery' || c.type === 'work') && c.count ? c.count : ''}</span>
    </div>`).join('')}
`).join('');

function setActiveNav() {
  document.querySelectorAll('.nav-item').forEach(el =>
    el.classList.toggle('active', !currentQuery && el.dataset.cat === currentCat));
}

/* ---------- Renderers ---------- */
function galleryHtml(items) {
  let last = null;
  return items.map((it, i) => {
    const g = it.group || '';
    const head = (g && g !== last) ? `<div class="gallery-group">${esc(g)}</div>` : '';
    last = g;
    return head + cardHtml(it, i);
  }).join('');
}
function cardHtml(item, i) {
  const meta = [];
  if (item.phone) meta.push(`<span>📞 <a href="tel:${esc(item.phone)}">${esc(item.phone)}</a></span>`);
  if (item.address) meta.push(`<span>📍 ${esc(item.address)}</span>`);
  // 首屏的圖一定會被看到，lazy 只會延後它們；第一排之後才交給 lazy。
  const lazy = i >= 6 ? ' loading="lazy"' : '';
  const files = item.files || [];
  return `
    <div class="card" data-id="${esc(item.id)}">
      <div class="card-image-wrap" data-action="zoom">
        <img class="card-image" src="${item.thumb}" alt="${esc(item.title)}"${lazy}>
        ${files.length ? `<span class="dl-badge">📎 ${files.length}</span>` : ''}
      </div>
      <div class="card-body">
        <div class="card-title">${esc(item.title)}</div>
        ${meta.length ? `<div class="card-meta">${meta.join('')}</div>` : ''}
        ${item.tags.length ? `<div class="tags">${item.tags.map(t => `<span class="tag">${esc(t)}</span>`).join('')}</div>` : ''}
        ${item.note ? `<div class="card-note">${item.note}</div>` : ''}
        ${files.length
          ? `<div class="card-files">${files.map(f => fileChip(f)).join('')}</div>`
          : (item.share === false ? '' : `<div class="card-actions">
          <button class="btn btn-line" data-action="line">傳到 LINE</button>
        </div>`)}
      </div>
    </div>`;
}

// 嵌入頁是同網域，直接量內頁高度來撐 iframe；內容變動（新增任務、切時段）時跟著調。
function fitEmbed(frame) {
  let doc;
  try { doc = frame.contentDocument; } catch (e) { return; }
  if (!doc || !doc.body) return;
  // 量 body 而不是 documentElement.scrollHeight：後者至少等於 iframe 自己的高度，只會長不會縮。
  const apply = () => { frame.style.height = Math.ceil(doc.body.getBoundingClientRect().height) + 'px'; };
  apply();
  const RO = frame.contentWindow && frame.contentWindow.ResizeObserver;
  if (RO) new RO(apply).observe(doc.body);
  // 背景分頁 ResizeObserver 可能不會觸發，操作後與定時再補量一次
  ['click', 'input', 'keyup'].forEach(ev => doc.addEventListener(ev, () => setTimeout(apply, 50)));
  setInterval(apply, 1500);
}

function workHtml(w) {
  return `
    <div class="work-card">
      <div class="work-card-head">
        <div class="work-card-title">${esc(w.title)}</div>
        <button class="btn btn-copy" data-action="copytext" data-text="${esc(w.text)}">📋 複製文字</button>
      </div>
      <div class="work-text">${esc(w.text)}</div>
    </div>`;
}

function fileChip(f, dark) {
  return `<button class="chip${dark ? ' chip-dark' : ''}" data-action="fileline" data-url="${esc(f.url)}">
    <span class="chip-ext">${esc(f.ext)}</span>
    <span class="chip-name">${esc(f.stem)}</span>
    <span class="chip-line">傳到 LINE</span></button>`;
}

function filesHtml(files, heading) {
  if (!files.length) return '';
  return `
    <div class="files">
      ${heading ? `<div class="files-head">${esc(heading)}</div>` : ''}
      ${files.map(f => `
        <div class="file-row">
          <div class="file-ext">${esc(f.ext)}</div>
          <div class="file-info">
            <div class="file-name">${esc(f.stem)}</div>
            <div class="file-size">${esc(f.ext)} · ${esc(f.size)}</div>
          </div>
          <button class="btn-fileline" data-action="fileline" data-url="${esc(f.url)}">傳到 LINE</button>
        </div>`).join('')}
    </div>`;
}

function renderCategory(cat) {
  pageTitle.textContent = cat.name;
  pageCount.textContent = cat.type === 'gallery' ? `共 ${cat.count} 家` :
    cat.type === 'work' ? (cat.count ? `${cat.count} 項` : '') :
    cat.count ? `${cat.count} 份文件` : '';
  pageDesc.textContent = cat.desc || '';

  if (cat.type === 'gallery') {
    content.innerHTML = `<div class="gallery">${galleryHtml(cat.items)}</div>`;
  } else if (cat.type === 'work') {
    content.innerHTML = `<div class="work-list">${(cat.works || []).map(workHtml).join('')}</div>`;
  } else if (cat.type === 'embed') {
    content.innerHTML = `<iframe class="embed-frame${cat.embedFull ? ' full' : ''}" src="${cat.embed}" title="${esc(cat.name)}" allowfullscreen></iframe>`;
    const frame = content.querySelector('.embed-frame');
    Theme.watchFrame(frame);
    if (!cat.embedFull) frame.addEventListener('load', () => fitEmbed(frame));
    // 內嵌頁裡的操作外層收不到，載入後把同一組監聽也掛進去，免得操作到一半被當成閒置
    frame.addEventListener('load', () => { try { watchActivity(frame.contentWindow); } catch (e) {} });
  } else {
    const imgs = (cat.images || []).map(im =>
      `<img class="doc-image" data-action="docimg" data-full="${im.full}" src="${im.full}" alt="${esc(im.alt)}" loading="lazy">`
    ).join('');
    const works = (cat.works || []).length ? `<div class="work-list">${cat.works.map(workHtml).join('')}</div>` : '';
    content.innerHTML =
      works +
      (cat.body ? `<div class="doc">${cat.body}</div>` : '') +
      (imgs ? `<div class="doc-images">${imgs}</div>` : '') +
      filesHtml(cat.files, '傳到 LINE');
  }
  empty.style.display = (cat.count || cat.body || cat.embed || (cat.images && cat.images.length) || (cat.works && cat.works.length)) ? 'none' : 'block';
}

function renderSearch(q) {
  pageTitle.textContent = '搜尋結果';
  pageDesc.textContent = `關鍵字：${q}`;
  let total = 0;
  const groups = Object.values(CATS).map(cat => {
    const items = (cat.items || []).filter(x => x.search.includes(q));
    const files = (cat.files || []).filter(f => f.name.toLowerCase().includes(q));
    const catHit = cat.search.includes(q);
    if (!items.length && !files.length && !catHit) return '';
    total += items.length + files.length + (catHit && !items.length && !files.length ? 1 : 0);
    const label = `${cat.section} / ${cat.name}`;
    let body = '';
    if (items.length) body += `<div class="gallery">${galleryHtml(items)}</div>`;
    if (files.length) body += filesHtml(files, '');
    if (!body && catHit) {
      body = `<div class="file-row" data-action="goto" data-goto="${esc(cat.id)}" style="cursor:pointer">
        <div class="file-ext">${cat.icon || '📄'}</div>
        <div><div class="file-name">${esc(cat.name)}</div>
        <div class="file-size">${esc(cat.desc || '符合此業務說明')}</div></div>
        <div class="file-dl">前往 →</div></div>`;
    }
    return `<div class="result-group"><div class="result-label">${esc(label)}</div>${body}</div>`;
  }).filter(Boolean);

  pageCount.textContent = `${total} 筆`;
  content.innerHTML = groups.join('');
  empty.style.display = total ? 'none' : 'block';
}

function render() {
  if (currentQuery) renderSearch(currentQuery);
  else if (CATS[currentCat]) renderCategory(CATS[currentCat]);
  setActiveNav();
}

/* ---------- Share ---------- */
function findItem(id) {
  for (const c of Object.values(CATS)) {
    const hit = (c.items || []).find(x => x.id === id);
    if (hit) return hit;
  }
  return null;
}

// 語意路徑當 hash：新增資料不會讓舊連結指到別家店。
const shareUrl = id =>
  location.origin + location.pathname + '#' + encodeURIComponent(id);

// 傳到 LINE 要傳「這張圖」本身，不是網頁連結：
// 優先用 Web Share API 把圖片檔案直接叫出分享面板（LINE 收到的就是照片）；
// 裝置不支援檔案分享時，退回傳圖片的直接網址（至少不是整個網站首頁）。
async function shareLine(id) {
  const item = findItem(id);
  const imgUrl = item ? item.img : null;
  if (imgUrl) {
    try {
      const resp = await fetch(imgUrl);
      const blob = await resp.blob();
      const ext = blob.type.includes('png') ? 'png' : 'jpg';
      const file = new File([blob], `${item.title}.${ext}`, { type: blob.type });
      if (navigator.canShare && navigator.canShare({ files: [file] })) {
        await navigator.share({ files: [file] });
        return;
      }
    } catch (err) {
      if (err && err.name === 'AbortError') return;
    }
  }
  const abs = new URL(imgUrl || shareUrl(id), location.href).href;
  window.open(
    'https://social-plugins.line.me/lineit/share?url=' + encodeURIComponent(abs),
    '_blank', 'noopener');
}

// 把某個檔案的公開網址傳到 LINE（相對路徑要先解析成絕對網址）
function shareFileLine(relUrl) {
  const abs = new URL(relUrl, location.href).href;
  window.open(
    'https://social-plugins.line.me/lineit/share?url=' + encodeURIComponent(abs),
    '_blank', 'noopener');
}

async function copyText(btn) {
  const text = btn.dataset.text;
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement('textarea');
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    ta.remove();
  }
  const original = btn.textContent;
  btn.classList.add('copied');
  btn.textContent = '✓ 已複製';
  setTimeout(() => { btn.classList.remove('copied'); btn.textContent = original; }, 1500);
}

function showToast(msg) {
  toast.textContent = msg;
  toast.classList.add('show');
  setTimeout(() => toast.classList.remove('show'), 1800);
}

/* ---------- Modal ---------- */
function openModal(id) {
  const item = findItem(id);
  if (!item) return;
  // 點開才載原圖；原圖到之前先放縮圖，不會空白等待
  modalImg.src = item.thumb;
  const big = new Image();
  big.onload = () => { if (modal.classList.contains('open') && modalImg.dataset.want === item.img) modalImg.src = item.img; };
  modalImg.dataset.want = item.img;
  big.src = item.img;
  modalImg.alt = item.title;
  const files = item.files || [];
  modalFiles.innerHTML = files.map(f => fileChip(f, true)).join('');
  modalFiles.style.display = files.length ? 'flex' : 'none';
  modal.classList.add('open');
  document.body.style.overflow = 'hidden';
}
// 內嵌圖片放大（doc 頁的公文/速查表），純看圖、無附件列
function openImage(full, alt) {
  modalImg.dataset.want = full;
  modalImg.src = full;
  modalImg.alt = alt || '';
  modalFiles.innerHTML = '';
  modalFiles.style.display = 'none';
  modal.classList.add('open');
  document.body.style.overflow = 'hidden';
}

function closeModal() {
  modal.classList.remove('open');
  document.body.style.overflow = '';
}

/* ---------- Events ---------- */
// class 意思隨螢幕寬度反過來：手機預設收起、桌機預設展開，
// 所以「離開/關閉」用的收合動作一律只在手機寬度生效，避免桌機被意外收合又跳開。
const isMobileWidth = () => window.matchMedia('(max-width:768px)').matches;

$('sidebarToggle').addEventListener('click', () => {
  document.body.classList.toggle('sidebar-toggled');
});
document.addEventListener('click', e => {
  if (!isMobileWidth() || !document.body.classList.contains('sidebar-toggled')) return;
  if (e.target.closest('.sidebar') || e.target.closest('#sidebarToggle')) return;
  document.body.classList.remove('sidebar-toggled');
});

nav.addEventListener('click', e => {
  const el = e.target.closest('.nav-item');
  if (!el) return;
  currentQuery = '';
  $('searchInput').value = '';
  currentCat = el.dataset.cat;
  location.hash = encodeURIComponent(currentCat);
  render();
  if (isMobileWidth()) document.body.classList.remove('sidebar-toggled');
  window.scrollTo({ top: 0, behavior: 'smooth' });
});

let searchTimer;
$('searchInput').addEventListener('input', e => {
  clearTimeout(searchTimer);
  const v = e.target.value.trim().toLowerCase();
  searchTimer = setTimeout(() => { currentQuery = v; render(); }, 120);
});

content.addEventListener('click', e => {
  const trigger = e.target.closest('[data-action]');
  if (!trigger) return;
  const action = trigger.dataset.action;

  if (action === 'goto') {
    currentQuery = '';
    $('searchInput').value = '';
    currentCat = trigger.dataset.goto;
    location.hash = encodeURIComponent(currentCat);
    render();
    return;
  }
  // doc 頁的檔案/圖片不在 .card 內，要在 card 判斷前處理
  if (action === 'fileline') { shareFileLine(trigger.dataset.url); return; }
  if (action === 'docimg') { openImage(trigger.dataset.full, trigger.getAttribute('alt')); return; }
  if (action === 'copytext') { copyText(trigger); return; }

  const card = e.target.closest('.card');
  if (!card) return;
  const id = card.dataset.id;
  if (action === 'zoom') openModal(id);
  else if (action === 'line') shareLine(id);
});

$('modalClose').addEventListener('click', closeModal);
modal.addEventListener('click', e => {
  const fl = e.target.closest('[data-action="fileline"]');
  if (fl) { shareFileLine(fl.dataset.url); return; }
  if (e.target === modal) closeModal();
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') { closeModal(); if (isMobileWidth()) document.body.classList.remove('sidebar-toggled'); }
  if (e.key === '/' && document.activeElement !== $('searchInput')) {
    e.preventDefault();
    $('searchInput').focus();
  }
});

/* ---------- Deep link ---------- */
function applyHash() {
  const raw = decodeURIComponent(location.hash.slice(1));
  if (!raw) { render(); return; }

  if (CATS[raw]) { currentCat = raw; render(); return; }

  // 「區塊/類別/項目」→ 切到該類別並高亮該項目
  const catId = raw.split('/').slice(0, 2).join('/');
  if (CATS[catId]) {
    currentCat = catId;
    currentQuery = '';
    render();
    const card = content.querySelector(`.card[data-id="${CSS.escape(raw)}"]`);
    if (card) {
      card.scrollIntoView({ behavior: 'smooth', block: 'center' });
      card.style.transition = 'box-shadow .3s';
      card.style.boxShadow = '0 0 0 3px var(--c-focus)';
      setTimeout(() => { card.style.boxShadow = ''; }, 1600);
    }
    return;
  }
  render();
}

applyHash();
window.addEventListener('hashchange', applyHash);

/* ---------- 閒置自動回首頁 ---------- */
// 5 分鐘沒碰網站就回到側欄第一頁（懶到底），共用的平板/螢幕放著不管也會停在值班頁。
// 用時間戳而不是單一 setTimeout：背景分頁的計時器會被瀏覽器拖慢，切回來時立刻補判斷。
const HOME_CAT = DATA[0]?.categories[0]?.id || '';
const IDLE_MS  = 5 * 60 * 1000;
let lastActivity = Date.now();

function goHome() {
  closeModal();
  document.body.classList.remove('sidebar-toggled');
  currentQuery = '';
  $('searchInput').value = '';
  currentCat = HOME_CAT;
  if (decodeURIComponent(location.hash.slice(1)) !== HOME_CAT) {
    history.replaceState(null, '', '#' + encodeURIComponent(HOME_CAT));
  }
  render();
  window.scrollTo({ top: 0 });
}

function checkIdle() {
  if (Date.now() - lastActivity < IDLE_MS) return;
  lastActivity = Date.now();
  if (currentQuery || currentCat !== HOME_CAT || modal.classList.contains('open')) goHome();
}

function watchActivity(target) {
  ['pointerdown', 'keydown', 'touchstart', 'scroll', 'wheel', 'input', 'mousemove'].forEach(ev =>
    target.addEventListener(ev, () => { lastActivity = Date.now(); }, { passive: true, capture: true }));
}
watchActivity(document);
setInterval(checkIdle, 15000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) checkIdle(); });

// 首頁顯示完，趁空檔先把「生活」各頁的小圖抓好，點進去就看得到；省流量模式或 2G 不做
(function () {
  const c = navigator.connection;
  if (c && (c.saveData || /2g/.test(c.effectiveType || ''))) return;
  const start = () => {
    const cats = (DATA.find(s => s.name === '生活') || { categories: [] }).categories.filter(x => x.type === 'gallery');
    // 每頁的前 6 張先抓，其餘排後面
    const list = [...cats.flatMap(x => x.items.slice(0, 6)), ...cats.flatMap(x => x.items.slice(6))].map(i => i.thumb);
    const keep = window.__thumbs = [];
    const next = () => {
      const u = list.shift();
      if (!u) return;
      const im = new Image();
      im.fetchPriority = 'low';
      im.onload = im.onerror = next;
      im.src = u;
      keep.push(im);
    };
    for (let i = 0; i < 4; i++) next();
  };
  const later = () => setTimeout(start, 300);
  if (document.readyState === 'complete') later(); else addEventListener('load', later);
})();
</script>
</body>
</html>
'''


def prune_orphans() -> int:
    """刪掉 docs/assets 內這次沒產出的檔案（來源被刪除/改名留下的孤兒），再清空資料夾。"""
    if not ASSETS.exists():
        return 0
    removed = 0
    for f in ASSETS.rglob('*'):
        if f.is_file() and f.resolve() not in _written:
            f.unlink()
            removed += 1
    for d in sorted((p for p in ASSETS.rglob('*') if p.is_dir()), reverse=True):
        if not any(d.iterdir()):
            d.rmdir()
    return removed


def main():
    sections = scan()
    DOCS.mkdir(exist_ok=True)
    orphans = prune_orphans()
    # GitHub Pages 預設跑 Jekyll，會吃掉 _ / . 開頭的路徑；關掉它。
    (DOCS / '.nojekyll').write_text('', encoding='utf-8')

    out_html = TEMPLATE.replace(
        '__DATA__', json.dumps(sections, ensure_ascii=False, separators=(',', ':'))
    )
    (DOCS / 'index.html').write_text(out_html, encoding='utf-8')

    size_kb = (DOCS / 'index.html').stat().st_size / 1024
    total = sum(f.stat().st_size for f in ASSETS.rglob('*') if f.is_file()) / (1024 * 1024)

    print(f'OK  → {DOCS / "index.html"}  ({size_kb:.1f} KB)')
    print(f'資產 → {ASSETS}  ({total:.1f} MB)')
    print(f'     複製 {_stats["copied"]} 個、縮圖 {_stats["thumbed"]} 張、'
          f'略過 {_stats["skipped"]} 個未變更、清除孤兒 {orphans} 個')
    if not HAS_PIL:
        print('警告：未安裝 Pillow，跳過縮圖（卡片會直接載原圖，較吃流量）')
    for sec in sections:
        print(f'\n[{sec["name"]}]')
        for c in sec['categories']:
            print(f'  {c["name"]:<12} {c["type"]:<8} {c["count"]} 筆')


if __name__ == '__main__':
    main()
