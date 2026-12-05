# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #
#      *     *       *                 *       *       *         *    #
#  *      //   ) )      *        *       //    ) ) //   ) )           #
#        //___/ /  //  ___   *    __ *  //    / / //___/ /     *      #
#   *   / __  (   // //___) ) //   ) ) //    / / / ___ (              #
#      //    ) ) // //       //   / / //    / / //   | |   *      *   #
#     //____/ / // ((____   //   / / //____/ / //    | |              #
# BlenDR - Blender scripts to work with R* RAGE/openFormat file types #
# 2024 - 2027 SpicyBung                                               #
# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.

# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

import os
import struct

from .resource import read_resource


SYSTEM_BASE = 0x50000000
GRAPHICS_BASE = 0x60000000
MAX_TEXTURES = 4096
MAX_TEXTURE_BYTES = 512 * 1024 * 1024


#######################################################
# Read the part of the resource addressed by a pointer.
#######################################################
def read_bytes(resource, pointer, size, label):
    if SYSTEM_BASE <= pointer < GRAPHICS_BASE:
        data = resource['system_data']
        start = pointer - SYSTEM_BASE
    elif GRAPHICS_BASE <= pointer < 0x70000000:
        data = resource['graphics_data']
        start = pointer - GRAPHICS_BASE
    else:
        raise ValueError('{} has an invalid resource pointer 0x{:X}.'.format(label, pointer))
    if size < 0 or start > len(data) or size > len(data) - start:
        raise ValueError('{} extends beyond the resource data.'.format(label))
    return data[start:start + size]


#######################################################
def read_number(resource, pointer, pattern, label):
    return struct.unpack(pattern, read_bytes(resource, pointer, struct.calcsize(pattern), label))[0]


#######################################################
def read_name(resource, pointer):
    if SYSTEM_BASE <= pointer < GRAPHICS_BASE:
        data = resource['system_data']
        start = pointer - SYSTEM_BASE
    elif GRAPHICS_BASE <= pointer < 0x70000000:
        data = resource['graphics_data']
        start = pointer - GRAPHICS_BASE
    else:
        raise ValueError('Texture name has an invalid resource pointer.')
    if start >= len(data):
        raise ValueError('Texture name is outside the resource.')
    end = data.find(b'\0', start, min(start + 1024, len(data)))
    if end < 0:
        raise ValueError('Texture name is not terminated.')
    name = data[start:end].decode('utf-8', errors='replace')
    if not name or any(ord(character) < 32 for character in name):
        raise ValueError('Texture name is empty or contains control characters.')
    return name


#######################################################
# Describe the size of a pixel or a 4 by 4 compressed block.
#######################################################
def format_size(code):
    if 70 <= code <= 72 or 79 <= code <= 81:
        return 8, True
    if 73 <= code <= 78 or 82 <= code <= 84 or 94 <= code <= 99:
        return 16, True
    for first, last, width in ((1, 4, 16), (5, 8, 12), (9, 22, 8),
                               (23, 47, 4), (48, 59, 2), (60, 65, 1),
                               (85, 86, 2), (87, 93, 4), (115, 115, 2)):
        if first <= code <= last:
            return width, False
    raise ValueError('DXGI texture format {} is not supported.'.format(code))


#######################################################
def align(value, boundary):
    return (value + boundary - 1) // boundary * boundary


#######################################################
def next_power(value):
    return 1 << (max(value, 1) - 1).bit_length()


#######################################################
def build_mips(width, height, levels, block_bytes, compressed):
    mips = []
    padded_width = next_power(width) if levels > 1 else width
    padded_height = next_power(height) if levels > 1 else height
    boundary = 16 if block_bytes == 1 else 8
    for index in range(levels):
        level_width = max(width >> index, 1)
        level_height = max(height >> index, 1)
        storage_width = max(padded_width >> index, 1)
        storage_height = max(padded_height >> index, 1)
        if compressed:
            columns = (level_width + 3) // 4
            rows = (level_height + 3) // 4
            storage_width = (storage_width + 3) // 4
            storage_height = (storage_height + 3) // 4
        else:
            columns = level_width
            rows = level_height
        mips.append({
            'width': level_width, 'height': level_height,
            'columns': columns, 'rows': rows,
            'stored_columns': align(storage_width, boundary),
            'stored_rows': align(storage_height, boundary),
        })
    return mips


