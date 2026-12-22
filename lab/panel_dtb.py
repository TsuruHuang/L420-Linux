"""Add a reserved-RAM simple framebuffer to the transient QEMU virt board only."""
import struct


def word(*values):
    return struct.pack('>'+len(values)*'I', *values)


def aligned(data):
    return data+bytes(-len(data) % 4)


def framebuffer(raw):
    header = list(struct.unpack_from('>10I', raw))
    magic, _, start, end, _, version, _, _, size, length = header
    if (magic, version, end-start) != (0xd00dfeed, 17, length):
        raise ValueError('unexpected QEMU tree')
    tree = raw[start:end]
    names = bytearray(raw[end:end+size])
    if (b'linux,dummy-virt\0' not in tree or b'reserved-memory\0' in tree or
            word(0, 0x40000000, 0, 0xc0000000) not in tree or not tree.endswith(word(2, 9))):
        raise ValueError('unexpected virt RAM layout')

    def prop(name, value):
        offset = len(names)
        names.extend(name.encode()+b'\0')
        return word(3, len(value), offset)+aligned(value)

    def node(name, body):
        return word(1)+aligned(name.encode()+b'\0')+body+word(2)

    region = word(0, 0xfc000000, 0, 0x1000000)
    reserved = node('reserved-memory', prop('#address-cells', word(2))+prop('#size-cells', word(2))+
                    prop('ranges', b'')+node('display@fc000000', prop('reg', region)+prop('no-map', b'')))
    panel = node('framebuffer@fc000000', prop('compatible', b'simple-framebuffer\0')+
                 prop('reg', region)+prop('width', word(2160))+prop('height', word(1440))+
                 prop('stride', word(8640))+prop('format', b'x8r8g8b8\0')+prop('status', b'okay\0'))
    # A root platform device binds simpledrm on this kernel.
    tree = tree[:-8]+panel+reserved+word(2, 9)
    header[3], header[8], header[9] = start+len(tree), len(names), len(tree)
    header[1] = start+len(tree)+len(names)
    return word(*header)+raw[40:start]+tree+names
