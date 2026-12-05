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

"""Read IV material settings and packed textures for WDR export."""
import json
import ctypes
import math
import struct
from types import SimpleNamespace

from ...RELib.IV.shader_metadata import make_default_shader
from ...RELib.IV.wtd import TEXTURE_FORMATS, get_texture_mips


# These layouts were read from the supplied IV models.
SUPPORTED_DEFAULT_PRESETS = {'gta_default.sps': 0, 'gta_alpha.sps': 1,
                             'gta_cutout.sps': 3}
SUPPORTED_DEFAULT_FLAGS = {'gta_default.sps': 0x71, 'gta_alpha.sps': 0x82,
                           'gta_cutout.sps': 0x0a}


#######################################################
def load_default_shader_description():
    # The default layout was read from the original IV models.
    shader = make_default_shader()
    values = {item['parameter_index']: item for item in shader['parameter_values']}
    textures = {item['parameter_index']: item for item in shader['unbound_texture_parameters']}
    result = []
    for index, kind in enumerate(shader['parameter_types']):
        item = values[index] if kind else textures[index]
        result.append({'hash': item['parameter_hash'], 'type': kind,
                       'values': item.get('values')})
    return result


#######################################################
def load_default_shader_header():
    return load_shader_header('gta_default.sps')


#######################################################
def load_shader_header(preset):
    shader = load_source_shader(preset)
    return {'draw_bucket': shader['draw_bucket'], 'shader_index': shader['shader_index'],
            'shader_hash': shader['shader_hash']}


#######################################################
def load_source_shader(preset):
    preset = str(preset).lower()
    if preset not in SUPPORTED_DEFAULT_PRESETS:
        raise ValueError('This IV shader definition is not available.')
    shader = make_default_shader()
    values = {item['parameter_index']: item for item in shader['parameter_values']}
    textures = {item['parameter_index']: item for item in shader['unbound_texture_parameters']}
    parameters = []
    for index, kind in enumerate(shader['parameter_types']):
        item = values[index] if kind else textures[index]
        if kind:
            static = ';'.join(str(value) for value in item['values'])
            name = 'parameter_{:08x}'.format(item['parameter_hash'])
            value_type = 'matrix' if kind == 4 else 'vector4'
        else:
            static = None
            name = 'texturesampler'
            value_type = 'texture'
        parameters.append({'hash': item['parameter_hash'], 'type': kind,
                           'value_type': value_type, 'name': name, 'static': static})
    return {'name': shader['shader_name'], 'draw_bucket': SUPPORTED_DEFAULT_PRESETS[preset],
            'shader_index': shader['shader_index'], 'shader_hash': shader['shader_hash'],
            'shader_flags': SUPPORTED_DEFAULT_FLAGS[preset],
            'parameters': parameters, 'has_tangent': False, 'uv_count': 1}


