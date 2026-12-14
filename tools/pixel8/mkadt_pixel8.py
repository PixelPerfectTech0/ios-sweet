"""Make the Pixel 8 Apple Device Tree from the LG one (out\\judyln.adt), which the iOS kernel already
accepts, by swapping in Pixel 8 values (all from Google's device tree and the 2d diagnostic boot):

  kernel RAM   0x900000000 + 2 GB (upper bank; every fixed reserved area is below 4 GB)
  GIC          GICD 0x10400000 (64K), GICR 0x10440000 (2M, 9 cores x 128K), virtual timer INTID 27
  timer        24.576 MHz
  cores        9, MPIDR Aff1 = core (0x000..0x800)
  screen       0xFAC00000, 1080 x 2400, 4 bytes/pixel (found through the DPU)
  storage      Samsung UFS host 0x13200000 (needs kernel patch 0102-pixel8-exynos-ufs)

usage: mkadt_pixel8.py <judyln.adt> <out.adt> [--dump]
"""
import copy, struct, sys

sys.path.insert(0, r'C:\g7-ios-port\work\fork\tools')
import adt  # noqa: E402

PHYS_BASE, MEM_SIZE = 0x900000000, 0x80000000
PANIC_LOG_SIZE = 0x100000
SOC_BASE = 0x01000000
GICD, GICD_SIZE = 0x10400000, 0x10000
GICR, GICR_SIZE = 0x10440000, 0x200000
VTIMER_INTID = 27
TIMEBASE = 24576000
NCPUS = 9
FB, FB_W, FB_H = 0xFAC00000, 1080, 2400
FB_STRIDE = FB_W * 4
FB_SIZE = (FB_STRIDE * FB_H + 0xfffff) & ~0xfffff

u32 = lambda *v: struct.pack('<%dI' % len(v), *v)
u64 = lambda *v: struct.pack('<%dQ' % len(v), *v)


def name(n):
    return dict((k, v) for k, f, v in n.props).get('name', b'').rstrip(b'\0').decode()


def child(n, nm):
    return next(c for c in n.children if name(c) == nm)


def setp(n, key, val):
    for i, (k, f, v) in enumerate(n.props):
        if k == key:
            n.props[i] = (k, f, val)
            return
    n.props.append((key, 0, val))


def build(src):
    root, _ = adt.parse(open(src, 'rb').read())
    mem = MEM_SIZE - PANIC_LOG_SIZE
    chosen = child(root, 'chosen')
    setp(chosen, 'dram-base', u64(PHYS_BASE))
    setp(chosen, 'dram-size', u64(mem))
    setp(child(root, 'pram'), 'reg', u64(PHYS_BASE + mem, PANIC_LOG_SIZE))

    cpus = child(root, 'cpus')
    template = cpus.children[-1]
    used = set()
    for n in root_walk(root):
        for k, f, v in n.props:
            if k == 'AAPL,phandle':
                used.add(struct.unpack('<I', v)[0])
    nxt = max(used) + 1
    while len(cpus.children) < NCPUS:
        c = copy.deepcopy(template)
        core = len(cpus.children)
        setp(c, 'name', ('cpu%d' % core).encode() + b'\0')
        setp(c, 'AAPL,phandle', u32(nxt)); nxt += 1
        cpus.children.append(c)
    for core, c in enumerate(cpus.children):
        setp(c, 'reg', u32(core << 8))
        setp(c, 'cpu-id', u32(core))
        setp(c, 'cluster-core-id', u32(core))
        setp(c, 'l2-cache-id', u32(core))
        setp(c, 'state', b'running\0' if core == 0 else b'stopped\0')
        for k in ('timebase-frequency', 'peripheral-frequency', 'fixed-frequency'):
            setp(c, k, u32(TIMEBASE))

    gic = child(child(root, 'arm-io'), 'gic')
    setp(gic, 'reg', u64(GICD - SOC_BASE, GICD_SIZE, GICR - SOC_BASE, GICR_SIZE))
    setp(gic, 'virtual-timer-intid', u32(VTIMER_INTID))

    fb = child(root, 'sweet-fbcon')
    setp(fb, 'reg', u64(FB, FB_SIZE))
    setp(fb, 'width', u32(FB_W))
    setp(fb, 'height', u32(FB_H))
    setp(fb, 'stride', u32(FB_STRIDE))

    # The LG's Qualcomm UFS node is replaced by the Pixel's Samsung host (bsd/dev/sweet_ufs.c, patch 0102):
    # reg = UFSHCI; exynos-regs = <vendor HCI, UniPro, M-PHY, VCC GPIO bank> (address, size pairs);
    # vcc-gpio-pin = the device's power pin in that bank (DT fixedregulator "ufs-vcc": gpp0 pin 1).
    ufs = child(root, 'sweet-ufs')
    setp(ufs, 'compatible', b'samsung,exynos-ufs\0')
    setp(ufs, 'reg', u64(0x13200000, 0x3000))
    setp(ufs, 'exynos-regs', u64(0x13201100, 0x1000, 0x13280000, 0x8000, 0x13204000, 0x4000, 0x10840000, 0x1000))
    setp(ufs, 'vcc-gpio-pin', u32(1))
    return root


def root_walk(n):
    yield n
    for c in n.children:
        yield from root_walk(c)


if __name__ == '__main__':
    root = build(sys.argv[1])
    blob = adt.serialize(root)
    open(sys.argv[2], 'wb').write(blob)
    if '--dump' in sys.argv:
        adt.dump(adt.parse(blob)[0])
    print('%s: %d bytes' % (sys.argv[2], len(blob)))
