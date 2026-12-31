"""Native, themeable widgets. No browser runtime or continuously rendered effects."""
from __future__ import annotations
from PySide6.QtCore import Qt,QSize,QRectF
from PySide6.QtGui import QColor,QPainter,QPen,QIcon,QPixmap,QPainterPath,QLinearGradient,QRadialGradient,QFont
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget,QAbstractButton
from .i18n import tr

THEMES={
 'studio':dict(name='Студия',dark=True,bg='#0f1115',panel='#151920',card='#1c212a',input='#222833',line='#303846',text='#f3efe7',muted='#9aa5b1',accent='#e6a45c',ink='#22150a'),
 'canvas':dict(name='Холст',dark=False,bg='#f3f0e9',panel='#fffdf8',card='#ffffff',input='#eae5da',line='#d8d1c4',text='#22211d',muted='#7a756a',accent='#2f7d72',ink='#ffffff'),
 'midnight':dict(name='Полночь',dark=True,bg='#0d0f17',panel='#141722',card='#191d2a',input='#1e2232',line='#2b3145',text='#eef0fc',muted='#939bb4',accent='#a997ff',ink='#17112c'),
 'mocha':dict(name='Мокко',dark=True,bg='#17120f',panel='#211b17',card='#2a231e',input='#332921',line='#44372e',text='#f5eade',muted='#baa591',accent='#dcad80',ink='#25170c'),
 'lagoon':dict(name='Лагуна',dark=True,bg='#0a191d',panel='#102429',card='#173038',input='#1b3941',line='#2c4c54',text='#e7f7f6',muted='#90b4b9',accent='#79d9cc',ink='#062420'),
 'abyss':dict(name='Глубина',dark=True,bg='#0a1220',panel='#101e32',card='#172841',input='#1e3350',line='#2b4261',text='#ebf2ff',muted='#92a9c7',accent='#86b8ff',ink='#0c1f3a'),
 'graphite':dict(name='Графит',dark=True,bg='#090909',panel='#121212',card='#1b1b1b',input='#252525',line='#383838',text='#f5f5f5',muted='#a0a0a0',accent='#eeeeee',ink='#131313'),
 'rose':dict(name='Сакура',dark=True,bg='#191019',panel='#241724',card='#302132',input='#3a293b',line='#503650',text='#faeef7',muted='#b89bad',accent='#f0a3ce',ink='#361029'),
 'forest':dict(name='Мох',dark=True,bg='#101713',panel='#19231c',card='#223028',input='#2c3a2f',line='#3d5040',text='#edf5e9',muted='#a0b09a',accent='#b0ce8b',ink='#1b2c0e'),
 'porcelain':dict(name='Фарфор',dark=False,bg='#f0f2f8',panel='#ffffff',card='#ffffff',input='#e9ecf4',line='#d8ddeb',text='#20273b',muted='#75809a',accent='#7562ca',ink='#ffffff'),
 'sand':dict(name='Песок',dark=False,bg='#f7f2e9',panel='#fffdf8',card='#fffdf8',input='#eee6d9',line='#ded2c0',text='#322a22',muted='#8d7b68',accent='#986d48',ink='#ffffff'),
}
ALIASES={'dark':'midnight','light':'porcelain'}
PATHS={
 'grid':'<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
 'camera':'<path d="M8 5l2-2h4l2 2h3a2 2 0 012 2v12a2 2 0 01-2 2H5a2 2 0 01-2-2V7a2 2 0 012-2z"/><circle cx="12" cy="13" r="4"/>',
 'region':'<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/><path d="M8 8h8v8H8z" stroke-dasharray="2 3"/>',
 'headset':'<path d="M4 14V11a8 8 0 0116 0v3"/><rect x="3" y="12" width="4" height="9" rx="2"/><rect x="17" y="12" width="4" height="9" rx="2"/>',
 'palette':'<path d="M21 12a9 9 0 10-9 9h2a2 2 0 001.5-3.3 2 2 0 011.5-3.3h1a3 3 0 003-2.4z"/><circle cx="7" cy="10" r=".8"/><circle cx="11" cy="6.5" r=".8"/><circle cx="16" cy="8" r=".8"/>',
 'settings':'<circle cx="12" cy="12" r="3.2"/><path d="M19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 11-2.83 2.83l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 11-4 0v-.09A1.65 1.65 0 008.6 19.4a1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 11-2.83-2.83l.06-.06a1.65 1.65 0 00.33-1.82 1.65 1.65 0 00-1.51-1H3a2 2 0 110-4h.09A1.65 1.65 0 004.6 8.6a1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 112.83-2.83l.06.06a1.65 1.65 0 001.82.33H9a1.65 1.65 0 001-1.51V3a2 2 0 114 0v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 112.83 2.83l-.06.06a1.65 1.65 0 00-.33 1.82V9a1.65 1.65 0 001.51 1H21a2 2 0 110 4h-.09a1.65 1.65 0 00-1.51 1z"/>',
 'refresh':'<path d="M20 8a8 8 0 00-14-2L3 9m0-6v6h6m-5 7a8 8 0 0014 2l3-3m0 6v-6h-6"/>',
 'folder':'<path d="M3 7a2 2 0 012-2h5l2 3h7a2 2 0 012 2v9a2 2 0 01-2 2H5a2 2 0 01-2-2z"/>',
 'search':'<circle cx="10.5" cy="10.5" r="6.5"/><path d="M16 16l5 5"/>',
 'crop':'<path d="M7 3v14h14M3 7h14v14"/>',
 'copy':'<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 8V5a2 2 0 00-2-2H5a2 2 0 00-2 2v9a2 2 0 002 2h3"/>',
 'tag':'<path d="M3 12V5a2 2 0 012-2h7l9 9-9 9z"/><circle cx="8.5" cy="7.5" r="1.2"/>',
 'storage':'<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5m-16 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>',
 'trash':'<path d="M3 6h18m-14 0V3h10v3M5 6l1 15h12l1-15M10 10v7m4-7v7"/>',
 'close':'<path d="M6 6l12 12M18 6L6 18"/>',
 'more':'<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
 'check':'<path d="M5 12l4 4L19 6"/>',
 'arrow':'<path d="M5 12h14m-6-6l6 6-6 6"/>',
 'restart':'<path d="M4 9a8 8 0 111 10M4 3v6h6"/>',
 'back':'<path d="M18 12H6m6-6l-6 6 6 6"/>',
 'sun':'<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5M17.5 17.5L19 19M5 19l1.5-1.5M17.5 6.5L19 5"/>',
 'plus':'<path d="M12 5v14M5 12h14"/>',
 'edit':'<path d="M4 20h4L18 10l-4-4L4 16z"/><path d="M13 7l4 4"/>',
 'undo':'<path d="M9 7H4v5"/><path d="M4 12a8 8 0 101-5"/>',
 'save':'<path d="M5 3h11l3 3v15H5z"/><path d="M8 3v6h8V3M8 21v-7h8v7"/>',
 'rect':'<rect x="4" y="6" width="16" height="12" rx="2"/>',
 'blur':'<circle cx="12" cy="12" r="8" stroke-dasharray="2 3"/><path d="M9 12h6M12 9v6"/>',
 'pixelate':'<path d="M5 5h5v5H5zM14 5h5v5h-5zM5 14h5v5H5zM14 14h5v5h-5z"/>',
 'text':'<path d="M5 6h14M12 6v13M8 19h8"/>',
 'star':'<path d="M12 3l2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.9 6.4 20.2l1.1-6.2L3 9.6l6.2-.9z"/>',
 'note':'<path d="M6 3h9l3 3v15H6z"/><path d="M15 3v4h4M9 11h6M9 15h6M9 19h4"/>',
 'lock':'<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 018 0v3"/>',
 'unlock':'<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 017-2"/>',
 'pin':'<path d="M9 3h6l-1 7 4 3v2H6v-2l4-3zM12 15v6"/>',
 'pen':'<path d="M4 20l4-1 11-11-3-3L5 16z"/><path d="M14 5l3 3"/>',
 'eraser':'<path d="M4 16l8-8 5 5-5 5H7z"/><path d="M9 21h11"/>',
 'hand':'<path d="M8 12V6a2 2 0 014 0v5-7a2 2 0 014 0v7-5a2 2 0 014 0v9a6 6 0 01-6 6h-2a6 6 0 01-6-6v-4a2 2 0 014 0z"/>',
 'bold':'<path d="M7 4h6a4 4 0 010 8H7zM7 12h7a4 4 0 010 8H7z"/>',
 'italic':'<path d="M10 4h8M6 20h8M14 4L10 20"/>',
 'underline':'<path d="M7 4v7a5 5 0 0010 0V4M5 20h14"/>',
 'strike':'<path d="M5 12h14M8 7a4 4 0 018 0M8 17a4 4 0 008 0"/>',
 'list':'<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1"/><circle cx="4.5" cy="12" r="1"/><circle cx="4.5" cy="18" r="1"/>',
 'checklist':'<path d="M4 6l2 2 3-3M4 13l2 2 3-3M4 20l2 2 3-3M12 7h8M12 14h8M12 21h8"/>',
 'code':'<path d="M8 8l-4 4 4 4M16 8l4 4-4 4M13 5l-2 14"/>',
 'table':'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 10h18M9 10v9M15 10v9"/>',
 'heading':'<path d="M6 4v16M18 4v16M6 12h12"/>',
 'numbered':'<path d="M10 6h10M10 12h10M10 18h10M4 4h1v4M3 8h3M3 16h2l-2 2h2"/>',
 'clipboard':'<rect x="6" y="5" width="12" height="16" rx="2"/><path d="M9 5V3h6v2M9 10h6M9 14h6"/>',
 'clock':'<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>',
 'video':'<rect x="3" y="6" width="13" height="12" rx="2"/><path d="M16 10l5-3v10l-5-3z"/>',
 'inbox':'<path d="M4 5h16v14H4zM4 12h4l2 2h4l2-2h4"/>',
 'sort':'<path d="M7 4v16M3 16l4 4 4-4M17 20V4M13 8l4-4 4 4"/>',
 'calendar':'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
 'external':'<path d="M14 4h6v6M20 4l-9 9"/><path d="M18 14v4a2 2 0 01-2 2H6a2 2 0 01-2-2V8a2 2 0 012-2h4"/>',
}

