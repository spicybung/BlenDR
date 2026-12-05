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

from .iv_openformat_import import child_blocks, read_blocks
from ...RELib.IV.effects import LIGHT_FLOAT_FIELDS, LIGHT_VTABLE, read_light


TEXT_FIELDS = {
    '_f28': 'f28', '_f2c': 'f2c', '_f30': 'f30',
    'distance': 'distance', 'range': 'range', 'coronasize': 'corona_size',
    'hotspot': 'hotspot', 'falloff': 'falloff', '_f58': 'corona_power',
    '_f5c': 'draw_distance_div4', '_f60': 'f60',
}
INTEGER_FIELDS = {
    'flags': 'flags', 'coronahash': 'corona_hash', 'luminescencehash': 'luminescence_hash',
    'boneid': 'bone_id', '_f66': 'f66',
}


def parse_light_file(filepath):
    root = read_blocks(filepath)
    if root['header'].split() != ['Version', '1', '10']:
        raise ValueError('Unsupported IV openFormats light version.')
    lights = []
    for node in child_blocks(root, 'Attribute'):
        header = node['header'].split(None, 1)
        if len(header) != 2:
            raise ValueError('A light attribute has no name.')
        fields = {}
        for line in node['items']:
            if not isinstance(line, str):
                raise ValueError('A light attribute contains a nested block.')
            parts = line.split(None, 1)
            key = parts[0].lower()
            if key in fields:
                raise ValueError('A light attribute repeats ' + parts[0] + '.')
            fields[key] = parts[1] if len(parts) > 1 else ''
        required = set(TEXT_FIELDS) | set(INTEGER_FIELDS) | {'position', 'direction', 'origin', 'color', 'type', 'typeflags'}
        direction = fields.get('direction', '0 0 1').split()
        origin = ' '.join((direction[0], direction[2], direction[1])) if len(direction) == 3 else '0 1 0'
        defaults = {'position': '0 0 0', 'direction': '0 0 1', 'origin': origin,
                    'color': '255 255 255 255', '_f28': '-1', '_f2c': '-1', '_f30': '-1',
                    'distance': '0', 'range': '0', 'coronasize': '0', 'hotspot': '0',
                    'falloff': '0', 'flags': '64', 'coronahash': '3191162493',
                    'luminescencehash': '0', 'typeflags': '', 'type': 'Omni',
                    '_f58': '1', '_f5c': '-1', '_f60': '-1', 'boneid': '0', '_f66': '0'}
        for key, value in defaults.items():
            fields.setdefault(key, value)
        unknown = set(fields) - required
        if unknown:
            raise ValueError('Unsupported light fields: ' + ', '.join(sorted(unknown)))
        light = {'name': header[1], 'vtable': LIGHT_VTABLE}
        for key in ('position', 'direction', 'origin'):
            values = tuple(float(value) for value in fields[key].split())
            if len(values) != 3 or not all(math.isfinite(value) for value in values):
                raise ValueError('A light has an invalid ' + key + '.')
            light[key] = values
        color = tuple(int(float(value)) for value in fields['color'].split())
        if len(color) != 4 or any(value < 0 or value > 255 for value in color):
            raise ValueError('A light has an invalid color.')
        light['color'] = color
        for key, name in TEXT_FIELDS.items():
            value = float(fields[key])
            if not math.isfinite(value):
                raise ValueError('A light has an invalid ' + key + '.')
            light[name] = value
        for key, name in INTEGER_FIELDS.items():
            value = int(fields[key], 0) if fields[key].lower().startswith('0x') else int(fields[key])
            maximum = 0xFFFF if name in ('bone_id', 'f66') else 0xFFFFFFFF
            if -0x80000000 <= value < 0 and maximum == 0xFFFFFFFF:
                value += 0x100000000
            if not 0 <= value <= maximum:
                raise ValueError('A light has an out-of-range ' + key + '.')
            light[name] = value
        flags = fields['typeflags'].split()
        if any(flag not in ('f0', 'f1', 'f2', 'f3') for flag in flags):
            raise ValueError('A light has unsupported type flags.')
        light['type_flags'] = sum(1 << int(flag[1]) for flag in set(flags))
        light_type = fields['type'].lower()
        if light_type not in ('omni', 'spot'):
            raise ValueError('A light has an unsupported type.')
        light['type'] = 1 if light_type == 'omni' else 2
        lights.append(light)
    return lights


def serialize_light_file(records):
    lines = ['Version 1 10', '{']
    for index, record in enumerate(records):
        light = read_light(record)
        if light['type'] not in (1, 2) or light['type_flags'] & ~0xF:
            raise ValueError('This light type or its flags cannot be represented in openFormats.')
        lines.extend(['\tAttribute Light_' + str(index), '\t{'])
        for key, label in (('position', 'Position'), ('direction', 'Direction'), ('origin', 'Origin'), ('color', 'Color')):
            lines.append('\t\t' + label + ' ' + ' '.join(format(value, '.9g') for value in light[key]))
        for label, key in TEXT_FIELDS.items():
            if label in ('_f58', '_f5c', '_f60'):
                continue
            names = {'_f28': '_f28', '_f2c': '_f2C', '_f30': '_f30', 'distance': 'Distance',
                     'range': 'Range', 'coronasize': 'CoronaSize', 'hotspot': 'HotSpot', 'falloff': 'Falloff'}
            lines.append('\t\t' + names[label] + ' ' + format(light[key], '.9g'))
        for label, key in INTEGER_FIELDS.items():
            if label in ('boneid', '_f66'):
                continue
            names = {'flags': 'Flags', 'coronahash': 'CoronaHash', 'luminescencehash': 'LuminescenceHash'}
            lines.append('\t\t' + names[label] + ' ' + str(light[key]))
        flags = ' '.join('f' + str(bit) for bit in range(4) if light['type_flags'] & (1 << bit))
        lines.append('\t\tTypeFlags ' + flags)
        lines.append('\t\tType ' + ('Omni' if light['type'] == 1 else 'Spot'))
        for label, key in (('_f58', 'corona_power'), ('_f5C', 'draw_distance_div4'), ('_f60', 'f60')):
            lines.append('\t\t' + label + ' ' + format(light[key], '.9g'))
        lines.extend(['\t\tBoneID ' + str(light['bone_id']), '\t\t_f66 ' + str(light['f66']), '\t}'])
    lines.append('}')
    return '\n'.join(lines) + '\n'
