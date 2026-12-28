import io
import struct

from .recognise import recognise


HEADER = b'reMarkable .lines file, version='
TOOLS = {0, 1, 2, 3, 4, 7, 12, 13, 14, 15, 16, 17, 21}


def pen(tool):
    if tool in (6, 8):
        raise ValueError('Eraser requires a composited page')
    if tool in (5, 18, 23):
        return False
    if tool not in TOOLS:
        raise ValueError('Unknown pen')
    return True


def v5(data):
    def read(fmt):
        try:
            return struct.unpack(fmt, data.read(struct.calcsize(fmt)))
        except struct.error:
            raise ValueError('Incomplete page') from None

    data.seek(43)
    layers, = read('<I')
    for _ in range(layers):
        lines, = read('<I')
        for _ in range(lines):
            tool, _, _, _, _, size = read('<IIIfII')
            if size > 150000:
                raise ValueError('Stroke too large')
            points = [read('<ff16x') for _ in range(size)]
            if pen(tool) and points:
                yield points
    if data.read(1):
        raise ValueError('Unexpected page suffix')


def v6(data):
    from rmscene import read_tree, scene_items

    def visible(group):
        if group.visible.value:
            for item in group.children.values():
                if isinstance(item, scene_items.Group):
                    yield from visible(item)
                elif isinstance(item, scene_items.Line) and pen(int(item.tool)) and item.points:
                    yield [(point.x, point.y) for point in item.points]

    yield from visible(read_tree(data).root)


def transcribe(raw, language):
    if len(raw) > 16 * 1024 * 1024:
        raise ValueError('Page too large')
    for version, reader in [(b'5', v5), (b'6', v6)]:
        if raw.startswith(HEADER + version + b' ' * 10):
            return recognise(reader(io.BytesIO(raw)), language)
    raise ValueError('Unsupported page format')