def dot_icon(color,size=10):
    pix=QPixmap(size*2,size*2);pix.fill(Qt.transparent)
    p=QPainter(pix);p.setRenderHint(QPainter.Antialiasing);p.setPen(Qt.NoPen);p.setBrush(QColor(color));p.drawEllipse(2,2,size*2-4,size*2-4);p.end();pix.setDevicePixelRatio(2)
    return QIcon(pix)

def glyph(name,color='#a4a9bd',size=24):
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">{PATHS[name]}</svg>'
    pix=QPixmap(size*2,size*2);pix.fill(Qt.transparent)
    p=QPainter(pix);QSvgRenderer(svg.encode()).render(p);p.end();pix.setDevicePixelRatio(2)
    return QIcon(pix)

class Backdrop(QWidget):
    def __init__(self,window):super().__init__();self.window=window
    def paintEvent(self,event):
        p=QPainter(self);c=self.window.colors;p.fillRect(self.rect(),QColor(c['bg']))
        color=QColor(c['accent']);color.setAlpha(22 if c['dark'] else 14)
        gradient=QRadialGradient(self.width()*.75,-80,self.width()*.65);gradient.setColorAt(0,color);gradient.setColorAt(1,QColor(0,0,0,0))
        p.fillRect(self.rect(),gradient)