#######################################################
def validate_source_material(material, allow_embedded=False, allowed_variants=False):
    """Return the decoded IV shader constants and texture references.

    Materials imported before numeric parameter metadata was added must be
    reimported. The caller applies the returned value to an export-only copy.
    """
    source = material.get('blendr_source_material')
    if not source:
        raise ValueError('The material has no decoded IV shader metadata.')
    try:
        description = json.loads(source)
    except (TypeError, ValueError) as error:
        raise ValueError('The IV shader metadata is not valid JSON.') from error
    preset = str(description.get('shader_path', '')).lower()
    if not allowed_variants and preset != 'gta_default.sps':
        raise ValueError('This imported IV shader is not supported.')
    definition = load_source_shader(preset)
    if str(description.get('shader_name', '')).lower() != definition['name']:
        raise ValueError('The source shader name does not match its preset.')
    for field in ('draw_bucket', 'shader_index', 'shader_hash'):
        if description.get(field) != definition[field]:
            raise ValueError('The source shader header differs from its shader definition.')
    expected = definition['parameters']
    actual_types = description.get('parameter_types', [])
    if description.get('parameter_count') != len(expected) or actual_types != [item['type'] for item in expected]:
        raise ValueError('The source shader has a different parameter layout.')
    constants = description.get('parameter_values')
    if not isinstance(constants, list):
        raise ValueError('Reimport the source model to preserve its shader constants.')
    if any(not isinstance(item, dict) or 'parameter_index' not in item for item in constants):
        raise ValueError('The source shader constant metadata is malformed.')
    by_index = {item['parameter_index']: item for item in constants}
    expected_indices = {index for index, item in enumerate(expected) if item['type'] != 0}
    if len(by_index) != len(constants) or set(by_index) != expected_indices:
        raise ValueError('The source shader constant indices are incomplete or duplicated.')
    textures = description.get('texture_references', [])
    texture_indices = {index for index, item in enumerate(expected) if item['type'] == 0}
    by_texture_index = {item.get('parameter_index'): item for item in textures if isinstance(item, dict)}
    unbound = description.get('unbound_texture_parameters', [])
    null_textures = {item.get('parameter_index'): item for item in unbound if isinstance(item, dict)}
    if (len(by_texture_index) != len(textures) or len(null_textures) != len(unbound) or
            set(by_texture_index) & set(null_textures) or
            set(by_texture_index) | set(null_textures) != texture_indices):
        raise ValueError('The source shader texture bindings are incomplete or duplicated.')
    decoded_constants = {}
    constant_words = {}
    for index, item in enumerate(expected):
        if item['type'] == 0:
            texture = by_texture_index.get(index) or null_textures[index]
            if texture.get('parameter_index') != index or texture.get('parameter_hash') != item['hash']:
                raise ValueError('The source texture parameter does not match the shader.')
            if index in null_textures:
                if item['static'] is not None and item['static'].lower() != 'null':
                    raise ValueError('The source shader has an unbound static texture.')
                by_texture_index[index] = None
                continue
            if texture.get('embedded') and not allow_embedded:
                raise ValueError('Embedded IV texture export is not yet supported; retain the original texture dictionary.')
            name = texture.get('texture_source_name') or texture.get('texture_name')
            if not isinstance(name, str) or not name or '\x00' in name:
                raise ValueError('The texture reference has no valid name.')
            try:
                name.encode('ascii')
            except UnicodeEncodeError as error:
                raise ValueError('The texture reference name must use ASCII.') from error
            # Static sampler entries cannot be changed by this writer.
            if item['static'] is not None and item['static'] != name:
                raise ValueError('The source shader uses a different static texture reference.')
            continue
        actual = by_index.get(index)
        if not actual or actual.get('parameter_hash') != item['hash'] or actual.get('parameter_type') != item['type']:
            raise ValueError('The source shader constants do not match its parameter layout.')
        values = actual.get('values')
        if not isinstance(values, list) or len(values) != item['type'] * 4:
            raise ValueError('The source shader constants are missing or incomplete.')
        try:
            values = [float(value) for value in values]
            words = actual.get('value_bits')
            for component, value in enumerate(values):
                if math.isfinite(value):
                    continue
                if not isinstance(words, list) or len(words) != len(values):
                    raise ValueError('missing packed shader component')
                bits = words[component]
                if not isinstance(bits, int) or bits < 0 or bits > 0xFFFFFFFF:
                    raise ValueError('invalid packed shader component')
                decoded = struct.unpack('<f', struct.pack('<I', bits))[0]
                if not ((math.isnan(decoded) and math.isnan(value)) or decoded == value):
                    raise ValueError('changed packed shader component')
                constant_words.setdefault(index, {})[component] = bits
            struct.pack('<' + str(len(values)) + 'f', *values)
        except (TypeError, ValueError, OverflowError, struct.error) as error:
            raise ValueError('The source shader contains an invalid numeric constant.') from error
        decoded_constants[index] = values
    texture = textures[0] if textures else {}
    name = texture.get('texture_source_name') or texture.get('texture_name') or ''
    return {'texture_name': name, 'constants': decoded_constants, 'constant_words': constant_words, 'shader_preset': preset,
            'textures': by_texture_index, 'has_tangent': definition['has_tangent'], 'uv_count': definition['uv_count'],
            'embedded': bool(texture.get('embedded')),
            'texture_metadata': texture,
            'texture_parameter_index': texture.get('parameter_index'),
            'texture_parameter_hash': texture.get('parameter_hash')}


#######################################################

