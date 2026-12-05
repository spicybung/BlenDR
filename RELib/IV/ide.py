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

import csv
import math
import os


MODEL_SECTIONS = {'objs': 16, 'tobj': 17, 'anim': 17}


#######################################################

def get_name_hash(name):
    try:
        characters = name.lower().encode('ascii')
    except UnicodeEncodeError as error:
        raise ValueError(f'This model name is not ASCII: {name!r}.') from error
    value = 0
    for character in characters:
        value = (value + character) & 0xFFFFFFFF
        value = (value + (value << 10)) & 0xFFFFFFFF
        value ^= value >> 6
    value = (value + (value << 3)) & 0xFFFFFFFF
    value ^= value >> 11
    return (value + (value << 15)) & 0xFFFFFFFF


#######################################################
def read_uint(value, label):
    try:
        number = int(value, 16 if value.lower().startswith('0x') else 10)
    except ValueError as error:
        raise ValueError(f'{label} is not an integer: {value!r}.') from error
    if not 0 <= number <= 0xFFFFFFFF:
        raise ValueError(f'{label} does not fit an unsigned 32-bit value.')
    return number


#######################################################
def read_float(value, label):
    try:
        number = float(value)
    except ValueError as error:
        raise ValueError(f'{label} is not a number: {value!r}.') from error
    if not math.isfinite(number):
        raise ValueError(f'{label} is not finite.')
    return number


#######################################################
def read_definition(fields, section, source_path, line_number, raw_line):
    expected = MODEL_SECTIONS[section]
    if len(fields) != expected:
        raise ValueError(f'{section} needs {expected} fields, found {len(fields)}.')
    if not fields[0] or fields[0].lower() == 'null':
        raise ValueError('The model name is empty.')
    if not fields[1] or not fields[-1]:
        raise ValueError('An IDE name field is empty; use null when there is no name.')
    shift = 1 if section == 'anim' else 0
    draw_distance = read_float(fields[2 + shift], 'Draw distance')
    values = [read_float(fields[index + shift], 'Model bounds') for index in range(5, 15)]
    minimum = tuple(values[:3])
    maximum = tuple(values[3:6])
    center = tuple(values[6:9])
    radius = values[9]
    if draw_distance < 0 or radius < 0:
        raise ValueError('The draw distance and bounding radius cannot be negative.')
    if any(low > high for low, high in zip(minimum, maximum)):
        raise ValueError('A model bounding minimum is greater than its maximum.')
    lod_name = fields[15 + shift]
    result = {
        'name': fields[0],
        'name_hash': get_name_hash(fields[0]),
        'txd_name': fields[1],
        'draw_distance': draw_distance,
        'flags': read_uint(fields[3 + shift], 'Model flags'),
        'unknown_04': read_uint(fields[4 + shift], 'IDE field 4'),
        'bounds_min': minimum,
        'bounds_max': maximum,
        'sphere_center': center,
        'sphere_radius': radius,
        'lod_name': lod_name,
        'lod_hash': get_name_hash(lod_name) if lod_name.lower() != 'null' else None,
        'section': section,
        'source_path': source_path,
        'line': line_number,
        'raw_line': raw_line,
    }
    if section == 'tobj':
        result['time_flags'] = read_uint(fields[16], 'Time flags')
    elif section == 'anim':
        result['animation_dictionary'] = fields[2]
    return result


#######################################################
def read_ide(filepath):
    source_path = os.fspath(filepath)
    definitions = []
    sections = []
    texture_parents = []
    warnings = []
    section = None
    with open(filepath, 'r', encoding='utf-8-sig') as source:
        for line_number, raw in enumerate(source, 1):
            raw_line = raw.rstrip('\r\n')
            line = raw_line.strip()
            if not line or line.startswith(('#', '//')):
                continue
            if line.lower() == 'end':
                if section is None:
                    raise ValueError(f'{source_path}:{line_number}: end has no open section.')
                section['end_line'] = line_number
                section = None
                continue
            if section is None:
                if ',' in line or any(character.isspace() for character in line):
                    raise ValueError(f'{source_path}:{line_number}: expected an IDE section name.')
                section = {'name': line.lower(), 'line': line_number, 'end_line': None, 'records': []}
                sections.append(section)
                continue
            try:
                fields = [value.strip() for value in next(csv.reader([line], skipinitialspace=True, strict=True))]
                record = {'line': line_number, 'raw_line': raw_line, 'fields': fields}
                section['records'].append(record)
                name = section['name']
                if name in MODEL_SECTIONS:
                    definitions.append(read_definition(fields, name, source_path, line_number, raw_line))
                elif name == 'txdp':
                    if len(fields) != 2 or not all(fields):
                        raise ValueError('txdp needs a child and parent texture dictionary name.')
                    texture_parents.append({
                        'child': fields[0], 'parent': fields[1],
                        'line': line_number, 'raw_line': raw_line,
                    })
            except (ValueError, csv.Error) as error:
                raise ValueError(f'{source_path}:{line_number}: {error}') from error
    if section is not None:
        raise ValueError(f"{source_path}:{section['line']}: section {section['name']} has no end.")
    for item in sections:
        if item['name'] not in MODEL_SECTIONS and item['name'] != 'txdp' and item['records']:
            warnings.append(f"{len(item['records']):,} {item['name']} records are preserved without interpreting them.")
    return {
        'source_path': source_path,
        'definitions': definitions,
        'sections': sections,
        'texture_parents': texture_parents,
        'warnings': warnings,
    }


#######################################################
def build_definition_index(ide_documents):
    candidates = {}
    for document in ide_documents:
        for definition in document['definitions']:
            candidates.setdefault(definition['name_hash'], []).append(definition)
    definitions = {}
    ambiguous = {}
    for name_hash, choices in candidates.items():
        first = choices[0]
        ignored = {'source_path', 'line', 'raw_line'}
        signature = {key: value for key, value in first.items() if key not in ignored}
        other_signatures = [
            {key: value for key, value in choice.items() if key not in ignored}
            for choice in choices[1:]
        ]
        if any(signature != other for other in other_signatures):
            ambiguous[name_hash] = choices
        else:
            definitions[name_hash] = first
    return definitions, ambiguous
