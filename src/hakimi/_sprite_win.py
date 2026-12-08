"""Bounded GUI-thread Win32 compositor sprites; no screen-sized backing store."""
import ctypes as C
from ctypes import wintypes as W
from PySide6.QtGui import QImage

P = C.c_void_p
I = C.c_int
U = W.DWORD
class Point(C.Structure):
    _fields_ = [('x', I), ('y', I)]
class Blend(C.Structure):
    _fields_ = [(k, C.c_ubyte) for k in ('op', 'flags', 'alpha', 'format')]
class Bitmap(C.Structure):
    _fields_ = [('size', U), ('width', I), ('height', I), ('planes', W.WORD),
                ('bpp', W.WORD), ('compression', U), ('image_size', U),
                ('xppm', I), ('yppm', I), ('used', U), ('important', U)]
def api(dll, name, result, *args):
    f = getattr(dll, name)
    f.restype, f.argtypes = result, args
    return f
u = C.WinDLL('user32', use_last_error=True)
g = C.WinDLL('gdi32', use_last_error=True)
create = api(u,'CreateWindowExW',P,U,W.LPCWSTR,W.LPCWSTR,U,I,I,I,I,P,P,P,P)
destroy = api(u,'DestroyWindow',I,P)
show = api(u,'ShowWindow',I,P,I)
move = api(u,'SetWindowPos',I,P,P,I,I,I,I,U)
upload = api(u,'UpdateLayeredWindow',I,P,P,P,P,P,P,U,P,U)
dc_new = api(g,'CreateCompatibleDC',P,P)
dc_del = api(g,'DeleteDC',I,P)
dib_new = api(g,'CreateDIBSection',P,P,P,U,P,P,U)
select = api(g,'SelectObject',P,P,P)
delete = api(g,'DeleteObject',I,P)
region = api(g,'CreateRectRgn',P,I,I,I,I)
setregion = api(u,'SetWindowRgn',I,P,P,I)
def check(ok):
    if not ok:
        raise C.WinError(C.get_last_error())
    return ok

class Sprite:
    def __init__(self):
        self.h = check(create(0x080800A8,'STATIC','',0x80000000,0,0,1,1,None,None,None,None))
        self.dc = self.bitmap = self.previous = None
        self.key = self.pos = self.opacity = self.clip = None
        self.visible = False

    def release_image(self):
        if self.dc and self.previous:
            select(self.dc,self.previous)
        if self.bitmap: delete(self.bitmap)
        if self.dc: dc_del(self.dc)
        self.dc = self.bitmap = self.previous = self.key = None

    def prepare(self, pm):
        self.release_image()
        im = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.size = Point(im.width(),im.height())
        header = Bitmap(C.sizeof(Bitmap),im.width(),-im.height(),1,32)
        bits = P()
        self.dc = check(dc_new(None))
        self.bitmap = check(dib_new(self.dc,C.byref(header),0,C.byref(bits),None,0))
        self.previous = check(select(self.dc,self.bitmap))
        C.memmove(bits, bytes(im.constBits()), im.sizeInBytes())
        self.key = pm.cacheKey()
        self.opacity = None

    def close(self):
        self.release_image()
        if self.h: destroy(self.h)
        self.h = None

class SpritePool:
    """Recycle active-burst HWNDs; release HWND and GDI resources at idle."""
    cap = 48
    def __init__(self):
        self.active, self.free = {}, []
        self.uploads = self.moves = self.peak = 0
        self.upload_pixels = self.max_upload_pixels = 0

    def sync(self, rows):
        wanted = {id(i) for i, *_ in rows}
        for key in self.active.keys() - wanted:
            s = self.active.pop(key)
            show(s.h,0)
            s.visible = False
            s.release_image()
            self.free.append(s)
        if not rows:
            self.clear()
        if len(rows) > self.cap: raise OverflowError('sprite pool capacity')
        for item,x,y,left,right in rows:
            key = id(item)
            s = self.active.get(key)
            if s is None:
                s = self.active[key] = self.free.pop() if self.free else Sprite()
            self.peak = max(self.peak,len(self.active))
            if s.key != item.pixmap.cacheKey(): s.prepare(item.pixmap)
            clip = (max(0,left-x), min(s.size.x,right-x))
            if clip[1] <= clip[0]:
                if s.visible: show(s.h,0); s.visible=False
                continue
            region_key = (*clip, s.size.y) if clip != (0,s.size.x) else None
            if region_key != s.clip:
                r = check(region(clip[0],0,clip[1],s.size.y)) if clip != (0,s.size.x) else None
                if not setregion(s.h,r,0):
                    if r: delete(r)
                    raise C.WinError(C.get_last_error())
                s.clip = region_key
            alpha = round(max(0,min(1,item.alpha)) * 240)
            if s.opacity != alpha:
                if not s.dc:
                    s.prepare(item.pixmap)
                pos, src, blend = Point(x,y), Point(0,0), Blend(0,0,alpha,1)
                check(upload(s.h,None,C.byref(pos),C.byref(s.size),s.dc,C.byref(src),0,C.byref(blend),2))
                self.uploads += 1
                area = s.size.x * s.size.y
                self.upload_pixels += area
                self.max_upload_pixels = max(self.max_upload_pixels, area)
                if alpha == 240:
                    # The compositor now owns the opaque backing surface. Drop
                    # the staging DIB and DC throughout the long moving phase.
                    cache_key = s.key
                    s.release_image()
                    s.key = cache_key
                s.opacity = alpha
            elif s.pos != (x,y):
                check(move(s.h,None,x,y,0,0,0x0015))
                self.moves += 1
            if not s.visible:
                check(move(s.h,-1,0,0,0,0,0x0053))
                s.visible=True
            s.pos = (x,y)

    def clear(self):
        for s in (*self.active.values(),*self.free): s.close()
        self.active.clear()
        self.free.clear()