#######################################################
def read_tight_slices(data, mips, count, block_bytes):
    slices = []
    layout = []
    cursor = 0
    for slice_index in range(count):
        packed = bytearray()
        for level, mip in enumerate(mips):
            length = mip['columns'] * mip['rows'] * block_bytes
            offset = len(packed)
            packed.extend(data[cursor:cursor + length])
            cursor += length
            if slice_index == 0:
                layout.append({'level': level, 'offset': offset, 'size': length,
                               'width': mip['width'], 'height': mip['height']})
        slices.append(bytes(packed))
    return slices, layout


#######################################################
def read_padded_slices(data, mips, count, block_bytes):
    slices = []
    layout = []
    cursor = 0
    for slice_index in range(count):
        packed = bytearray()
        for level, mip in enumerate(mips):
            row_bytes = mip['columns'] * block_bytes
            stored_row_bytes = mip['stored_columns'] * block_bytes
            offset = len(packed)
            for row in range(mip['rows']):
                start = cursor + row * stored_row_bytes
                packed.extend(data[start:start + row_bytes])
            length = len(packed) - offset
            if slice_index == 0:
                layout.append({'level': level, 'offset': offset, 'size': length,
                               'width': mip['width'], 'height': mip['height']})
            cursor += mip['stored_rows'] * stored_row_bytes
        slices.append(bytes(packed))
    return slices, layout


#######################################################
# Keep each mip and slice without changing the texture bytes.
#######################################################
def read_texture(resource, pointer, index=0):
    info = read_bytes(resource, pointer, 0xB0, 'Texture')
    stored_units, stride = struct.unpack_from('<II', info, 8)
    width, height, depth = struct.unpack_from('<HHH', info, 0x18)
    dimension, code = struct.unpack_from('<BB', info, 0x1E)
    levels = max(1, info[0x22])
    name = read_name(resource, struct.unpack_from('<Q', info, 0x28)[0])
    data_pointer = struct.unpack_from('<Q', info, 0x38)[0]
    usage = struct.unpack_from('<I', info, 0x40)[0] & 31
    if not 1 <= width <= 16384 or not 1 <= height <= 16384:
        raise ValueError('{} has invalid dimensions.'.format(name))
    if levels > max(width, height).bit_length():
        raise ValueError('{} has an invalid mip count.'.format(name))
    if dimension > 3:
        raise ValueError('{} has an unknown texture dimension {}.'.format(name, dimension))
    if dimension == 2:
        kind, count = 'CUBE', max(depth, 6)
    elif dimension == 3:
        kind, count = 'VOLUME', max(depth, 1)
    else:
        count = max(depth, 1)
        kind = '2D' if count == 1 else 'ARRAY'
    if count > 2048:
        raise ValueError('{} has too many texture slices.'.format(name))
    block_bytes, compressed = format_size(code)
    if not stride or stored_units > MAX_TEXTURE_BYTES // stride:
        raise ValueError('{} has an invalid stored texture size.'.format(name))
    stored_bytes = stored_units * stride
    mips = build_mips(width, height, levels, block_bytes, compressed)
    tight_slice_size = sum(mip['columns'] * mip['rows'] * block_bytes for mip in mips)
    # Some authored YTD files store complete mip chains without row padding.
    if stored_bytes == tight_slice_size * count and stride in (1, block_bytes):
        data = read_bytes(resource, data_pointer, stored_bytes, name + ' pixels')
        packed, layout = read_tight_slices(data, mips, count, block_bytes)
    else:
        if stride != block_bytes:
            raise ValueError('{} has an unexpected block size.'.format(name))
        reserved = next_power(count) if levels > 1 else count
        expected = sum(mip['stored_columns'] * mip['stored_rows'] for mip in mips) * reserved
        if expected != stored_units and levels == 1:
            mip = mips[0]
            rows = align(mip['rows'], 8)
            per_slice, remainder = divmod(stored_units, reserved)
            if not remainder and per_slice % rows == 0 and per_slice // rows >= mip['columns']:
                mip['stored_rows'] = rows
                mip['stored_columns'] = per_slice // rows
                expected = stored_units
        if expected != stored_units:
            raise ValueError('{} has an invalid stored texture size.'.format(name))
        data = read_bytes(resource, data_pointer, stored_bytes, name + ' pixels')
        packed, layout = read_padded_slices(data, mips, count, block_bytes)
    return {'name': name, 'index': index, 'width': width, 'height': height,
            'depth': count, 'dimension': kind, 'format_code': code,
            'mip_count': levels, 'mips': layout, 'slices': packed,
            'usage': usage, 'system_offset': pointer - SYSTEM_BASE,
            'data_pointer': data_pointer, 'source_path': resource.get('source_path', '')}


