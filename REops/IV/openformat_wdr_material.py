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

"""Convert OpenFormats shader lines to IV drawable settings."""
import math
import os
import struct

import bpy

from ...RELib.IV.wtd import TEXTURE_FORMATS, get_texture_mips
from ...RELib.IV.shader_metadata import validate_shader_description
from .wdr_material import load_source_shader


#######################################################
# The normal shader layouts are read from IV drawable materials.
#######################################################
def load_openformat_definition(preset):
    preset = str(preset).lower()
    def parameter(name, hash_value, kind, value_type, static=None):
        return {'name': name, 'hash': hash_value, 'type': kind,
                'value_type': value_type, 'static': static}

    if preset in ('gta_emissive.sps', 'gta_emissive_alpha.sps', 'gta_spec_alpha.sps'):
        definition = load_source_shader('gta_default.sps')
        parameters = definition['parameters']
        if preset == 'gta_spec_alpha.sps':
            parameters[5:5] = [
                parameter('SpecularFactor', 0x166e0fd1, 1, 'float'),
                parameter('SpecularColorFactor', 0x484a5ebd, 1, 'float'),
                parameter('SpecMapIntMask', 0xff11711d, 1, 'vector3'),
            ]
            parameters.append(parameter('SpecSampler', 0x608799c6, 0, 'texture'))
            definition.update(name='gta_spec', shader_index=10, shader_hash=0xeac24660,
                              shader_flags=0x42, draw_bucket=1)
        else:
            parameters[5:5] = [
                parameter('parameter_104e0b0e', 0x104e0b0e, 1, 'float', '0.002'),
                parameter('parameter_a38c0e4a', 0xa38c0e4a, 1, 'float'),
                parameter('parameter_5eebed48', 0x5eebed48, 1, 'float'),
            ]
            alpha = preset == 'gta_emissive_alpha.sps'
            definition.update(name='gta_emissive', shader_index=25, shader_hash=0x13569e23,
                              shader_flags=0x10 if alpha else 0x0b,
                              draw_bucket=5 if alpha else 4)
        return definition
    if preset not in ('gta_normal.sps', 'gta_normal_spec.sps'):
        return load_source_shader(preset)
    normal_spec = preset == 'gta_normal_spec.sps'
    parameters = [
        parameter('TextureSampler', 0x2b5170fd, 0, 'texture'),
        parameter('Viewport', 0xfc2bc0aa, 1, 'vector4', '1280;0;0;0'),
        parameter('WorldMatrix', 0xf07391a4, 4, 'matrix', '-1;0;0;0;1;0;0;0;0;-1;0;0;0;1;0;0'),
        parameter('SpecularFactor', 0x166e0fd1, 1, 'float'),
        parameter('SpecularColorFactor', 0x484a5ebd, 1, 'float'),
    ]
    if normal_spec:
        parameters.append(parameter('SpecMapIntMask', 0xff11711d, 1, 'vector3'))
    parameters.extend([
        parameter('Bumpiness', 0xf6712b81, 1, 'float'),
        parameter('Luminance', 0x84153dd7, 1, 'vector4', '0.2125;0.7154;0.0721;0'),
        parameter('BumpSampler', 0x46b7c64f, 0, 'texture'),
    ])
    if normal_spec:
        parameters.append(parameter('SpecSampler', 0x608799c6, 0, 'texture'))
    return {'name': 'gta_normal_spec' if normal_spec else 'gta_normal',
            'shader_index': 3 if normal_spec else 2,
            'shader_hash': 0xb4206187 if normal_spec else 0x914e793b,
            'shader_flags': 0x27 if normal_spec else 0x1d,
            'draw_bucket': 0, 'uv_count': 1, 'has_tangent': True,
            'parameters': parameters}


#######################################################
def read_openformat_image(material, token_index, reference=None):
    nodes = [node for node in material.node_tree.nodes
             if node.type == 'TEX_IMAGE' and node.get('openiv_texture_token_index') == token_index and
             (reference is None or node.get('openiv_texture_reference', reference) == reference)] if material.use_nodes and material.node_tree else []
    if len(nodes) != 1 or nodes[0].image is None:
        raise ValueError('The included OpenFormats DDS image is missing or ambiguous.')
    image = nodes[0].image
    if image.is_dirty:
        raise ValueError('Save the edited OpenFormats texture before WDR export.')
    if image.packed_file:
        return bytes(image.packed_file.data)
    try:
        with open(bpy.path.abspath(image.filepath), 'rb') as stream:
            return stream.read()
    except OSError as error:
        raise ValueError('Could not read the included OpenFormats DDS image.') from error