class ThemeCard(QAbstractButton):
    def __init__(self,key,window):
        super().__init__();self.key=key;self.window=window;self.setCheckable(True);self.setCursor(Qt.PointingHandCursor)
        self.setMinimumWidth(210);self.setFixedHeight(182);self.setAccessibleName(tr(THEMES[key]['name']))
        self.setToolTip(tr(THEMES[key]['name']));self.setFocusPolicy(Qt.StrongFocus)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);c=self.window.colors;t=THEMES[self.key]
        r=QRectF(self.rect()).adjusted(2,2,-2,-2);hovered=self.underMouse();focused=self.hasFocus()
        border=c['accent'] if self.isChecked() else c['muted'] if hovered else c['line']
        p.setPen(QPen(QColor(border),2 if self.isChecked() else 1))
        p.setBrush(QColor(c['card'] if hovered and not self.isChecked() else c['panel']));p.drawRoundedRect(r,16,16)
        if focused and not self.isChecked():
            p.setPen(QPen(QColor(c['accent']),1,Qt.DashLine));p.setBrush(Qt.NoBrush);p.drawRoundedRect(r.adjusted(4,4,-4,-4),13,13)
        preview=QRectF(r.x()+12,r.y()+12,r.width()-24,116)
        p.setPen(Qt.NoPen);p.setBrush(QColor(t['bg']));p.drawRoundedRect(preview,10,10)
        p.setBrush(QColor(t['panel']));p.drawRoundedRect(QRectF(preview.x()+9,preview.y()+9,22,98),6,6)
        for y in [19,42,65]:
            p.setBrush(QColor(t['accent'] if y==19 else t['line']));p.drawRoundedRect(QRectF(preview.x()+15,preview.y()+y,10,10),3,3)
        p.setBrush(QColor(t['text']));p.drawRoundedRect(QRectF(preview.x()+44,preview.y()+14,53,5),2,2)
        p.setBrush(QColor(t['input']));p.drawRoundedRect(QRectF(preview.x()+44,preview.y()+29,preview.width()-57,9),4,4)
        col=(preview.width()-65)/3
        for i in range(3):
            block=QRectF(preview.x()+44+i*(col+4),preview.y()+48,col,55)
            g=QLinearGradient(block.topLeft(),block.bottomRight());g.setColorAt(0,QColor(t['accent']));g.setColorAt(1,QColor(t['card']))
            p.setBrush(g);p.drawRoundedRect(block,5,5)
        p.setPen(QColor(c['text']));font=QFont(self.font());font.setPixelSize(14);font.setWeight(QFont.Medium);p.setFont(font)
        p.drawText(QRectF(r.x()+16,r.y()+138,r.width()-60,23),Qt.AlignVCenter,tr(t['name']))
        p.setPen(Qt.NoPen);p.setBrush(QColor(t['accent']));p.drawEllipse(QRectF(r.right()-33,r.y()+141,14,14))
        if self.isChecked():
            p.setPen(QPen(QColor(t['ink']),1.8));x=r.right()-30;y=r.y()+148;p.drawLine(int(x),int(y),int(x+3),int(y+3));p.drawLine(int(x+3),int(y+3),int(x+8),int(y-3))

class Toggle(QAbstractButton):
    def __init__(self,text='',parent=None):
        super().__init__(parent);self.setText(text);self.setCheckable(True);self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(32);self.setFocusPolicy(Qt.StrongFocus)
    def sizeHint(self):return QSize(self.fontMetrics().horizontalAdvance(self.text())+64,32)
    def paintEvent(self,event):
        window=self.window();c=getattr(window,'colors',THEMES['studio']);p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        if self.hasFocus():
            p.setPen(QPen(QColor(c['accent']),1,Qt.DashLine));p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(.5,.5,-.5,-.5),8,8)
        r=QRectF(0,(self.height()-20)/2,36,20);p.setPen(Qt.NoPen)
        track=QColor(c['accent'] if self.isChecked() else c['line'])
        if self.underMouse() and not self.isChecked():track=track.lighter(118)
        p.setBrush(track);p.drawRoundedRect(r,10,10)
        p.setBrush(QColor(c['ink'] if self.isChecked() else c['muted']));p.drawEllipse(QRectF(19 if self.isChecked() else 3,r.y()+3,14,14))
        p.setPen(QColor(c['text']));p.drawText(self.rect().adjusted(49,0,0,0),Qt.AlignVCenter,self.text())
