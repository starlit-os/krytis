import struct, sys, hashlib
def sections(path):
    d = open(path, 'rb').read()
    pe = struct.unpack_from('<I', d, 0x3c)[0]
    n = struct.unpack_from('<H', d, pe + 6)[0]
    opt = struct.unpack_from('<H', d, pe + 20)[0]
    s = pe + 24 + opt
    out = {}
    for i in range(n):
        name, vsize, va, rsize, rptr = struct.unpack_from('<8sIIII', d, s + 40 * i)
        out[name.rstrip(b'\0').decode()] = d[rptr:rptr + min(vsize, rsize)]
    return out
if __name__ == '__main__':
    s = sections(sys.argv[1])
    print(list(s))
    print(s['.cmdline'].decode().strip())
    print(s.get('.osrel', b'').decode()[:400])
    print('boot digest', hashlib.sha256(s['.linux'] + s['.initrd']).hexdigest())
