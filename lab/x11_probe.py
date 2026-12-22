"""Create and read back a small X11 window using the real ARM64 Xlib."""
import ctypes as c
import os

if os.getuid()!=1000 or os.environ['DISPLAY']!=':7':
    raise RuntimeError('display lab only')
lib=c.CDLL('libX11.so.6')
P,I,U,L=c.c_void_p,c.c_int,c.c_uint,c.c_ulong


def call(name,result,*args):
    fn=getattr(lib,'X'+name)
    fn.argtypes=args
    fn.restype=result
    return fn


d=call('OpenDisplay',P,c.c_char_p)(None)
if not d:
    raise RuntimeError('no X11 connection')
w=call('DisplayWidth',I,P,I)(d,0)
h=call('DisplayHeight',I,P,I)(d,0)
print('virtual screen',w,h,flush=True)
if (w,h)!=(2160,1440):
    raise RuntimeError('wrong display mode')
root=call('DefaultRootWindow',L,P)(d)
win=call('CreateSimpleWindow',L,P,L,I,I,U,U,U,L,L)(d,root,10,10,400,240,0,0,0x19304c)
call('MapWindow',I,P,L)(d,win)
gc=call('CreateGC',P,P,L,L,P)(d,win,0,None)
call('SetForeground',I,P,P,L)(d,gc,0x42c8ae)
call('FillRectangle',I,P,L,P,I,I,U,U)(d,win,gc,40,40,80,60)
im=call('GetImage',P,P,L,I,I,U,U,L,I)(d,win,0,0,400,240,0xffffffff,2)
pixel=call('GetPixel',L,P,I,I)
if not im or pixel(im,0,0)!=0x19304c or pixel(im,50,50)!=0x42c8ae:
    raise RuntimeError('pixel mismatch')
call('DestroyImage',I,P)(im)
call('FreeGC',I,P,P)(d,gc)
call('DestroyWindow',I,P,L)(d,win)
call('CloseDisplay',I,P)(d)
print('LAB-X11-PIXELS')