#######################################################
def read_openformat_dds(material, token_index, data=None):
    if data is None:
        data = read_openformat_image(material, token_index)
    if len(data) < 128 or data[:4] != b'DDS ':
        raise ValueError('The included OpenFormats texture is not a DDS image.')
    fields = struct.unpack_from('<31I', data, 4)
    if fields[0] != 124 or fields[18] != 32 or fields[27] != 0:
        raise ValueError('The included OpenFormats DDS layout is not supported.')
    pixel_flags, fourcc = fields[19:21]
    if pixel_flags == 4 and fourcc in TEXTURE_FORMATS and TEXTURE_FORMATS[fourcc]['block_size']:
        code = fourcc
    else:
        pixel_format = (pixel_flags,) + tuple(fields[21:26])
        matches = [code for code, info in TEXTURE_FORMATS.items()
                   if not info['block_size'] and info['dds'] == pixel_format]
        if fourcc or len(matches) != 1:
            raise ValueError('The included OpenFormats DDS pixel format is not supported.')
        code = matches[0]
    height, width, count = fields[2], fields[3], fields[6]
    mips = get_texture_mips(width, height, count, code)
    if len(data) != 128 + mips[-1]['offset'] + mips[-1]['size']:
        raise ValueError('The included OpenFormats DDS mip data has the wrong size.')
    stride = mips[0]['row_pitch'] // 4 if TEXTURE_FORMATS[code]['block_size'] else mips[0]['row_pitch']
    return {'width': width, 'height': height, 'mip_count': count, 'format_code': code,
            'row_stride': stride, 'layout': 0, 'openiv_token_index': token_index}


#######################################################
def openformat_shader(material):
    line = str(material.get('openiv_shader_line', '')).strip()
    parts = line.split()
    if not parts or not parts[0].lower().endswith('.sps'):
        raise ValueError('The OpenFormats material has no complete shader line.')
    preset = parts[0].lower()
    definition = load_openformat_definition(preset)
    custom = [item for item in definition['parameters'] if item['static'] is None]
    if len(parts) - 1 != len(custom):
        raise ValueError('OpenFormats shader {} needs {} parameters, but has {}.'.format(
            preset, len(custom), len(parts) - 1))
    values = []
    textures = []
    unbound = []
    token_index = 1
    for index, item in enumerate(definition['parameters']):
        if item['static'] is None:
            token = parts[token_index]
            token_index += 1
        else:
            token = item['static']
        if item['type'] == 0:
            reference = {'parameter_index': index, 'parameter_hash': item['hash']}
            if token.lower() == 'null':
                unbound.append(reference)
            else:
                if token.lower().endswith('.dds'):
                    name = os.path.splitext(token.replace('\\', '/').rsplit('/', 1)[-1])[0]
                    image = read_openformat_image(material, token_index - 1, token)
                    reference.update(read_openformat_dds(material, token_index - 1, image))
                    reference['pixel_data'] = image[128:]
                    reference.update(texture_name=name, texture_source_name=name, embedded=True)
                else:
                    reference.update(texture_name=token, texture_source_name=token, embedded=False)
                textures.append(reference)
            continue
        try:
            numbers = [float(value) for value in token.split(';')]
        except ValueError as error:
            raise ValueError('Invalid OpenFormats value for {}.'.format(item['name'])) from error
        if not all(math.isfinite(value) for value in numbers):
            raise ValueError('OpenFormats parameter {} has a non-finite value.'.format(item['name']))
        expected = item['type'] * 4
        if item['value_type'] == 'float' and len(numbers) == 1:
            numbers.extend([0.0] * (expected - 1))
        words = None
        if item['value_type'] == 'vector3' and len(numbers) in (1, 3):
            # IV stores the three mask components with this fourth word.
            numbers.extend([0.0] * (3 - len(numbers)))
            numbers.append(float('nan'))
            words = list(struct.unpack('<3I', struct.pack('<3f', *numbers[:3]))) + [0x7f800001]
        if len(numbers) != expected:
            raise ValueError('OpenFormats parameter {} needs {} components for WDR export.'.format(
                item['name'], expected))
        value = {'parameter_index': index, 'parameter_hash': item['hash'],
                 'parameter_type': item['type'], 'values': numbers}
        if words is not None:
            value['value_bits'] = words
        values.append(value)
    description = {'shader_path': preset, 'shader_name': definition['name'],
                   'draw_bucket': definition['draw_bucket'], 'shader_index': definition['shader_index'],
                   'shader_hash': definition['shader_hash'],
                   'shader_flags': material.get('blendr_wdr_shader_flags', definition['shader_flags']),
                   'parameter_count': len(definition['parameters']),
                   'parameter_types': [item['type'] for item in definition['parameters']],
                   'parameter_values': values, 'texture_references': textures,
                   'unbound_texture_parameters': unbound}
    return validate_shader_description(description), definition
