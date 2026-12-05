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

import struct

from .ide import get_name_hash
from .resource import GRAPHICS_BASE, RESOURCE_LIMIT
from .resource import read_bytes, read_resource, read_resource_bytes
from .resource import read_system_offset, read_u16, read_u32


TEXTURE_LIMIT = 16384
TEXTURE_FORMATS = {
    0x31545844: {'name': 'DXT1', 'block_size': 8},
    0x33545844: {'name': 'DXT3', 'block_size': 16},
    0x35545844: {'name': 'DXT5', 'block_size': 16},
    21: {'name': 'A8R8G8B8', 'block_size': 0, 'bytes_per_pixel': 4,
         'dds': (0x41, 32, 0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000)},
    22: {'name': 'X8R8G8B8', 'block_size': 0, 'bytes_per_pixel': 4,
         'dds': (0x40, 32, 0x00FF0000, 0x0000FF00, 0x000000FF, 0)},
    25: {'name': 'A1R5G5B5', 'block_size': 0, 'bytes_per_pixel': 2,
         'dds': (0x41, 16, 0x7C00, 0x03E0, 0x001F, 0x8000)},
    28: {'name': 'A8', 'block_size': 0, 'bytes_per_pixel': 1,
         'dds': (0x02, 8, 0, 0, 0, 0xFF)},
    32: {'name': 'A8B8G8R8', 'block_size': 0, 'bytes_per_pixel': 4,
         'dds': (0x41, 32, 0x000000FF, 0x0000FF00, 0x00FF0000, 0xFF000000)},
    50: {'name': 'L8', 'block_size': 0, 'bytes_per_pixel': 1,
         'dds': (0x20000, 8, 0xFF, 0, 0, 0)},
}


#######################################################

def get_texture_name(source_name):
    name = source_name.replace('\\', '/').rsplit('/', 1)[-1]
    if name.lower().endswith('.dds'):
        name = name[:-4]
    if not name or name in ('.', '..'):
        raise ValueError('The texture name is empty.')
    return name


#######################################################
def read_texture_name(system, field):
    offset = read_system_offset(system, field, label='Texture name')
    end = system.find(b'\0', offset, min(len(system), offset + 1024))
    if end < 0:
        raise ValueError('The texture name is cut short or exceeds 1023 bytes.')
    try:
        name = system[offset:end].decode('ascii')
    except UnicodeDecodeError as error:
        raise ValueError('The texture name is not ASCII.') from error
    if not name or any(ord(character) < 32 or ord(character) == 127 for character in name):
        raise ValueError('The texture name contains empty or control text.')
    return name


