import zipfile
from html import escape

from .regions import REGIONS

TITLE = "CJK reading proof"
IDENTIFIER = "urn:uuid:5f0c1c0e-6f0b-4f7e-9d53-2a7c1f2b6c11"
MODIFIED = "2026-01-01T00:00:00Z"
STAMP = (2026, 1, 1, 0, 0, 0)
PROBES = "骨直角海令花述返扇割雕鼻"
MARKS = "，。、；：？！「」“”"

STYLE = """table { width: 100%; border-collapse: collapse; }
th, td { text-align: center; padding: 0.1em; border-bottom: thin solid; }
td { font-size: 150%; }
"""

LIMITS_STYLE = """.vertical { -epub-writing-mode: vertical-rl; writing-mode: vertical-rl; }
.upright { -epub-text-combine: horizontal; text-combine-upright: all; }
.dots { -epub-text-emphasis-style: filled dot; text-emphasis: filled dot; }
"""

SIMPLIFIED = """
<p>清晨，雾从海面升起，守灯人沿着石阶走上灯塔。他数了数：“一共三百二十一级。”风很大，帽子差点儿被吹走……可他只是笑了笑，继续往上走。</p>
<p>“今天会下雨吗？”孩子问。“也许会，也许不会。”老人答道，“先把《潮汐手册》合上，再把窗户关好！”</p>
<p>他在本子里写道：气温12℃，风速8.5 m/s，能见度约3 km；备用电池（型号LR44）还剩两节——够用到星期五。</p>
<p>封面上印着<span lang="en">The Keeper’s <em>Tide Book</em></span>，共208页。</p>
<p>请<em>务必</em>在天黑之前点灯。</p>
<p>　　这一段以两个全角空格开头，缩进应当与上文一致。</p>
"""

TRADITIONAL = """
<p>清晨，霧從海面升起，守燈人沿著石階走上燈塔。他數了數：「一共三百二十一級。」風很大，帽子差點被吹走……可是他只笑了笑，繼續往上走。</p>
<p>「今天會下雨嗎？」孩子問。「也許會，也許不會。」老人答道：「先把《潮汐手冊》闔上，再把『東邊的窗戶』關好！」</p>
<p>他在筆記裡寫道：氣溫12℃，風速8.5 m/s，能見度約3 km；備用電池（型號LR44）還剩兩顆——夠用到星期五。</p>
<p>封面上印著<span lang="en">The Keeper’s <em>Tide Book</em></span>，共208頁。</p>
<p>請<em>務必</em>在天黑之前點燈。</p>
"""

HONG_KONG = """
<p>清晨，霧從海面升起，守燈人沿着石階走上燈塔。他說：「今朝啲霧好大，唔好行咁快。」</p>
<p>「部𨋢壞咗，」細路問：「我哋點樣上去呀？」「行樓梯囉，」佢笑住答，「三百二十一級啫！」</p>
<p>氣溫12℃，風速8.5 m/s；後備電池（型號LR44）仲有兩粒——夠用到星期五。</p>
<p>封面印住<span lang="en">The Keeper’s <em>Tide Book</em></span>，共208頁。</p>
"""

JAPANESE = """
<p>朝の霧が海から立ちのぼるころ、灯台守は石段をゆっくりと登っていった。「全部で三百二十一段ですよ」と彼は言った。風が強く、帽子が飛ばされそうになったが……彼はただ笑って、また一歩ずつ登りつづけた。</p>
<p>「きょうは雨が降るかな？」と子どもが聞いた。「降るかもしれないし、降らないかもしれない。『潮汐ハンドブック』を閉じて、窓をしっかり閉めておこう！」</p>
<p>ジャケットのポケットには、チョコレートとコーヒーの缶、それにバッテリーチェッカーが入っていた。キャップをきゅっとひねると、シューッという音がした。</p>
<p>気温は12℃、風速は8.5 m/s、視程は約3 km。予備の電池（LR44）はあと二つ――金曜日までは十分だ。</p>
<p>表紙には<span lang="en">The Keeper’s <em>Tide Book</em></span>と刷られていて、全208ページだった。</p>
<p>日が暮れる前に<em>かならず</em>灯をともすこと。</p>
"""

KOREAN = """
<p>이른 아침, 안개가 바다 위로 피어오르자 등대지기는 돌계단을 천천히 올라갔다. “모두 삼백스물한 계단이란다.” 바람이 세게 불어 모자가 날아갈 뻔했지만…… 그는 그저 웃으며 다시 걸음을 옮겼다.</p>
<p>“오늘 비가 올까요?” 아이가 물었다. “올 수도 있고, 안 올 수도 있지. 《조석 안내서》를 덮고 창문을 꼭 닫아 두렴!”</p>
<p>기온은 12℃, 풍속은 8.5 m/s, 시정은 약 3 km였다. 예비 건전지(LR44)는 두 개가 남았으니 금요일까지는 충분하다.</p>
<p>표지에는 <span lang="en">The Keeper’s <em>Tide Book</em></span>이라고 적혀 있었고, 모두 208쪽이었다.</p>
<p>해가 지기 전에 <em>반드시</em> 불을 켤 것. 燈臺(등대), 潮汐(조석), 案內書(안내서).</p>
"""

