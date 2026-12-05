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
import os
import struct

from .ide import build_definition_index


WPL_HEADER_SIZE = 0x44
WPL_INSTANCE_SIZE = 0x30


#######################################################

def read_instance(data, offset, index, instance_count):
    values = struct.unpack_from('<7fIIiIf', data, offset)
    position = values[:3]
    rotation = values[3:7]
    if not all(math.isfinite(value) for value in position + rotation):
        raise ValueError(f'WPL instance {index} has a non-finite position or rotation.')
    length_squared = sum(value * value for value in rotation)
    if abs(length_squared - 1.0) > 0.001:
        raise ValueError(f'WPL instance {index} does not have a unit quaternion.')
    lod_index = values[9]
    if lod_index < -1 or lod_index >= instance_count:
        raise ValueError(f'WPL instance {index} has an out-of-range LOD index: {lod_index}.')
    return {
        'index': index,
        'source_offset': offset,
        'position': position,
        'rotation': rotation,
        'model_hash': values[7],
        'model_hash_hex': f'{values[7]:08X}',
        'flags': values[8],
        'lod_index': lod_index,
        'unknown_28': values[10],
        'unknown_2c': values[11] if math.isfinite(values[11]) else None,
        'unknown_2c_bits': struct.unpack_from('<I', data, offset + 0x2C)[0],
    }


#######################################################
def check_lod_links(instances):
    finished = set()
    for instance in instances:
        current = instance['index']
        chain = set()
        while current != -1 and current not in finished:
            if current in chain:
                raise ValueError(f'WPL LOD links contain a cycle at instance {current}.')
            chain.add(current)
            current = instances[current]['lod_index']
        finished.update(chain)


#######################################################
def read_wpl_data(data, source_path=''):
    if len(data) < WPL_HEADER_SIZE:
        raise ValueError('The WPL header is incomplete.')
    header = struct.unpack_from('<17I', data)
    version = header[0]
    if version != 3:
        raise ValueError(f'WPL version {version} is not supported. The checked layout is version 3.')
    section_counts = list(header[1:])
    instance_count = section_counts[0]
    if instance_count > (len(data) - WPL_HEADER_SIZE) // WPL_INSTANCE_SIZE:
        raise ValueError('The WPL instance list runs outside the file.')

    instances = []
    for index in range(instance_count):
        offset = WPL_HEADER_SIZE + index * WPL_INSTANCE_SIZE
        instances.append(read_instance(data, offset, index, instance_count))
    check_lod_links(instances)

    end = WPL_HEADER_SIZE + instance_count * WPL_INSTANCE_SIZE
    unknown_sections = [
        {'count_index': index, 'header_offset': 4 + index * 4, 'count': count}
        for index, count in enumerate(section_counts) if index != 0 and count
    ]
    if unknown_sections and end == len(data):
        raise ValueError('The WPL lists extra sections but their data is missing.')
    warnings = []
    if end < len(data):
        warnings.append(f'{len(data) - end:,} bytes after the placements are preserved without decoding their sections.')
    return {
        'source_path': os.fspath(source_path),
        'version': version,
        'section_counts': section_counts,
        'instance_count': instance_count,
        'instances': instances,
        'unknown_sections': unknown_sections,
        'unknown_offset': end,
        'unknown_data': bytes(data[end:]),
        'raw_header': bytes(data[:WPL_HEADER_SIZE]),
        'warnings': warnings,
    }


#######################################################
def read_wpl(filepath):
    with open(filepath, 'rb') as source:
        data = source.read()
    return read_wpl_data(data, os.fspath(filepath))


#######################################################
def resolve_wpl(wpl, ide_documents):
    definitions, ambiguous = build_definition_index(ide_documents)
    instances = []
    unresolved = []
    for original in wpl['instances']:
        instance = dict(original)
        definition = definitions.get(instance['model_hash'])
        instance['definition'] = definition
        instance['model_name'] = definition['name'] if definition else ''
        instance['lod_children'] = []
        if definition is None:
            unresolved.append({
                'index': instance['index'],
                'model_hash': instance['model_hash'],
                'model_hash_hex': instance['model_hash_hex'],
                'reason': 'ambiguous IDE definitions' if instance['model_hash'] in ambiguous else 'missing IDE definition',
            })
        instances.append(instance)

    for instance in instances:
        lod_index = instance['lod_index']
        instance['lod_model_name'] = instances[lod_index]['model_name'] if lod_index != -1 else ''
        if lod_index != -1:
            instances[lod_index]['lod_children'].append(instance['index'])

    result = dict(wpl)
    result['instances'] = instances
    result['resolved_count'] = len(instances) - len(unresolved)
    result['unresolved_instances'] = unresolved
    result['ambiguous_hashes'] = ambiguous
    result['warnings'] = list(wpl['warnings'])
    if unresolved:
        count = len({item['model_hash'] for item in unresolved})
        result['warnings'].append(f'{len(unresolved):,} placements use {count:,} model hashes without a unique IDE definition.')
    return result