#######################################################
def get_texture_mips(width, height, mip_count, format_code):
    if format_code not in TEXTURE_FORMATS:
        raise ValueError(f'Texture format 0x{format_code:08X} is not supported yet.')
    if not isinstance(width, int) or not isinstance(height, int):
        raise ValueError('The texture dimensions must be whole numbers.')
    if not 1 <= width <= TEXTURE_LIMIT or not 1 <= height <= TEXTURE_LIMIT:
        raise ValueError(f'The texture dimensions must be between 1 and {TEXTURE_LIMIT}.')
    if not isinstance(mip_count, int) or not 1 <= mip_count <= max(width, height).bit_length():
        raise ValueError('The mip count does not fit the texture dimensions.')

    # DXT uses blocks; the other formats use bytes per pixel
    block_size = TEXTURE_FORMATS[format_code]['block_size']
    mips = []
    data_offset = 0
    for level in range(mip_count):
        if block_size:
            row_pitch = max(1, (width + 3) // 4) * block_size
            byte_size = row_pitch * max(1, (height + 3) // 4)
        else:
            row_pitch = width * TEXTURE_FORMATS[format_code]['bytes_per_pixel']
            byte_size = row_pitch * height
        if byte_size > RESOURCE_LIMIT - data_offset:
            raise ValueError('The texture mip data exceeds the resource size limit.')
        mips.append({
            'level': level,
            'width': width,
            'height': height,
            'offset': data_offset,
            'row_pitch': row_pitch,
            'size': byte_size,
        })
        data_offset += byte_size
        # Each mip gets smaller, but neither dimension can drop below one
        width = max(1, width // 2)
        height = max(1, height // 2)
    return mips


#######################################################
def read_texture(resource, offset, index=0, name_hash=None, max_size=RESOURCE_LIMIT):
    if not isinstance(max_size, int) or max_size < 0:
        raise ValueError('The texture byte limit must be a whole number of zero or more.')
    system = resource['system_data']
    graphics = resource['graphics_data']
    read_bytes(system, offset, 0x20, 'Texture object')
    # Type 2 only names an external texture - there aren't any pixels here
    object_type = read_u16(system, offset + 8, 'Texture object type')
    if object_type == 2:
        raise ValueError('This texture only names an external image; it contains no pixels.')
    if object_type != 0:
        raise ValueError(f'Texture object type {object_type} is not supported yet.')
    read_bytes(system, offset, 0x50, 'Texture object')

    source_name = read_texture_name(system, offset + 0x14)
    name = get_texture_name(source_name)
    calculated_hash = get_name_hash(name)
    if name_hash is not None and name_hash != calculated_hash:
        raise ValueError(f'The dictionary hash disagrees with texture {name!r}.')
    name_hash = calculated_hash
    width = read_u16(system, offset + 0x1C, 'Texture width')
    height = read_u16(system, offset + 0x1E, 'Texture height')
    format_code = read_u32(system, offset + 0x20, 'Texture format')
    stride = read_u16(system, offset + 0x24, 'Texture stride')
    texture_type = system[offset + 0x26]
    mip_count = system[offset + 0x27]
    if texture_type != 0:
        raise ValueError(f'Texture kind {texture_type} is not supported; only checked 2D textures are read.')
    mips = get_texture_mips(width, height, mip_count, format_code)
    block_size = TEXTURE_FORMATS[format_code]['block_size']
    expected_stride = mips[0]['row_pitch'] // 4 if block_size else mips[0]['row_pitch']
    if stride != expected_stride:
        raise ValueError(f'Texture {name!r} has an unsupported row stride: {stride}.')

    # Texture pixels sit in graphics memory; the header is in system memory
    data_pointer = read_u32(system, offset + 0x48, 'Texture pixel pointer')
    if data_pointer >> 28 != 6:
        raise ValueError(f'Texture {name!r} does not point into graphics memory.')
    data_offset = data_pointer - GRAPHICS_BASE
    data_size = mips[-1]['offset'] + mips[-1]['size']
    if data_size > max_size:
        raise ValueError('The texture pixels exceed the remaining byte limit.')
    data = read_bytes(graphics, data_offset, data_size, f'Texture {name!r} pixels')
    return {
        'index': index,
        'name': name,
        'source_name': source_name,
        'name_hash': name_hash,
        'hash_hex': f'{name_hash:08X}',
        'source_path': resource.get('source_path', ''),
        'source_offset': resource.get('source_offset', 0),
        'width': width,
        'height': height,
        'mip_count': mip_count,
        'format': TEXTURE_FORMATS[format_code]['name'],
        'format_code': format_code,
        'stride': stride,
        'texture_type': texture_type,
        'system_offset': offset,
        'data_pointer': data_pointer,
        'data_offset': data_offset,
        'data_size': data_size,
        'mips': mips,
        'data': bytes(data),
    }


#######################################################
def read_texture_dictionary(resource, allow_partial=False):
    if resource['version'] != 8:
        raise ValueError('An IV WTD texture dictionary needs resource version 8.')
    system = resource['system_data']
    read_bytes(system, 0, 0x20, 'Texture dictionary')
    # Read texture dictionary counts and capacities
    hash_count = read_u16(system, 0x14, 'Texture hash count')
    hash_capacity = read_u16(system, 0x16, 'Texture hash capacity')
    texture_count = read_u16(system, 0x1C, 'Texture count')
    texture_capacity = read_u16(system, 0x1E, 'Texture capacity')
    if hash_count != texture_count:
        raise ValueError('The texture dictionary hash and texture counts disagree.')
    if hash_count > hash_capacity or texture_count > texture_capacity:
        raise ValueError('A texture dictionary count exceeds its stored capacity.')

    textures = []
    warnings = []
    errors = []
    hashes = set()
    remaining_size = RESOURCE_LIMIT
    if texture_count:
        hash_offset = read_system_offset(system, 0x10, hash_count * 4, label='Texture hashes')
        pointer_offset = read_system_offset(system, 0x18, texture_count * 4, label='Texture pointers')
        # Match each texture pointer to its hash by index
        for index in range(texture_count):
            try:
                name_hash = read_u32(system, hash_offset + index * 4, 'Texture hash')
                texture_offset = read_system_offset(system, pointer_offset + index * 4, 0x20, label='Texture pointer')
                texture = read_texture(resource, texture_offset, index=index, name_hash=name_hash,
                                       max_size=remaining_size)
            except ValueError as error:
                if not allow_partial:
                    raise
                errors.append({'index': index, 'error': str(error)})
                continue
            remaining_size -= texture['data_size']
            if name_hash in hashes:
                warnings.append(f'More than one texture has hash {name_hash:08X}; keep these entries separate.')
            hashes.add(name_hash)
            textures.append(texture)

    # The gap after a texture belongs to the resource, not the DDS image.
    spans = sorted((item['data_offset'], item['data_offset'] + item['data_size']) for item in textures)
    previous = None
    for span in spans:
        if previous is not None and span[0] < previous[1] and span != previous:
            raise ValueError('Two texture pixel ranges partially overlap.')
        previous = span

    return {
        'source_path': resource.get('source_path', ''),
        'source_offset': resource.get('source_offset', 0),
        'texture_count': texture_count,
        'textures': textures,
        'resource': resource,
        'warnings': warnings,
        'errors': errors,
    }


#######################################################
def read_wtd(filepath, max_size=RESOURCE_LIMIT, allow_partial=False):
    return read_texture_dictionary(read_resource(filepath, max_size=max_size), allow_partial=allow_partial)


#######################################################
def read_wtd_bytes(data, name='', max_size=RESOURCE_LIMIT, allow_partial=False):
    resource = read_resource_bytes(data, source_name=name, max_size=max_size)
    return read_texture_dictionary(resource, allow_partial=allow_partial)


#######################################################

def make_dds(texture):
    width = texture['width']
    height = texture['height']
    mip_count = texture['mip_count']
    format_code = texture['format_code']
    mips = get_texture_mips(width, height, mip_count, format_code)
    data = texture['data']
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError('The DDS writer needs texture pixel bytes.')
    expected_size = mips[-1]['offset'] + mips[-1]['size']
    if len(data) != expected_size:
        raise ValueError('The DDS pixel length does not match its dimensions and mip count.')

    flags = 0x1007
    caps = 0x1000
    if mip_count > 1:
        flags |= 0x20000
        caps |= 0x400008
    if TEXTURE_FORMATS[format_code]['block_size']:
        flags |= 0x80000
        pitch_or_size = mips[0]['size']
        pixel_format = [32, 4, format_code, 0, 0, 0, 0, 0]
    else:
        flags |= 8
        pitch_or_size = mips[0]['row_pitch']
        pixel_flags, bit_count, red, green, blue, alpha = TEXTURE_FORMATS[format_code]['dds']
        pixel_format = [32, pixel_flags, 0, bit_count, red, green, blue, alpha]

    fields = [124, flags, height, width, pitch_or_size, 0, mip_count]
    fields.extend([0] * 11)
    fields.extend(pixel_format)
    fields.extend([caps, 0, 0, 0, 0])
    return b'DDS ' + struct.pack('<31I', *fields) + bytes(data)