def read_packed_diffuse(material, source):
    # Find the image that belongs to the original texture parameter.
    if not material.use_nodes or material.node_tree is None:
        raise ValueError('The embedded texture image is missing.')
    nodes = [node for node in material.node_tree.nodes
             if node.type == 'TEX_IMAGE' and
             node.get('blendr_parameter_index') == source['texture_parameter_index']]
    if len(nodes) != 1 or nodes[0].image is None or nodes[0].image.packed_file is None:
        raise ValueError('The embedded texture needs its packed DDS image.')
    image = nodes[0].image
    if image.is_dirty:
        raise ValueError('Save and pack the edited embedded image before exporting.')
    data = bytes(image.packed_file.data)
    metadata = source['texture_metadata']
    if len(data) < 128 or data[:4] != b'DDS ':
        raise ValueError('The packed embedded image is not a complete DDS file.')
    fields = struct.unpack_from('<31I', data, 4)
    if fields[0] != 124 or fields[18] != 32 or fields[27] != 0:
        raise ValueError('The embedded DDS header is not supported.')
    height, width, mip_count = fields[2], fields[3], fields[6]
    pixel_flags, fourcc = fields[19], fields[20]
    if pixel_flags == 4 and fourcc in TEXTURE_FORMATS and TEXTURE_FORMATS[fourcc]['block_size']:
        format_code = fourcc
    else:
        pixel_format = (pixel_flags,) + tuple(fields[21:26])
        matching_formats = [code for code, info in TEXTURE_FORMATS.items()
                            if not info['block_size'] and info['dds'] == pixel_format]
        if fourcc != 0 or len(matching_formats) != 1:
            raise ValueError('The embedded DDS pixel format is not supported.')
        format_code = matching_formats[0]
    format_name = TEXTURE_FORMATS[format_code]['name']
    mips = get_texture_mips(width, height, mip_count, format_code)
    expected_size = mips[-1]['offset'] + mips[-1]['size']
    if len(data) != 128 + expected_size:
        raise ValueError('The embedded DDS mip data has the wrong size.')
    pixels = data[128:]
    if metadata.get('format_code') == 28 and format_code == 21 and image.get('blendr_alpha_preview'):
        # The alpha bytes stay in the packed preview, including the smaller mips.
        if any(value != 255 for channel in range(3) for value in pixels[channel::4]):
            raise ValueError('The alpha preview has colour data that cannot be saved in A8.')
        pixels = pixels[3::4]
        format_code = 28
        format_name = TEXTURE_FORMATS[format_code]['name']
        mips = get_texture_mips(width, height, mip_count, format_code)
    stride = mips[0]['row_pitch'] // 4 if TEXTURE_FORMATS[format_code]['block_size'] else mips[0]['row_pitch']
    if (width != metadata.get('width') or height != metadata.get('height') or
            mip_count != metadata.get('mip_count') or format_code != metadata.get('format_code') or
            stride != metadata.get('row_stride') or metadata.get('layout') != 0):
        raise ValueError('The packed DDS layout differs from the imported texture: image {}x{}, {} mips, format {}, stride {}; stored {}x{}, {} mips, format {}, stride {}.'.format(width, height, mip_count, format_code, stride, metadata.get('width'), metadata.get('height'), metadata.get('mip_count'), metadata.get('format_code'), metadata.get('row_stride')))
    # Keep every mip byte in the order stored by the source image.
    return SimpleNamespace(width=width, height=height, levels=mip_count, stride=stride,
                           format=SimpleNamespace(name=format_name), data=pixels)


#######################################################
def apply_source_constants(effect_block, shader_effect, constants, constant_words=None):
    """Write validated numeric parameters into the newly built shader block."""
    block_size = ctypes.sizeof(effect_block)
    block_offset = int(shader_effect.effect.parameters.GetOffset())
    for index, values in constants.items():
        words = (constant_words or {}).get(index, {})
        value_bytes = b''.join(struct.pack('<I', words[component]) if component in words
                               else struct.pack('<f', value)
                               for component, value in enumerate(values))
        parameter = shader_effect._parameter[index]
        if not int(parameter.ptr):
            raise ValueError('The WDR writer did not allocate a shader constant.')
        offset = int(parameter.GetOffset()) - block_offset
        if offset < 0 or offset + len(value_bytes) > block_size:
            raise ValueError('A WDR shader constant falls outside the effect block.')
        ctypes.memmove(ctypes.addressof(effect_block) + offset, value_bytes, len(value_bytes))
