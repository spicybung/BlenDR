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

from . import binary as rh
from .resource import read_resource


TEXTURE_HEADER_SIZE = 0x40
TEXTURE_LIMIT = 16384


#######################################################

def get_name_hash(name):
    value = 0
    for character in name.lower().encode('ascii'):
        value = (value + character) & 0xFFFFFFFF
        value = (value + (value << 10)) & 0xFFFFFFFF
        value ^= value >> 6
    value = (value + (value << 3)) & 0xFFFFFFFF
    value ^= value >> 11
    return (value + (value << 15)) & 0xFFFFFFFF


#######################################################
def check_texture_header(data):
    if len(data) < TEXTURE_HEADER_SIZE:
        return False
    page_pointer = rh.read_u64(data, 8)
    if not rh.SYSTEM_BASE <= page_pointer < rh.SYSTEM_BASE + rh.MEMORY_RANGE:
        return False

    hash_count = rh.read_u16(data, 0x28)
    hash_capacity = rh.read_u16(data, 0x2A)
    texture_count = rh.read_u16(data, 0x38)
    texture_capacity = rh.read_u16(data, 0x3A)
    if hash_count != texture_count or texture_count > TEXTURE_LIMIT:
        return False
    if hash_count > hash_capacity or texture_count > texture_capacity:
        return False

    for field in (0x20, 0x30):
        pointer = rh.read_u64(data, field)
        if texture_count == 0 and pointer == 0:
            continue
        if not rh.SYSTEM_BASE <= pointer < rh.SYSTEM_BASE + rh.MEMORY_RANGE:
            return False
    return True


#######################################################
def read_texture(system, graphics, offset, stored_hash, index):
    rh.check_range(system, offset, 0x70, "Texture header")
    name_object = rh.read_system_offset(
        system, offset + 0x30, 9, label="Texture name"
    )
    name_offset = name_object + 8
    name = rh.read_string(system, name_offset, maximum=512)
    if any(ord(character) > 126 for character in name):
        raise ValueError("This texture name uses characters we have not confirmed yet.")
    # // The hash array and texture pointer array use the same index
    if get_name_hash(name) != stored_hash:
        raise ValueError(f"The stored hash does not match texture {name}.")

    units = rh.read_u32(system, offset + 8, "Texture data count")
    unit_size = rh.read_u16(system, offset + 12, "Texture data size") & 0x0FFF
    byte_size = units * unit_size
    if byte_size == 0:
        raise ValueError(f"Texture {name} has no graphics data.")
    graphics_offset = rh.read_graphics_offset(
        system, graphics, offset + 0x18, byte_size, "Texture graphics data"
    )
    width, height, depth = rh.read_values(
        system, offset + 0x38, '<HHH', "Texture dimensions"
    )
    if min(width, height, depth) == 0:
        raise ValueError(f"Texture {name} has an empty dimension.")

    # // Keep the graphics bytes intact; their image layout is not decoded yet
    return {
        'index': index,
        'name': name,
        'hash': stored_hash,
        'hash_hex': f'{stored_hash:08x}',
        'system_offset': offset,
        'name_offset': name_offset,
        'graphics_offset': graphics_offset,
        'units': units,
        'unit_size': unit_size,
        'byte_size': byte_size,
        'width': width,
        'height': height,
        'depth': depth,
        'format_byte': rh.read_u8(system, offset + 0x3F),
        'layout_byte': rh.read_u8(system, offset + 0x40),
        'mip_count_byte': rh.read_u8(system, offset + 0x42),
        'header_hex': rh.read_bytes(system, offset, 0x70).hex(),
    }


#######################################################
def read_texture_dictionary(resource):
    system = resource['system_data']
    graphics = resource['graphics_data']
    if not check_texture_header(system):
        raise ValueError("This resource does not have the confirmed VI texture dictionary layout.")

    texture_count = rh.read_u16(system, 0x38)
    textures = []
    if texture_count:
        hash_offset = rh.read_system_offset(
            system, 0x20, texture_count * 4, label="Texture hashes"
        )
        texture_list = rh.read_system_offset(
            system, 0x30, texture_count * 8, label="Texture list"
        )
        for index in range(texture_count):
            texture_offset = rh.read_system_offset(
                system, texture_list + index * 8, 0x70, label="Texture"
            )
            stored_hash = rh.read_u32(system, hash_offset + index * 4)
            textures.append(read_texture(system, graphics, texture_offset, stored_hash, index))

    return {
        'source_path': resource['source_path'],
        'source_offset': resource['source_offset'],
        'source_end': resource['source_end'],
        'texture_count': texture_count,
        'textures': textures,
        'resource': resource,
        'warnings': [
            "Texture names and original graphics bytes are available; image layout is not decoded yet."
        ],
    }


#######################################################
def read_ztd(filepath, graphics_path='', offset=0):
    resource = read_resource(filepath, graphics_path=graphics_path, offset=offset)
    return read_texture_dictionary(resource)
