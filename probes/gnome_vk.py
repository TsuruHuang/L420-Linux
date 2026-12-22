"""Check Vulkan graphics-queue creation without a window or a swapchain."""
import ctypes as c
import json
import os
from pathlib import Path
import signal
import subprocess

P, U, I = c.c_void_p, c.c_uint32, c.c_int32
ref = c.byref


class Instance(c.Structure):
    _fields_ = [('kind',U),('next',P),('flags',U),('app',P),('layers',U),('names',P),
                ('extensions',U),('extension_names',P)]


class Queue(c.Structure):
    _fields_ = [('kind',U),('next',P),('flags',U),('index',U),('count',U),('priority',P)]


class Device(c.Structure):
    _fields_ = [('kind',U),('next',P),('flags',U),('count',U),('queues',P),
                ('layers',U),('names',P),('extensions',U),('extension_names',P),('features',P)]


class Properties(c.Structure):
    _fields_ = [('flags',U),('count',U),('timestamp',U),('extent',U*3)]


def fn(name, result, *args):
    f = getattr(vulkan, name)
    f.restype, f.argtypes = result, args
    return f


def expect(code, step):
    if code:
        raise RuntimeError(step+' '+str(code))


def inspect():
    instance = P()
    expect(fn('vkCreateInstance', I, P,P,P)(ref(Instance(1)),None,ref(instance)), 'instance')
    try:
        count = U()
        devices = fn('vkEnumeratePhysicalDevices', I, P,P,P)
        expect(devices(instance,ref(count),None), 'count')
        if count.value != 1:
            raise RuntimeError('single GPU required')
        gpu = P()
        expect(devices(instance,ref(count),ref(gpu)), 'device')
        props = (c.c_uint64*512)()
        fn('vkGetPhysicalDeviceProperties',None,P,P)(gpu,ref(props))
        if b'Mali-G78' not in bytes(props)[20:276]:
            raise RuntimeError('unexpected GPU')
        families = fn('vkGetPhysicalDeviceQueueFamilyProperties',None,P,P,P)
        families(gpu,ref(count),None)
        queue_props = (Properties*count.value)()
        families(gpu,ref(count),queue_props)
        index = next(i for i,p in enumerate(queue_props) if p.flags & 1 and p.count)
        priority = c.c_float(1)
        queue = Queue(2,None,0,index,1,c.addressof(priority))
        device = P()
        create = Device(3,None,0,1,c.addressof(queue))
        expect(fn('vkCreateDevice',I,P,P,P,P)(gpu,ref(create),None,ref(device)), 'create')
        try:
            handle = P()
            fn('vkGetDeviceQueue', None, P,U,U,P)(device,index,0,ref(handle))
            return {'mali_g78':True, 'graphics_queue':bool(handle)}
        finally:
            fn('vkDestroyDevice',None,P,P)(device,None)
    finally:
        fn('vkDestroyInstance',None,P,P)(instance,None)


def allowed_session():
    flags = Path('/proc/cmdline').read_text().split()
    kind = subprocess.check_output(['/usr/bin/findmnt', '-nro', 'FSTYPE', '/']).strip()
    return (('kirin_gnome' in flags and kind == b'tmpfs') or
            ('kirin_station' in flags and kind == b'ext4' and
             Path('/etc/kirin/workstation-v1').is_file()))


if __name__ == '__main__':
    base = '/home/ubuntu/kirin-mali'
    if (os.getuid() != 1000 or os.environ.get('VK_DRIVER_FILES') != base+'/vendor.json'
            or os.environ.get('LD_LIBRARY_PATH') != base
            or not allowed_session()):
        raise SystemExit('unexpected environment')
    signal.alarm(12)
    vulkan = c.CDLL('libvulkan.so.1')
    try:
        print(json.dumps(inspect()))
    except RuntimeError as exc:
        print(json.dumps({'error':str(exc)}))
