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


EFFECT_NAMES = {
    0: 'Light', 1: 'Particle', 2: 'Explosion', 10: 'Escalator',
    12: 'Procedural Object', 13: 'Script', 14: 'Ladder', 15: 'Audio',
    17: 'Pedestrian Spawn', 18: 'Light Shaft', 19: 'Scroll Bar',
    21: 'Swayable', 22: 'Buoyancy', 23: 'Walk Signal',
}

# Names are only assigned where the corresponding record layout is known.
EFFECT_FIELDS = {
    1: ('effect_name', 'col_n', 'flags', 'scale', 'draw_distance',
        'collision_point', 'red', 'green', 'blue'),
    2: ('flags', 'explosion_type', 'col_n', 'collision_point'),
    10: tuple('unknown_{}'.format(number) for number in range(1, 10)) + ('flag',),
    12: ('unknown_1', 'unknown_2', 'object_hash', 'unknown_3', 'unknown_4',
         'unknown_5', 'unknown_6', 'unknown_7', 'unknown_8', 'unknown_9', 'unknown_10'),
    13: ('script_name', 'has_target', 'target_x', 'target_y', 'target_z', 'target_angle'),
    14: ('start_x', 'start_y', 'start_z', 'unknown_4', 'unknown_5', 'end_z',
         'direction_x', 'direction_y', 'direction_z', 'flag'),
    15: ('audio_hash',),
    17: ('scenario_hash', 'pedestrian_hash', 'unknown_1', 'unknown_2'),
    18: tuple('vertex_{}_{}'.format(vertex, axis) for vertex in range(1, 5)
              for axis in ('x', 'y', 'z')) + ('shaft_type', 'unknown_1', 'unknown_2'),
    21: ('unknown_1', 'unknown_2', 'unknown_3', 'unknown_4', 'unknown_5'),
}

EFFECT_COUNTS = {
    1: (9,), 2: (4,), 10: (10,), 12: (11,), 13: (2, 6),
    14: (10,), 15: (1,), 17: (4,), 18: (15,), 21: (5,), 22: (0,), 23: (0,),
}

INTEGER_FIELDS = {
    'col_n', 'flags', 'draw_distance', 'collision_point', 'red', 'green', 'blue',
    'explosion_type', 'flag', 'object_hash', 'has_target', 'audio_hash', 'scenario_hash',
    'pedestrian_hash', 'shaft_type',
}
FLOAT_FIELDS = {
    'scale', 'target_x', 'target_y', 'target_z', 'target_angle', 'start_x', 'start_y',
    'start_z', 'end_z', 'direction_x', 'direction_y', 'direction_z',
} | {'vertex_{}_{}'.format(vertex, axis) for vertex in range(1, 5) for axis in ('x', 'y', 'z')}


#######################################################
def read_value(value, field):
    if field in INTEGER_FIELDS:
        number = int(value, 16 if value.lower().startswith('0x') else 10)
        # Blender's integer custom properties are signed 32-bit values.
        if not -(2 ** 31) <= number < 2 ** 31:
            if not -(2 ** 53) <= number <= 2 ** 53:
                raise ValueError('Integer is too large to preserve.')
            return float(number)
        return number
    if field in FLOAT_FIELDS:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError('Number is not finite.')
        return number
    return value


#######################################################
def read_effect(record, source_path):
    fields = record['fields']
    if len(fields) < 9:
        raise ValueError('{}:{}: A 2DFX record needs at least nine fields.'.format(source_path, record['line']))
    try:
        effect_type = int(fields[4], 16 if fields[4].lower().startswith('0x') else 10)
        position = tuple(float(value) for value in fields[1:4])
        rotation = tuple(float(value) for value in fields[5:9])
    except ValueError as error:
        raise ValueError('{}:{}: Invalid 2DFX position, type or rotation.'.format(source_path, record['line'])) from error
    if not all(math.isfinite(value) for value in position + rotation):
        raise ValueError('{}:{}: The 2DFX transform must be finite.'.format(source_path, record['line']))
    if sum(value * value for value in rotation) <= 1e-20:
        raise ValueError('{}:{}: The 2DFX rotation cannot be zero.'.format(source_path, record['line']))
    if not -(2 ** 31) <= effect_type < 2 ** 31:
        raise ValueError('{}:{}: The 2DFX type is out of range.'.format(source_path, record['line']))
    values = fields[9:]
    expected = EFFECT_COUNTS.get(effect_type)
    if expected is not None and len(values) not in expected:
        raise ValueError('{}:{}: 2DFX type {} has {} values; expected {}.'.format(
            source_path, record['line'], effect_type, len(values), ' or '.join(str(count) for count in expected)))
    names = EFFECT_FIELDS.get(effect_type, ())
    try:
        values = [(names[index] if index < len(names) else 'value',
                   read_value(value, names[index]) if index < len(names) else value)
                  for index, value in enumerate(values)]
        if effect_type == 13:
            has_target = values[1][1]
            if has_target not in (0, 1) or (has_target == 1) != (len(values) == 6):
                raise ValueError('Script target flag does not match its values.')
    except ValueError as error:
        raise ValueError('{}:{}: Invalid 2DFX type {} value: {}'.format(
            source_path, record['line'], effect_type, error)) from error
    return {
        'model_name': fields[0], 'position': position, 'rotation': rotation,
        'type': effect_type, 'values': values,
        'source_path': source_path, 'line': record['line'],
    }


#######################################################
def read_effects(document):
    return [read_effect(record, document['source_path'])
            for section in document['sections'] if section['name'] == '2dfx'
            for record in section['records']]


#######################################################
def create_effect(collection, effect, created):
    kind = EFFECT_NAMES.get(effect['type'], 'Type {}'.format(effect['type']))
    obj = bpy.data.objects.new(name='2DFX {} - {}'.format(kind, effect['model_name']), object_data=None)
    created['objects'].append(obj)
    collection.objects.link(obj)
    obj.empty_display_type = 'PLAIN_AXES'
    obj.empty_display_size = 0.5
    obj.hide_render = True
    obj.location = effect['position']
    obj.rotation_mode = 'QUATERNION'
    x, y, z, w = effect['rotation']
    obj.rotation_quaternion = (w, x, y, z)
    obj['blendr_game'] = 'IV'
    obj['blendr_iv_2dfx'] = True
    obj['blendr_2dfx_model'] = effect['model_name']
    obj['blendr_2dfx_type'] = effect['type']
    obj['blendr_2dfx_source'] = effect['source_path']
    obj['blendr_2dfx_line'] = effect['line']
    for index, (field, value) in enumerate(effect['values']):
        obj['blendr_2dfx_{:02d}_{}'.format(index + 1, field)] = value
    return obj
