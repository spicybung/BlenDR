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


LIGHT_SIZE = 0x6C
LIGHT_VTABLE = 0x0069514C
LIGHT_FLOAT_FIELDS = ('f28', 'f2c', 'f30', 'distance', 'range', 'corona_size', 'hotspot', 'falloff')


#######################################################
def read_light(data, offset=0):
    rh.read_bytes(data, offset, LIGHT_SIZE, 'Drawable light')
    result = {
        'vtable': struct.unpack_from('<I', data, offset)[0],
        'position': struct.unpack_from('<3f', data, offset + 4),
        'direction': struct.unpack_from('<3f', data, offset + 0x10),
        'origin': struct.unpack_from('<3f', data, offset + 0x1C),
        'color': tuple(data[offset + 0x28:offset + 0x2C]),
        'flags': struct.unpack_from('<I', data, offset + 0x4C)[0],
        'corona_hash': struct.unpack_from('<I', data, offset + 0x50)[0],
        'luminescence_hash': struct.unpack_from('<I', data, offset + 0x54)[0],
        'type_flags': int.from_bytes(data[offset + 0x58:offset + 0x5B], 'little'),
        'type': data[offset + 0x5B],
        'corona_power': struct.unpack_from('<f', data, offset + 0x5C)[0],
        'draw_distance_div4': struct.unpack_from('<f', data, offset + 0x60)[0],
        'f60': struct.unpack_from('<f', data, offset + 0x64)[0],
        'bone_id': struct.unpack_from('<H', data, offset + 0x68)[0],
        'f66': struct.unpack_from('<H', data, offset + 0x6A)[0],
    }
    for index, name in enumerate(LIGHT_FLOAT_FIELDS):
        result[name] = struct.unpack_from('<f', data, offset + 0x2C + index * 4)[0]
    values = result['position'] + result['direction'] + result['origin']
    values += tuple(result[name] for name in LIGHT_FLOAT_FIELDS)
    values += (result['corona_power'], result['draw_distance_div4'], result['f60'])
    if not all(math.isfinite(value) for value in values):
        raise ValueError('A drawable light contains a non-finite value.')
    return result


#######################################################
def read_lights(resource, drawable_offset):
    system = resource['system_data']
    rh.read_bytes(system, drawable_offset + 0x80, 8, 'Drawable light collection')
    pointer, count, capacity = struct.unpack_from('<IHH', system, drawable_offset + 0x80)
    if count > capacity:
        raise ValueError('The drawable light count exceeds its capacity.')
    if not count:
        return []
    if pointer >> 28 != 5:
        raise ValueError('The drawable light collection does not point into system memory.')
    offset = pointer - rh.SYSTEM_BASE
    rh.read_bytes(system, offset, count * LIGHT_SIZE, 'Drawable lights')
    return [read_light(system, offset + index * LIGHT_SIZE) for index in range(count)]


#######################################################
def write_light(light):
    values = (light['vtable'],) + tuple(light['position']) + tuple(light['direction']) + tuple(light['origin'])
    data = bytearray(struct.pack('<I9f', *values))
    data.extend(bytes(light['color']))
    data.extend(struct.pack('<8f', *(light[name] for name in LIGHT_FLOAT_FIELDS)))
    data.extend(struct.pack('<III', light['flags'], light['corona_hash'], light['luminescence_hash']))
    data.extend(int(light['type_flags']).to_bytes(3, 'little'))
    data.append(light['type'])
    data.extend(struct.pack('<3fHH', light['corona_power'], light['draw_distance_div4'], light['f60'],
                            light['bone_id'], light['f66']))
    if len(data) != LIGHT_SIZE:
        raise ValueError('The drawable light has an invalid size.')
    return bytes(data)
