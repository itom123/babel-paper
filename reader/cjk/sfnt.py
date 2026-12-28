import struct
from functools import lru_cache
from pathlib import Path

SFNT_TAGS = (b"\x00\x01\x00\x00", b"OTTO", b"true")
SINGLE = 1
EXTENSION = 7


class FontError(ValueError):
    pass


def read_faces(path):
    path = Path(path)
    data = path.read_bytes()
    offsets = (0,)
    try:
        if data[:4] == b"ttcf":
            count = struct.unpack_from(">I", data, 8)[0]
            offsets = struct.unpack_from(f">{count}I", data, 12)
        if not offsets:
            raise FontError("the collection is empty")
        return [Face(data, offset) for offset in offsets]
    except FontError as error:
        raise FontError(f"{path.name}: {error}") from error
    except (struct.error, UnicodeDecodeError) as error:
        raise FontError(f"{path.name}: damaged font file") from error


class Face:
    def __init__(self, data, offset=0):
        self.data = data
        if data[offset:offset + 4] not in SFNT_TAGS:
            raise FontError("not an OpenType font")
        self.tables = {}
        for index in range(self._u16(offset + 4)):
            tag, _, start, length = struct.unpack_from(">4sIII", data, offset + 12 + 16 * index)
            if start + length > len(data):
                raise FontError("a table ends after the file")
            self.tables[tag.decode("latin-1")] = start
        self.names = self._read_names()
        self.cmap = self._read_cmap()
        self.weight, _, self.embedding = self._u16s(self._table("OS/2") + 4, 3)
        self.scripts, self._features, self._lookups = self._read_gsub()
        self._steps = lru_cache(None)(self._language_steps)

    @property
    def family(self):
        return self.names.get(21) or self.names.get(16) or self.names.get(1, "")

    @property
    def license(self):
        return self.names.get(13, "")

    def localized(self, codepoint, script, language):
        glyph = self.cmap.get(codepoint)
        for step in self._steps(script, language):
            glyph = step.get(glyph, glyph)
        return glyph

    def _language_steps(self, script, language):
        systems = self.scripts.get(script) or self.scripts.get("DFLT", {})
        chosen = systems.get(language, systems.get(None, ()))
        lookups = {lookup for index in chosen if self._features[index][0] == "locl" for lookup in self._features[index][1]}
        return [self._single_map(self._lookups[lookup]) for lookup in sorted(lookups)]

    def _u16(self, offset):
        return struct.unpack_from(">H", self.data, offset)[0]

    def _u32(self, offset):
        return struct.unpack_from(">I", self.data, offset)[0]

    def _u16s(self, offset, count):
        return struct.unpack_from(f">{count}H", self.data, offset)

    def _table(self, tag):
        if tag not in self.tables:
            raise FontError(f"no {tag} table")
        return self.tables[tag]

    def _read_names(self):
        table = self._table("name")
        count, storage = self._u16s(table + 2, 2)
        names = {}
        for index in range(count):
            platform, encoding, language, name, length, offset = self._u16s(table + 6 + 12 * index, 6)
            if platform == 3 and encoding in (1, 10) and language == 0x409:
                start = table + storage + offset
                names[name] = self.data[start:start + length].decode("utf-16-be")
        return names

    def _read_cmap(self):
        table = self._table("cmap")
        found = {}
        for index in range(self._u16(table + 2)):
            platform, encoding, offset = struct.unpack_from(">HHI", self.data, table + 4 + 8 * index)
            if platform == 0 or (platform == 3 and encoding in (1, 10)):
                found[self._u16(table + offset)] = table + offset
        if 12 in found:
            return self._cmap_groups(found[12])
        if 4 in found:
            return self._cmap_segments(found[4])
        raise FontError("no Unicode character map")

    def _cmap_groups(self, start):
        mapping = {}
        for index in range(self._u32(start + 12)):
            first, last, glyph = struct.unpack_from(">III", self.data, start + 16 + 12 * index)
            if last > 0x10FFFF:
                raise FontError("the character map is damaged")
            mapping.update(zip(range(first, last + 1), range(glyph, glyph + last - first + 1)))
        return mapping

    def _cmap_segments(self, start):
        count = self._u16(start + 6) // 2
        ends = self._u16s(start + 14, count)
        starts = self._u16s(start + 16 + 2 * count, count)
        deltas = self._u16s(start + 16 + 4 * count, count)
        ranges = start + 16 + 6 * count
        offsets = self._u16s(ranges, count)
        mapping = {}
        for index, (first, last, delta, offset) in enumerate(zip(starts, ends, deltas, offsets)):
            for codepoint in range(first, min(last, 0xFFFE) + 1):
                glyph = codepoint
                if offset:
                    glyph = self._u16(ranges + 2 * index + offset + 2 * (codepoint - first))
                if glyph and (glyph + delta) & 0xFFFF:
                    mapping[codepoint] = (glyph + delta) & 0xFFFF
        return mapping

    def _read_gsub(self):
        if "GSUB" not in self.tables:
            return {}, [], []
        table = self.tables["GSUB"]
        scripts_at, features_at, lookups_at = (table + offset for offset in self._u16s(table + 4, 3))
        features = [(tag, self._u16s(start + 4, self._u16(start + 2))) for tag, start in self._records(features_at, features_at)]
        lookups = [lookups_at + offset for offset in self._u16s(lookups_at + 2, self._u16(lookups_at))]
        scripts = {}
        for script, start in self._records(scripts_at, scripts_at):
            scripts[script] = {language: self._system(at) for language, at in self._records(start + 2, start)}
            if self._u16(start):
                scripts[script][None] = self._system(start + self._u16(start))
        return scripts, features, lookups

    def _records(self, start, base):
        for index in range(self._u16(start)):
            tag, offset = struct.unpack_from(">4sH", self.data, start + 2 + 6 * index)
            yield tag.decode("latin-1").strip(), base + offset

    def _system(self, start):
        required, count = self._u16s(start + 2, 2)
        listed = self._u16s(start + 6, count)
        return listed if required == 0xFFFF else (required, *listed)

    def _single_map(self, lookup):
        kind, _, count = self._u16s(lookup, 3)
        mapping = {}
        for offset in self._u16s(lookup + 6, count):
            start, actual = lookup + offset, kind
            if kind == EXTENSION:
                actual = self._u16(start + 2)
                start += self._u32(start + 4)
            if actual != SINGLE:
                continue
            covered = self._coverage(start + self._u16(start + 2))
            if self._u16(start) == 1:
                delta = self._u16(start + 4)
                targets = [(glyph + delta) & 0xFFFF for glyph in covered]
            else:
                targets = self._u16s(start + 6, len(covered))
            for glyph, target in zip(covered, targets):
                mapping.setdefault(glyph, target)
        return mapping

    def _coverage(self, start):
        kind, count = self._u16s(start, 2)
        if kind == 1:
            return self._u16s(start + 4, count)
        glyphs = []
        for index in range(count):
            first, last, _ = self._u16s(start + 4 + 6 * index, 3)
            glyphs.extend(range(first, last + 1))
        return glyphs