ENGLISH = """
<p>The keeper wrote <span lang="ja">灯台</span> in the margin, then <span lang="zh-Hans">灯塔</span>, <span lang="zh-Hant">燈塔</span> and <span lang="ko">등대</span>, and asked whether the four words meant the same light.</p>
<p>“The <em>same</em> light,” said the child, “but not the same stairs: <span lang="ja">「三百二十一段ですよ」</span>, <span lang="zh-Hans">“一共三百二十一级。”</span>, <span lang="ko">“모두 삼백스물한 계단이란다.”</span>”</p>
"""

RUBY = """
<p lang="ja"><ruby>灯台守<rt>とうだいもり</rt></ruby>は<ruby>霧<rt>きり</rt></ruby>の<ruby>朝<rt>あさ</rt></ruby>に石段を登った。数えると<ruby>三<rt>さん</rt>百<rt>びゃく</rt>二<rt>に</rt>十<rt>じゅう</rt>一<rt>いち</rt>段<rt>だん</rt></ruby>あった。<ruby>志<rt>こころざし</rt></ruby>のようにルビが長いと、字の間が開く。ここから先の文にはルビがない。ルビのある行とない行で、行の間隔が同じであることを確かめるための文である。</p>
<p lang="zh-Hans"><ruby>灯<rt>dēng</rt>塔<rt>tǎ</rt></ruby>上的灯亮了。</p>
<p lang="zh-Hant"><ruby>燈<rt>ㄉㄥ</rt>塔<rt>ㄊㄚˇ</rt></ruby>上的燈亮了。</p>
<p lang="ja"><ruby><rb>灯台</rb><rt>とうだい</rt><rtc style="ruby-position: under"><rt>lighthouse</rt></rtc></ruby></p>
"""

LIMITS = """
<p class="vertical">縦書きを指定した段落。文字が左から右へ並んでいれば、縦組みは使われていない。</p>
<p>平成<span class="upright">12</span>年の「12」は、縦中横を指定した数字。</p>
<p><span class="dots">圏点</span>を指定した文字。点が付かなければ、圏点は使われていない。</p>
<p>葛󠄀と葛は、異体字セレクタの有無だけが違う。</p>
"""


def regions():
    head = "".join(f"<th>{region.family[-2:]}</th>" for region in REGIONS)
    rows = []
    for text in (*PROBES, *(MARKS[start:start + 3] for start in range(0, len(MARKS), 3))):
        cells = "".join(f'<td lang="{region.tag}">{text}</td>' for region in REGIONS)
        rows.append(f"<tr>{cells}</tr>")
    return f"<table><tr>{head}</tr>{''.join(rows)}</table>"


PAGES = (
    ("regions", "en", "Regional forms", regions(), STYLE),
    ("simplified", "zh-Hans", "雾中的灯塔", SIMPLIFIED, ""),
    ("traditional", "zh-Hant", "霧中的燈塔", TRADITIONAL, ""),
    ("hong-kong", "zh-HK", "霧中的燈塔", HONG_KONG, ""),
    ("japanese", "ja", "霧のなかの灯台", JAPANESE, ""),
    ("korean", "ko", "안개 속의 등대", KOREAN, ""),
    ("mixed", "en", "One light, four names", ENGLISH, ""),
    ("ruby", "ja", "ルビ", RUBY, ""),
    ("limits", "ja", "縦組みと圏点", LIMITS, LIMITS_STYLE),
    ("untagged", None, PROBES, JAPANESE.replace(' lang="en"', ""), ""),
)


def page(language, title, body, style):
    tag = f' lang="{language}" xml:lang="{language}"' if language else ""
    css = f"<style>{escape(style, quote=False)}</style>" if style else ""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
        f'<html xmlns="http://www.w3.org/1999/xhtml"{tag}><head><title>{title}</title>{css}</head>'
        f"<body><h1>{title}</h1>{body}</body></html>\n"
    )


def documents():
    manifest = "".join(f'<item id="{name}" href="{name}.xhtml" media-type="application/xhtml+xml"/>' for name, *_ in PAGES)
    spine = "".join(f'<itemref idref="{name}"/>' for name, *_ in PAGES)
    links = "".join(f'<li><a href="{name}.xhtml">{title}</a></li>' for name, _, title, *_ in PAGES)
    files = {
        "META-INF/container.xml": (
            '<?xml version="1.0" encoding="utf-8"?>\n<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>\n'
        ),
        "content.opf": (
            '<?xml version="1.0" encoding="utf-8"?>\n<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
            f'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">{IDENTIFIER}</dc:identifier>'
            f'<dc:title>{TITLE}</dc:title><dc:language>en</dc:language><meta property="dcterms:modified">{MODIFIED}</meta></metadata>'
            f'<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>{manifest}</manifest>'
            f"<spine>{spine}</spine></package>\n"
        ),
        "nav.xhtml": (
            '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="en" xml:lang="en">'
            f'<head><title>{TITLE}</title></head><body><nav epub:type="toc"><ol>{links}</ol></nav></body></html>\n'
        ),
    }
    for name, language, title, body, style in PAGES:
        files[f"{name}.xhtml"] = page(language, title, body, style)
    return files


def build(path):
    with zipfile.ZipFile(path, "w") as book:
        book.writestr(zipfile.ZipInfo("mimetype", STAMP), "application/epub+zip")
        for name, text in documents().items():
            entry = zipfile.ZipInfo(name, STAMP)
            entry.compress_type = zipfile.ZIP_DEFLATED
            book.writestr(entry, text)