#######################################################
def read_dictionary(resource, root=SYSTEM_BASE):
    if resource.get('version') != 2:
        raise ValueError('This YTD resource is not an RDR2 version 2 texture dictionary.')
    pointer = read_number(resource, root + 0x30, '<Q', 'Texture list pointer')
    count = read_number(resource, root + 0x38, '<H', 'Texture count')
    if count > MAX_TEXTURES:
        raise ValueError('Texture dictionary has too many entries.')
    if count:
        read_bytes(resource, pointer, count * 8, 'Texture list')
    textures, errors = [], []
    for index in range(count):
        try:
            address = read_number(resource, pointer + index * 8, '<Q', 'Texture pointer')
            textures.append(read_texture(resource, address, index))
        except (ValueError, struct.error) as error:
            errors.append('Texture {}: {}'.format(index, error))
    return textures, errors


#######################################################
def read_texture_file(filepath):
    return read_dictionary(read_resource(os.fspath(filepath)))


#######################################################
# Build a DDS header for one imported slice.
#######################################################
def make_dds(texture, slice_index=0):
    slices = texture['slices']
    if not 0 <= slice_index < len(slices):
        raise ValueError('Texture slice is out of range.')
    code = texture['format_code']
    block_bytes, compressed = format_size(code)
    width, height = texture['width'], texture['height']
    levels = texture['mip_count']
    header = bytearray(124)
    flags = 0x1007 | 0x20000 | (0x80000 if compressed else 0x8)
    pitch = ((width + 3) // 4) * ((height + 3) // 4) * block_bytes if compressed else width * block_bytes
    struct.pack_into('<7I', header, 0, 124, flags, height, width, pitch, 0, levels)
    struct.pack_into('<I', header, 72, 32)
    fourcc = {71: b'DXT1', 74: b'DXT3', 77: b'DXT5', 80: b'ATI1', 83: b'ATI2'}
    masks = {28: (32, 0xFF, 0xFF00, 0xFF0000, 0xFF000000),
             85: (16, 0xF800, 0x7E0, 0x1F, 0),
             86: (16, 0x7C00, 0x3E0, 0x1F, 0x8000),
             87: (32, 0xFF0000, 0xFF00, 0xFF, 0xFF000000),
             88: (32, 0xFF0000, 0xFF00, 0xFF, 0)}
    extra = b''
    if code in fourcc:
        struct.pack_into('<I4s', header, 76, 4, fourcc[code])
    elif code in masks:
        bits, red, green, blue, alpha = masks[code]
        struct.pack_into('<II5I', header, 76, 0x40 | (1 if alpha else 0), 0,
                         bits, red, green, blue, alpha)
    elif code in (61, 65):
        struct.pack_into('<II5I', header, 76, 0x20000 if code == 61 else 2, 0,
                         8, 0xFF if code == 61 else 0, 0, 0, 0xFF if code == 65 else 0)
    else:
        struct.pack_into('<I4s', header, 76, 4, b'DX10')
        extra = struct.pack('<5I', code, 3, 0, 1, 0)
    struct.pack_into('<I', header, 104, 0x1000 | (0x400008 if levels > 1 else 0))
    return b'DDS ' + bytes(header) + extra + slices[slice_index]
