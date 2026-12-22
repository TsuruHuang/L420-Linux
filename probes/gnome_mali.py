"""Process-local Mali test on ARM64 GNOME. No replacements, no modesets."""
import ctypes as c
import json
import os
from pathlib import Path
import signal
import subprocess
import sys

P, I, U, S, F = c.c_void_p, c.c_int, c.c_uint, c.c_size_t, c.c_float
ref = c.byref


def api(name, result, *args):
    func = getattr(lib, name)
    func.restype, func.argtypes = result, args
    return func


def attrs(*items):
    return (I * (len(items)+1))(*items, 0x3038)


def gbm():
    fd = os.open('/dev/dri/renderD128', os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if os.fstat(fd).st_rdev != os.makedev(226, 128):
            raise RuntimeError('unexpected render node')
        device = api('gbm_create_device', P, I)(fd)
        if not device:
            raise RuntimeError('gbm device')
        result['gbm'] = True
        try:
            egl(device)
        finally:
            api('gbm_device_destroy', None, P)(device)
    finally:
        os.close(fd)


def egl(device=None):
    error = api('eglGetError', I)

    def require(value, step):
        if not value:
            raise RuntimeError(step+' '+hex(error()))
        return value

    if device:
        proc = api('eglGetProcAddress', P, c.c_char_p)(b'eglGetPlatformDisplayEXT')
        platform = c.CFUNCTYPE(P, U, P, P)(require(proc, 'platform'))
        display = require(platform(0x31D7, device, None), 'gbm display')
    else:
        display = require(api('eglGetDisplay', P, P)(None), 'display')
    maj, minor = I(), I()
    require(api('eglInitialize', U, P, P, P)(display, ref(maj), ref(minor)), 'initialize')
    result['egl'] = [maj.value, minor.value]
    cfg, count = P(), I()
    config = attrs(0x3033, 1, 0x3040, 4, 0x3024, 8, 0x3023, 8, 0x3022, 8)
    require(api('eglChooseConfig', U, P, P, P, I, P)(display, config, ref(cfg), 1, ref(count)), 'config')
    require(count.value, 'no pbuffer config')
    dim = attrs(0x3057, 16, 0x3056, 16)
    surf = require(api('eglCreatePbufferSurface', P, P, P, P)(display, cfg, dim), 'surface')
    ctx = require(api('eglCreateContext', P, P, P, P, P)(display, cfg, None, attrs(0x3098, 2)), 'context')
    current = api('eglMakeCurrent', U, P, P, P, P)
    require(current(display, surf, surf, ctx), 'current')
    renderer = api('glGetString', c.c_char_p, U)(0x1F01) or b''
    result['mali'] = b'mali' in renderer.lower()
    pixels = (c.c_ubyte * 4)()
    for color in [(1, 0, 0), (0, 1, 1)]:
        api('glClearColor', None, F, F, F, F)(*color, 1)
        api('glClear', None, U)(0x4000)
        api('glReadPixels', None, I, I, I, I, U, U, P)(8, 8, 1, 1, 0x1908, 0x1401, pixels)
        if list(pixels[:3]) != [255*t for t in color] or api('glGetError', U)():
            raise RuntimeError('pixel mismatch')
    result['pixels'] = True
    current(display, None, None, None)
    api('eglDestroyContext', U, P, P)(display, ctx)
    api('eglDestroySurface', U, P, P)(display, surf)
    api('eglTerminate', U, P)(display)


KERNEL = b"""
float ridge(float x, float seed) {
    return .067f*sin(11*x+seed)+.037f*sin(26*x+seed*3)+.011f*sin(65*x)
          +.005f*sin(119*x+seed)+.003f*sin(190*x+seed);
}
__kernel void draw(__global uchar *rgb) {
    int i = get_global_id(0);
    int j = get_global_id(1);
    float u = (i+.5f)/800.f, v = (j+.5f)/450.f;
    float2 p = (float2)((u-.649f)*1.7777778f,v-.42f);
    float d = length(p);
    float3 sky = mix((float3)(12,19,59),(float3)(157,99,182),smoothstep(0.f,.56f,v));
    sky = mix(sky,(float3)(255,150,99),smoothstep(.31f,.68f,v));
    float sparkle = sin((i+17)*12.3f+j*7.7f)*134.1f;
    sparkle -= floor(sparkle);
    sky += (sparkle>.998f ? 110.f : 0.f)*max(0.f,1.f-v*2.5f);
    sky += (float3)(95,53,12)*exp(-5.f*d);
    if (d<.137f) sky = mix((float3)(255,248,191),(float3)(255,174,95),smoothstep(.32f,.53f,v));
    float3 color=sky;
    if(v>.57f+ridge(u,1.f)) color=(float3)(126,70,138);
    if(v>.63f+ridge(u,3.f)) color=(float3)(68,48,109);
    if(v>.703f) {
        float wave = .5f+.25f*sin(v*540.f+sin(u*25.f))+.25f*sin(v*920.f+u*18.f);
        color=mix((float3)(99,82,165),(float3)(19,36,78),smoothstep(.68f,1.f,v));
        color+=wave*12.f;
        color=mix(color,(float3)(255,178,114),smoothstep(.35f,.79f,wave)*exp(-16.f*fabs(u-.65f)));
    }
    if(v>.90f+ridge(u,6.f)-.15f*cos(6.283185f*u)) color=(float3)(13,17,48);
    if(i==0 && j==0) color=(float3)(4,32,128);
    if(i==799 && j==449) color=(float3)(128,32,4);
    vstore3(convert_uchar3_sat_rte(color),j*800+i,rgb);
}
"""


def render(ctx, queue, device, ok):
    code = c.c_char_p(KERNEL)
    err = I()
    program = api('clCreateProgramWithSource',P,P,U,P,P,P)(ctx,1,ref(code),None,ref(err))
    ok(err.value, 'source')
    ok(api('clBuildProgram',I,P,U,P,P,P,P)(program,1,ref(device),None,None,None), 'build')
    kernel = api('clCreateKernel',P,P,c.c_char_p,P)(program,b'draw',ref(err))
    ok(err.value, 'kernel')
    n = 800*450*3
    buf = P(api('clCreateBuffer',P,P,c.c_ulong,S,P,P)(ctx,2,n,None,ref(err)))
    ok(err.value, 'image buffer')
    ok(api('clSetKernelArg',I,P,U,S,P)(kernel,0,c.sizeof(P),ref(buf)), 'argument')
    work = (S*2)(800,450)
    ok(api('clEnqueueNDRangeKernel',I,P,P,U,P,P,P,U,P,P)(
        queue,kernel,2,None,work,None,0,None,None), 'draw')
    out = (c.c_ubyte*n)()
    ok(api('clEnqueueReadBuffer',I,P,P,U,S,S,P,U,P,P)(
        queue,buf,1,0,n,out,0,None,None), 'read pixels')
    if out[:3] != [4,32,128] or out[-3:] != [128,32,4] or len(set(bytes(out))) < 128:
        raise RuntimeError('image check')
    with Path('/home/ubuntu/mali-test.ppm').open('xb') as f:
        f.write(b'P6\n800 450\n255\n'+bytes(out))
    result['image'] = [800,450]
    for kind, obj in [('MemObject',buf), ('Kernel',kernel), ('Program',program)]:
        ok(api('clRelease'+kind,I,P)(obj), 'release')


def compute():
    def ok(code, stage):
        if code:
            raise RuntimeError(stage+' '+str(code))

    platform, device, err = P(), P(), I()
    ok(api('clGetPlatformIDs', I, U, P, P)(1, ref(platform), None), 'platform')
    ok(api('clGetDeviceIDs', I, P, c.c_ulong, U, P, P)(platform, 4, 1, ref(device), None), 'gpu')
    name = c.create_string_buffer(256)
    ok(api('clGetDeviceInfo', I, P, U, S, P, P)(device, 0x102B, len(name), name, None), 'name')
    result['mali'] = b'mali' in name.value.lower()
    ctx = api('clCreateContext', P, P, U, P, P, P, P)(None, 1, ref(device), None, None, ref(err))
    ok(err.value, 'context')
    queue = api('clCreateCommandQueue', P, P, P, c.c_ulong, P)(ctx, device, 0, ref(err))
    ok(err.value, 'queue')
    buf = api('clCreateBuffer', P, P, c.c_ulong, S, P, P)(ctx, 1, 1024, None, ref(err))
    ok(err.value, 'buffer')
    pattern = U(0x1248)
    out = (U*256)()
    ok(api('clEnqueueFillBuffer', I, P,P,P,S,S,S,U,P,P)(
        queue,buf,ref(pattern),4,0,1024,0,None,None), 'fill')
    ok(api('clEnqueueReadBuffer', I, P,P,U,S,S,P,U,P,P)(
        queue,buf,1,0,1024,out,0,None,None), 'read')
    result['buffer'] = all(n == pattern.value for n in out)
    if sys.argv[1] == 'draw':
        render(ctx, queue, device, ok)
    for kind, obj in [('MemObject',buf), ('CommandQueue',queue), ('Context',ctx)]:
        ok(api('clRelease'+kind, I, P)(obj), 'release')


def allowed_session():
    flags = Path('/proc/cmdline').read_text().split()
    kind = subprocess.check_output(['/usr/bin/findmnt', '-nro', 'FSTYPE', '/']).strip()
    return (('kirin_gnome' in flags and kind == b'tmpfs') or
            ('kirin_station' in flags and kind == b'ext4' and
             Path('/etc/kirin/workstation-v1').is_file()))


if __name__ == '__main__':
    folder = Path('/home/ubuntu/kirin-mali')
    if (os.getuid() != 1000 or os.environ.get('LD_LIBRARY_PATH') != str(folder)
            or not allowed_session()):
        raise SystemExit('only private GNOME trial')
    signal.alarm(15)
    result = {'test': sys.argv[1]}
    try:
        lib = c.CDLL(str(folder/'libmali.so.0.23.0'), mode=os.RTLD_LOCAL | os.RTLD_NOW)
        result['loaded'] = True
        if sys.argv[1] == 'inspect':
            result['entrypoints'] = [n for n in ('eglGetDisplay','glClear','clGetPlatformIDs','gbm_create_device')
                                     if hasattr(lib,n)]
        elif sys.argv[1] == 'egl':
            egl()
        elif sys.argv[1] == 'gbm':
            gbm()
        elif sys.argv[1] in ('compute', 'draw'):
            compute()
    except (RuntimeError, OSError, AttributeError) as exc:
        result['error'] = str(exc)[:140]
    print(json.dumps(result), flush=True)
