"""Verify the shared 3001 delta against private factory and upstream v5 inputs."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct

ROOT = Path(__file__).resolve().parents[1]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sections(data):
    if data[:6] != b'\x7fELF\x02\x01' or struct.unpack_from('<H', data, 18)[0] != 183:
        raise ValueError('Expected little-endian AArch64 ELF64')
    start = struct.unpack_from('<Q', data, 40)[0]
    size, count, names = struct.unpack_from('<HHH', data, 58)
    rows = [struct.unpack_from('<IIQQQQIIQQ', data, start + i * size) for i in range(count)]
    table = rows[names]
    strings = data[table[4]:table[4] + table[5]]
    return {strings[row[0]:strings.index(b'\0', row[0])].decode(): row for row in rows}


def verify(factory, reference):
    for directory in (factory, reference):
        if directory.resolve().is_relative_to(ROOT):
            raise ValueError('Full executable inputs must stay outside the repository')
    compatibility = json.loads((ROOT / 'compatibility.json').read_text())
    upstream = json.loads((ROOT / 'manifest.json').read_text())
    results = []
    for item in compatibility['artifacts']:
        name = item['name']
        original = (factory / name).read_bytes()
        old = (reference / name).read_bytes()
        old_metadata = next(a for a in upstream['artifacts'] if a['name'] == name)
        if digest(original) != item['original_sha256'] or digest(old) != old_metadata['modified_sha256']:
            raise ValueError('Factory/reference hash differs: ' + name)
        candidate = bytearray(original)
        payload = ROOT / 'payload' / name / 'factory'
        changed = 0
        for row in (payload / 'ranges.tsv').read_text().splitlines():
            offset, length, filename = row.split()
            offset, length = int(offset), int(length)
            chunk = (payload / filename).read_bytes()
            if len(chunk) != length:
                raise ValueError('Chunk length differs')
            candidate[offset:offset + length] = chunk
            changed += length
        if len(candidate) != item['modified_size'] or digest(candidate) != item['modified_sha256'] or changed != 57:
            raise ValueError('Reconstructed candidate differs: ' + name)
        layout = sections(candidate)
        if layout != sections(old):
            raise ValueError('ELF section layout differs: ' + name)
        for section, info in layout.items():
            if info[1] == 8:  # SHT_NOBITS has no file bytes.
                continue
            offset, length = info[4:6]
            left, right = bytes(candidate[offset:offset + length]), old[offset:offset + length]
            if section in ('.note.gnu.build-id', '.gnu_debuglink'):
                continue
            if section == '.rodata':
                pattern = rb'EVENT_[0-9]{4}\.[0-9]{2}_[0-9]{6}'
                left, right = re.sub(pattern, b'EVENT_BUILD_METADATA', left), re.sub(pattern, b'EVENT_BUILD_METADATA', right)
            if left != right:
                raise ValueError('Non-build-metadata section differs: ' + section)
        text = layout['.text']
        if digest(candidate[text[4]:text[4] + text[5]]) != compatibility['verification']['patched_text_sha256']:
            raise ValueError('Patched text digest differs')
        results.append({'name': name, 'changed_bytes': changed, 'executable_sections_equal': True,
                        'only_build_metadata_differs': True, 'output_sha256': digest(candidate)})
    return {'result': 'PASS', 'system_version': compatibility['system_version'], 'artifacts': results}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--factory-dir', type=Path, required=True)
    parser.add_argument('--reference-v5-dir', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.factory_dir, args.reference_v5_dir), indent=2))
