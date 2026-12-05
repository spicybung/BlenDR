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

import bpy
from mathutils import Quaternion, Vector

from ...RELib.IV.effects import LIGHT_FLOAT_FIELDS, LIGHT_VTABLE, write_light


LIGHT_DEFAULTS = {
    'f28': -1.0,
    'f2c': -1.0,
    'f30': -1.0,
    'distance': 0.0,
    'range': 0.0,
    'corona_size': 0.0,
    'hotspot': 0.0,
    'falloff': 0.0,
    'flags': 64,
    'corona_hash': 0xBE35467D - 0x100000000,
    'luminescence_hash': 0,
    'type_flags': 0,
    'corona_power': 1.0,
    'draw_distance_div4': -1.0,
    'f60': -1.0,
    'bone_id': 0,
    'f66': 0,
    'alpha': 0,
    'vtable': LIGHT_VTABLE,
}


#######################################################
def mark_light(obj):
    if obj.type != 'LIGHT' or obj.data.type not in {'POINT', 'SPOT'}:
        raise ValueError('Choose a point or spot light.')
    obj['blendr_iv_light'] = True
    for name, default in LIGHT_DEFAULTS.items():
        key = 'blendr_iv_light_' + name
        if key not in obj:
            obj[key] = default


#######################################################
def create_light(collection, name, light, created):
    light_type = 'SPOT' if light['type'] == 2 else 'POINT'
    data = bpy.data.lights.new(name=name, type=light_type)
    created.setdefault('lights', []).append(data)
    obj = bpy.data.objects.new(name=name, object_data=data)
    created['objects'].append(obj)
    collection.objects.link(obj)
    mark_light(obj)
    obj.location = light['position']
    direction = Vector(light['direction'])
    if direction.length_squared > 1e-20:
        obj.rotation_mode = 'QUATERNION'
        obj.rotation_quaternion = direction.to_track_quat('-Z', 'Y')
    obj['blendr_iv_light_source_direction'] = list(light['direction'])
    obj['blendr_iv_light_source_origin'] = list(light['origin'])
    obj['blendr_iv_light_source_rotation'] = list(obj.rotation_quaternion)
    obj['blendr_iv_light_source_type'] = int(light['type'])
    data.color = tuple(value / 255.0 for value in light['color'][:3])
    obj['blendr_iv_light_alpha'] = int(light['color'][3])
    for name in LIGHT_DEFAULTS:
        if name in light:
            value = light[name]
            if name in ('flags', 'corona_hash', 'luminescence_hash', 'vtable') and value > 0x7FFFFFFF:
                value -= 0x100000000
            obj['blendr_iv_light_' + name] = value
    return obj


#######################################################
def light_record(obj, reference_matrix=None):
    if obj.type != 'LIGHT' or obj.data.type not in {'POINT', 'SPOT'}:
        raise ValueError(f'{obj.name} must be a point or spot light.')
    matrix = obj.matrix_world
    if reference_matrix is not None:
        matrix = reference_matrix @ matrix
    rotation = matrix.to_quaternion()
    source_rotation = obj.get('blendr_iv_light_source_rotation')
    if source_rotation is not None:
        original = Quaternion(source_rotation)
        change = rotation @ original.inverted()
        direction = change @ Vector(obj['blendr_iv_light_source_direction'])
        origin = change @ Vector(obj['blendr_iv_light_source_origin'])
    else:
        direction = rotation @ Vector((0.0, 0.0, -1.0))
        origin = rotation @ Vector((0.0, 1.0, 0.0))
    light = {name: obj.get('blendr_iv_light_' + name, value) for name, value in LIGHT_DEFAULTS.items()}
    light['position'] = tuple(matrix.translation)
    light['direction'] = tuple(direction)
    light['origin'] = tuple(origin)
    light['color'] = tuple(max(0, min(255, round(channel * 255.0))) for channel in obj.data.color) + (int(light['alpha']),)
    light_type = 2 if obj.data.type == 'SPOT' else 1
    source_type = int(obj.get('blendr_iv_light_source_type', light_type))
    if source_type not in (1, 2) and obj.data.type == 'POINT':
        light_type = source_type
    light['type'] = light_type
    for name in LIGHT_FLOAT_FIELDS + ('corona_power', 'draw_distance_div4', 'f60'):
        light[name] = float(light[name])
        if not math.isfinite(light[name]):
            raise ValueError(f'{obj.name} has an invalid light {name}.')
    for name, maximum in (('vtable', 0xFFFFFFFF), ('flags', 0xFFFFFFFF), ('corona_hash', 0xFFFFFFFF),
                          ('luminescence_hash', 0xFFFFFFFF), ('type_flags', 0xFFFFFF),
                          ('bone_id', 0xFFFF), ('f66', 0xFFFF), ('alpha', 0xFF), ('type', 0xFF)):
        value = int(light[name])
        if maximum == 0xFFFFFFFF and -0x80000000 <= value < 0:
            value += 0x100000000
        if not 0 <= value <= maximum:
            raise ValueError(f'{obj.name} has an out-of-range light {name}.')
        light[name] = value
    return write_light(light)


#######################################################
def collect_lights(objects, reference_matrix=None):
    objects = [obj for obj in objects if obj.type == 'LIGHT' and obj.get('blendr_iv_light')]
    if len(objects) > 0xFFFF:
        raise ValueError('A drawable cannot contain more than 65535 lights.')
    return [light_record(obj, reference_matrix) for obj in objects]
