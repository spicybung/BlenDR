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

import json
import math
import struct


PARAMETER_TYPES = (0, 1, 4, 6, 14, 15, 16)
MAX_PARAMETERS = 4096


#######################################################
# Check an integer before it is written to an IV material.
#######################################################
def check_integer(value, minimum, maximum, label):
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ValueError('{} is outside its supported range.'.format(label))
    return value


#######################################################
# Check names without changing their original spelling.
#######################################################
def check_name(value, label):
    if not isinstance(value, str) or not value or '\0' in value:
        raise ValueError('{} is missing or invalid.'.format(label))
    try:
        value.encode('ascii')
    except UnicodeEncodeError as error:
        raise ValueError('{} must use ASCII characters.'.format(label)) from error
    return value


#######################################################
# Check packed float bits before retaining a non-finite shader component.
#######################################################
def check_constant_values(item, parameter_type):
    values = item.get('values')
    if values is None:
        return None
    if not isinstance(values, (tuple, list)) or len(values) != parameter_type * 4:
        raise ValueError('A shader constant has the wrong number of components.')
    words = item.get('value_bits')
    if words is not None and (not isinstance(words, (tuple, list)) or len(words) != len(values)):
        raise ValueError('The stored shader component bits are incomplete.')
    result = []
    for index, value in enumerate(values):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError('A shader constant is not a number.')
        try:
            number = float(value)
            struct.pack('<f', number)
        except (ValueError, TypeError, OverflowError, struct.error) as error:
            raise ValueError('A shader constant does not fit in a float.') from error
        if words is not None:
            word = check_integer(words[index], 0, 0xFFFFFFFF, 'Shader component bits')
            stored = struct.unpack('<f', struct.pack('<I', word))[0]
            if not math.isfinite(number) and not ((math.isnan(number) and math.isnan(stored)) or number == stored):
                raise ValueError('A packed shader component no longer matches its value.')
        elif not math.isfinite(number):
            raise ValueError('A non-finite shader component needs its original bits.')
        result.append(number)
    return result


#######################################################
# Read all shader constants and texture references from the material itself.
#######################################################
def validate_shader_description(description):
    if isinstance(description, str):
        try:
            description = json.loads(description)
        except (TypeError, ValueError) as error:
            raise ValueError('The IV material settings are not valid JSON.') from error
    if not isinstance(description, dict):
        raise ValueError('The IV material settings are missing.')
    check_name(description.get('shader_name'), 'Shader name')
    check_name(description.get('shader_path'), 'Shader path')
    check_integer(description.get('shader_index'), 0, 0xFFFF, 'Shader index')
    check_integer(description.get('draw_bucket'), 0, 0xFF, 'Shader draw bucket')
    check_integer(description.get('shader_hash'), 0, 0xFFFFFFFF, 'Shader hash')
    if 'shader_flags' in description:
        check_integer(description['shader_flags'], 0, 0xFFFFFFFF, 'Shader flags')
    count = check_integer(description.get('parameter_count'), 0, MAX_PARAMETERS, 'Shader parameter count')
    types = description.get('parameter_types')
    if not isinstance(types, (tuple, list)) or len(types) != count:
        raise ValueError('The shader parameter types do not match their count.')
    if any(isinstance(value, bool) or not isinstance(value, int) or value not in PARAMETER_TYPES for value in types):
        raise ValueError('The shader contains an unsupported parameter type.')

    parameters = {}
    names = ('parameter_values', 'texture_references', 'unbound_texture_parameters')
    for name in names:
        group = description.get(name, [])
        if not isinstance(group, list):
            raise ValueError('The shader parameter list is invalid.')
        for item in group:
            if not isinstance(item, dict):
                raise ValueError('A shader parameter is invalid.')
            index = check_integer(item.get('parameter_index'), 0, count - 1, 'Shader parameter index')
            if index in parameters:
                raise ValueError('The shader contains a duplicate parameter index.')
            check_integer(item.get('parameter_hash'), 0, 0xFFFFFFFF, 'Shader parameter hash')
            parameter_type = types[index]
            if name == 'parameter_values':
                if parameter_type == 0 or item.get('parameter_type') != parameter_type:
                    raise ValueError('A shader constant has the wrong parameter type.')
                check_constant_values(item, parameter_type)
            else:
                if parameter_type != 0:
                    raise ValueError('A shader texture has the wrong parameter type.')
                if name == 'texture_references':
                    texture_name = item.get('texture_source_name') or item.get('texture_name')
                    check_name(texture_name, 'Texture name')
                    if not isinstance(item.get('embedded', False), bool):
                        raise ValueError('A shader texture has an invalid embedded setting.')
            parameters[index] = item
    if len(parameters) != count:
        raise ValueError('The shader parameter data is incomplete. Reimport the drawable.')
    return description


#######################################################
# Make the default IV material from the decoded model settings.
#######################################################
def make_default_shader(texture_name=''):
    if texture_name:
        check_name(texture_name, 'Texture name')
    constants = [
        (0, 0xD79BFC1E, 1, [1.0, 0.0, 0.0, 0.0]),
        (1, 0xBA54C190, 1, [0.0, 1.0, 0.0, 0.0]),
        (3, 0xFC2BC0AA, 1, [1280.0, 0.0, 0.0, 0.0]),
        (4, 0xF07391A4, 4, [-1.0, 0.0, 0.0, 0.0,
                            1.0, 0.0, 0.0, 0.0,
                            0.0, -1.0, 0.0, 0.0,
                            0.0, 1.0, 0.0, 0.0]),
        (5, 0x84153DD7, 1, [0.2125, 0.7154, 0.0721, 0.0]),
    ]
    values = [{'parameter_index': index, 'parameter_hash': parameter_hash,
               'parameter_type': kind, 'values': value}
              for index, parameter_hash, kind, value in constants]
    texture = {'parameter_index': 2, 'parameter_hash': 0x2B5170FD}
    if texture_name:
        texture['texture_name'] = texture_name
        texture['texture_source_name'] = texture_name
        texture['embedded'] = False
        textures, unbound = [texture], []
    else:
        textures, unbound = [], [texture]
    result = {'shader_name': 'gta_default', 'shader_path': 'gta_default.sps',
              'shader_index': 1, 'shader_hash': 0x7B2B443A, 'shader_flags': 0x71, 'draw_bucket': 0,
              'parameter_count': 6, 'parameter_types': [1, 1, 0, 1, 4, 1],
              'parameter_values': values, 'texture_references': textures,
              'unbound_texture_parameters': unbound}
    return validate_shader_description(result)
