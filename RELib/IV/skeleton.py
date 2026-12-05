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

import math
import struct

from . import resource as rh


#######################################################

def read_bone_name(system, offset):
    name_offset = rh.read_system_offset(system, offset, 1, label='Bone name')
    end = system.find(b'\0', name_offset, min(len(system), name_offset + 1024))
    if end < 0:
        raise ValueError('The IV bone name is not terminated.')
    try:
        name = system[name_offset:end].decode('utf-8')
    except UnicodeDecodeError as error:
        raise ValueError('The IV bone name is not valid UTF-8.') from error
    if not name or any(ord(character) < 32 for character in name):
        raise ValueError('The IV bone name is empty or contains control characters.')
    return name


#######################################################

def read_skeleton(resource, offset):
    system = resource['system_data']
    rh.read_bytes(system, offset, 0x40, 'Skeleton header')
    count = rh.read_u16(system, offset + 0x14, 'Bone count')
    if not 0 < count <= 1024:
        raise ValueError('The IV skeleton has an invalid bone count.')
    base = rh.read_system_offset(system, offset, count * 0xE0, label='Bone array')
    bones = []
    names = set()
    indices = set()

    # Bone links address entries in the same array, not palette slots.
    for array_index in range(count):
        bone_offset = base + array_index * 0xE0
        name = read_bone_name(system, bone_offset)
        index, bone_id, mirror = struct.unpack_from('<HHH', system, bone_offset + 0x14)
        if name in names or index in indices:
            raise ValueError('The IV skeleton has duplicate bone names or indices.')
        names.add(name)
        indices.add(index)

        parent_pointer = rh.read_u32(system, bone_offset + 0x10)
        parent_index = None
        if parent_pointer:
            if parent_pointer >> 28 != 5:
                raise ValueError('The IV parent bone points outside system memory.')
            displacement = parent_pointer - rh.SYSTEM_BASE - base
            if displacement < 0 or displacement % 0xE0 or displacement // 0xE0 >= count:
                raise ValueError('The IV parent bone is outside the bone array.')
            parent_index = displacement // 0xE0
            if parent_index == array_index:
                raise ValueError('An IV bone cannot parent itself.')

        local_offset = struct.unpack_from('<3f', system, bone_offset + 0x20)
        rotation_euler = struct.unpack_from('<3f', system, bone_offset + 0x30)
        rotation_quaternion = struct.unpack_from('<4f', system, bone_offset + 0x40)
        scale = struct.unpack_from('<3f', system, bone_offset + 0x50)
        world_offset = struct.unpack_from('<3f', system, bone_offset + 0x60)
        extra_fields = {name: struct.unpack_from('<3f', system, bone_offset + field_offset)
                        for name, field_offset in (('orient', 0x70), ('sorient', 0x80),
                                                   ('transmin', 0x90), ('transmax', 0xA0),
                                                   ('rotmin', 0xB0), ('rotmax', 0xC0))}
        if not all(math.isfinite(value) for value in local_offset + rotation_euler + rotation_quaternion + scale + world_offset):
            raise ValueError('The IV skeleton has a non-finite bone transform.')
        bones.append({
            'array_index': array_index,
            'index': index,
            'id': bone_id,
            'mirror': mirror,
            'name': name,
            'parent_array_index': parent_index,
            'flags': rh.read_u32(system, bone_offset + 4),
            'flag_counts': tuple(system[bone_offset + 0x1A:bone_offset + 0x1D]),
            'local_offset': local_offset,
            'rotation_euler': rotation_euler,
            'rotation_quaternion': rotation_quaternion,
            'scale': scale,
            'world_offset': world_offset,
            'extra_fields': extra_fields,
            'source_offset': bone_offset,
        })

    # A broken parent chain must not create an armature with a cycle.
    for bone in bones:
        visited = set()
        current = bone['array_index']
        while current is not None:
            if current in visited:
                raise ValueError('The IV skeleton has a circular parent chain.')
            visited.add(current)
            current = bones[current]['parent_array_index']

    return {
        'source_offset': offset,
        'bone_array_offset': base,
        'flags': rh.read_u32(system, offset + 0x1C),
        'hierarchy_value': rh.read_u32(system, offset + 0x28),
        'signature': rh.read_u32(system, offset + 0x2C),
        'lock_counts': struct.unpack_from('<3H', system, offset + 0x16),
        'bones': bones,
    }
