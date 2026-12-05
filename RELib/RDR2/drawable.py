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
import xml.etree.ElementTree as ET

from .resource import SYSTEM_BASE, read_pointer
try:
    from ...REutils.RDR2 import rage_rdr2_helpers as rh
except ImportError:
    from REutils.RDR2 import rage_rdr2_helpers as rh


DETAIL_LEVELS = ('high', 'medium', 'low', 'very_low')
MAX_VERTICES = 4194304
MAX_INDICES = 12582912
MAX_MODELS = 4096
MAX_GEOMETRIES = 4096

# Slot numbers identify the data in an RDR2 vertex declaration.
VERTEX_SLOTS = {
    0: ('position0', 'P'),
    4: ('normal0', 'N'),
    8: ('tangent0', 'X'),
    12: ('binormal0', 'Y'),
    16: ('blend_weights0', 'W'),
    17: ('blend_weights1', 'W'),
    20: ('blend_indices0', 'I'),
    21: ('blend_indices1', 'I'),
    24: ('color0', 'C'),
    25: ('color1', 'C'),
    26: ('color2', 'C'),
    27: ('color3', 'C'),
    28: ('uv0', 'T'),
    29: ('uv1', 'T'),
    30: ('uv2', 'T'),
    31: ('uv3', 'T'),
    32: ('uv4', 'T'),
    33: ('uv5', 'T'),
    34: ('uv6', 'T'),
    35: ('uv7', 'T'),
}

# Value, component count and byte width for the stored vertex formats.
VERTEX_FORMATS = {
    2: ('float4', 4, 16),
    6: ('float3', 3, 12),
    10: ('half4', 4, 8),
    16: ('float2', 2, 8),
    24: ('packed_normal', 4, 4),
    28: ('byte_normalized', 4, 4),
    30: ('byte_integer', 4, 4),
    34: ('half2', 2, 4),
}


#######################################################
def number(resource, address, pattern):
    return rh.read_resource_value(resource, address, pattern)


#######################################################
def read_address(resource, address):
    return rh.read_resource_address(resource, address)


#######################################################
# Decode one position, UV, normal, color or skin value.
#######################################################
def read_vertex_value(data, offset, value_type, field):
    if value_type == 'float2':
        value = struct.unpack_from('<2f', data, offset)
    elif value_type == 'float3':
        value = struct.unpack_from('<3f', data, offset)
    elif value_type == 'float4':
        value = struct.unpack_from('<4f', data, offset)
    elif value_type == 'half2':
        value = struct.unpack_from('<2e', data, offset)
    elif value_type == 'half4':
        value = struct.unpack_from('<4e', data, offset)
    elif value_type == 'packed_normal':
        packed = struct.unpack_from('<I', data, offset)[0]
        value = tuple((((packed >> shift) & 1023) / 1023.0) * 2.0 - 1.0
                      for shift in (0, 10, 20)) + (((packed >> 30) & 3) / 3.0,)
    elif value_type in ('byte_normalized', 'byte_integer'):
        value = tuple(data[offset:offset + 4])
        if field.startswith(('normal', 'tangent', 'binormal')) and value_type == 'byte_normalized':
            value = tuple(component / 255.0 * 2.0 - 1.0 for component in value)
        elif not field.startswith(('color', 'blend_weights', 'blend_indices')) and value_type == 'byte_normalized':
            value = tuple(component / 255.0 for component in value)
    else:
        raise ValueError('Unsupported RDR2 vertex format.')
    if any(not math.isfinite(component) for component in value):
        raise ValueError('A drawable vertex has a non-finite value.')
    return value


#######################################################
# Read the separate vertex streams described by the drawable.
#######################################################
def read_vertices(resource, vertex_buffer):
    count = number(resource, vertex_buffer + 8, '<I')
    stride = number(resource, vertex_buffer + 12, '<H')
    data_pointer = read_address(resource, vertex_buffer + 0x18)
    declaration = read_address(resource, vertex_buffer + 0x38)
    if not 0 < count <= MAX_VERTICES or not 0 < stride <= 4096:
        raise ValueError('The drawable vertex buffer has an invalid count or stride.')
    data = read_pointer(resource, data_pointer, count * stride)
    offsets = read_pointer(resource, declaration, 52 * 4)
    formats = read_pointer(resource, declaration + 52 * 5, 52)
    vertices = [dict() for index in range(count)]
    fields = []
    semantics = []
    format_names = []
    warnings = []
    for slot, format_code in enumerate(formats):
        if not format_code:
            continue
        if slot not in VERTEX_SLOTS:
            warnings.append('Vertex slot {} was not imported.'.format(slot))
            continue
        field, semantic = VERTEX_SLOTS[slot]
        format_info = VERTEX_FORMATS.get(format_code)
        if format_info is None:
            if slot == 0:
                raise ValueError('The drawable position format {} is not supported.'.format(format_code))
            warnings.append('Vertex slot {} uses unsupported format {}.'.format(slot, format_code))
            continue
        value_type, components, width = format_info
        offset = struct.unpack_from('<I', offsets, slot * 4)[0]
        if offset > len(data) or width * count > len(data) - offset:
            raise ValueError('Vertex slot {} is outside its buffer.'.format(slot))
        integer = field.startswith(('color', 'blend_weights', 'blend_indices'))
        if integer and value_type not in ('byte_normalized', 'byte_integer'):
            warnings.append('Vertex slot {} has an unsupported value type.'.format(slot))
            continue
        for index, vertex in enumerate(vertices):
            vertex[field] = read_vertex_value(data, offset + index * width, value_type, field)
        fields.append((field, components, int if integer else float))
        semantics.append(semantic)
        format_names.append(str(format_code))
    if not vertices[0].get('position0') or len(vertices[0]['position0']) < 3:
        raise ValueError('The drawable vertex buffer has no supported positions.')
    for index in range(2):
        if ('blend_weights{}'.format(index) in vertices[0]) != ('blend_indices{}'.format(index) in vertices[0]):
            raise ValueError('The drawable has incomplete vertex skin data.')
    return vertices, fields, ''.join(semantics), ','.join(format_names), warnings


#######################################################
# Read triangle indices and check that every vertex exists.
#######################################################
def read_triangles(resource, index_buffer, vertex_count):
    count = number(resource, index_buffer + 8, '<I')
    width = number(resource, index_buffer + 12, '<H')
    pointer = read_address(resource, index_buffer + 0x18)
    if count <= 0 or count > MAX_INDICES or count % 3:
        raise ValueError('The drawable index buffer does not contain complete triangles.')
    if width == 0:
        width = 2
    if width not in (2, 4):
        raise ValueError('The drawable index size is not supported.')
    data = read_pointer(resource, pointer, count * width)
    pattern = '<H' if width == 2 else '<I'
    indices = [value[0] for value in struct.iter_unpack(pattern, data)]
    if any(index >= vertex_count for index in indices):
        raise ValueError('A drawable triangle points outside its vertex buffer.')
    return [tuple(indices[index:index + 3]) for index in range(0, count, 3)]


#######################################################
# Keep the geometry bone mapping separate from its vertex indices.
#######################################################
def read_bone_mapping(resource, geometry, model, binding, vertices, bones):
    first = vertices[0]
    if 'blend_indices0' not in first:
        return []
    used = 0
    for vertex in vertices:
        for group in range(2):
            weights = vertex.get('blend_weights{}'.format(group), ())
            indices = vertex.get('blend_indices{}'.format(group), ())
            for weight, index in zip(weights, indices):
                if weight:
                    used = max(used, index + 1)
    table = read_address(resource, geometry + 0x18)
    if table:
        indices = [number(resource, table + 2 * index, '<H') for index in range(used)]
        if bones:
            if any(index >= len(bones) for index in indices):
                raise ValueError('A drawable geometry references a missing bone.')
            return [bones[index]['tag'] for index in indices]
        return indices
    table = read_address(resource, model + 0x28)
    count = binding & 0xFF
    if table and count:
        if used > count:
            raise ValueError('A drawable vertex references a missing bone mapping.')
        return [number(resource, table + 2 * index, '<H') for index in range(count)]
    return []


#######################################################
def read_geometry(resource, geometry, model, binding, bones, shaders, shaders_by_part,
                  lod_name, model_index, geometry_index):
    if not geometry:
        raise ValueError('A drawable geometry pointer is empty.')
    vertex_buffer = read_address(resource, geometry + 8)
    index_buffer = read_address(resource, geometry + 0x10)
    vertices, fields, semantics, formats, messages = read_vertices(resource, vertex_buffer)
    triangles = read_triangles(resource, index_buffer, len(vertices))
    mapping = read_bone_mapping(resource, geometry, model, binding, vertices, bones)
    shader = number(resource, shaders_by_part + geometry_index * 2, '<H') if shaders_by_part else 0
    if shaders and shader >= len(shaders):
        raise ValueError('A drawable geometry references a missing material.')
    return {
        'lod': lod_name, 'model_index': model_index, 'geometry_index': geometry_index,
        'shader_index': shader, 'bone_index': -1, 'bone_mapping': mapping,
        'has_skin': bool((binding >> 8) & 0xFF), 'model_bone_index': (binding >> 24) & 0xFF,
        'semantics': semantics, 'formats': formats, 'fields': fields,
        'vertices': vertices, 'triangles': triangles,
    }, messages


#######################################################
# Read every geometry of each available detail level.
#######################################################
def read_drawable(resource, pointer=SYSTEM_BASE, name=None, allow_empty=False):
    from .native_materials import read_materials, read_skeleton

    source = resource.get('source_path', '')
    name = name or os.path.splitext(os.path.basename(source))[0] or 'Drawable'
    skeleton_pointer = read_address(resource, pointer + 0x18)
    bones = read_skeleton(resource, skeleton_pointer) if skeleton_pointer else []
    shader_pointer = read_address(resource, pointer + 0x10)
    shaders = read_materials(resource, shader_pointer) if shader_pointer else []
    geometries = []
    warnings = []
    for lod_index, lod_name in enumerate(DETAIL_LEVELS):
        header = read_address(resource, pointer + 0x50 + lod_index * 8)
        if not header:
            continue
        model_list = read_address(resource, header)
        model_count = number(resource, header + 8, '<H')
        if model_count > MAX_MODELS or (model_count and not model_list):
            raise ValueError('The drawable has an invalid model list.')
        for model_index in range(model_count):
            model = read_address(resource, model_list + model_index * 8)
            if not model:
                continue
            parts = read_address(resource, model + 8)
            count = number(resource, model + 0x10, '<H')
            shaders_by_part = read_address(resource, model + 0x20)
            binding = number(resource, model + 0x30, '<I')
            if count > MAX_GEOMETRIES or (count and not parts):
                raise ValueError('The drawable has an invalid geometry list.')
            for geometry_index in range(count):
                label = '{} model {} part {}'.format(lod_name, model_index, geometry_index)
                try:
                    geometry = read_address(resource, parts + geometry_index * 8)
                    part, messages = read_geometry(resource, geometry, model, binding, bones, shaders,
                                                   shaders_by_part, lod_name, model_index, geometry_index)
                except (ValueError, struct.error) as error:
                    warnings.append('{}: {}'.format(label, error))
                    continue
                geometries.append(part)
                warnings.extend('{}: {}'.format(label, message) for message in messages)
    if not geometries and not allow_empty:
        message = 'The drawable has no supported geometry.'
        if warnings:
            message += ' ' + '; '.join(warnings)
        raise ValueError(message)
    return {'name': name, 'source': source, 'hash': '', 'bones': bones,
            'geometries': geometries, 'shaders': shaders, 'warnings': warnings,
            'shader_group_pointer': shader_pointer}


XML_SEMANTICS = {
    'P': ('position', 3, float),
    'N': ('normal', 4, float),
    'X': ('tangent', 4, float),
    'Y': ('binormal', 4, float),
    'W': ('blend_weights', 4, int),
    'I': ('blend_indices', 4, int),
    'C': ('color', 4, int),
    'T': ('uv', 2, float),
}
XML_FORMAT_COMPONENTS = {'1': 1, '2': 2, '3': 3, '4': 4, '5': 4, '6': 4,
                     '7': 2, '8': 4, '9': 4, 'A': 4, 'B': 2, 'C': 2}
XML_LOD_TAGS = (('LodHigh', 'high'), ('LodMed', 'medium'),
            ('LodLow', 'low'), ('LodVeryLow', 'very_low'))


#######################################################
def xml_element_value(element, name, default=0):
    item = element.find(name)
    if item is None:
        return default
    value = item.get('value')
    if value is None:
        return default
    try:
        return int(value, 0)
    except ValueError:
        try:
            return float(value)
        except ValueError:
            return value


#######################################################
def xml_element_vector(element, name, keys, default):
    item = element.find(name)
    if item is None:
        return tuple(default)
    try:
        values = tuple(float(item.get(key, str(default[index]))) for index, key in enumerate(keys))
    except ValueError as error:
        raise ValueError('Invalid {} vector.'.format(name)) from error
    if not all(math.isfinite(value) for value in values):
        raise ValueError('Non-finite {} vector.'.format(name))
    return values


#######################################################
def xml_element_data(element):
    # Keep named shader and skeleton settings as editable data.
    result = {'name': element.tag}
    if element.attrib:
        result['attributes'] = dict(element.attrib)
    text = (element.text or '').strip()
    if text:
        result['value'] = text
    children = [xml_element_data(child) for child in element]
    if children:
        result['children'] = children
    return result


#######################################################
def read_xml_bones(drawable):
    bones = []
    for index, item in enumerate(drawable.findall('./Skeleton/Bones/Item')):
        name = (item.findtext('Name') or '').strip()
        if not name:
            raise ValueError('Skeleton bone {} has no name.'.format(index))
        bones.append({
            'name': name,
            'tag': xml_element_value(item, 'Tag', 0),
            'index': xml_element_value(item, 'Index', index),
            'parent_index': xml_element_value(item, 'ParentIndex', -1),
            'position': xml_element_vector(item, 'Position', 'xyz', (0, 0, 0)),
            'rotation': xml_element_vector(item, 'Rotation', 'xyzw', (0, 0, 0, 1)),
            'scale': xml_element_vector(item, 'Scale', 'xyz', (1, 1, 1)),
            'flags': (item.findtext('Flags') or '').strip(),
        })
    for index, bone in enumerate(bones):
        parent = bone['parent_index']
        if not isinstance(parent, int) or parent < -1 or parent >= len(bones) or parent == index:
            raise ValueError('Skeleton bone {} has an invalid parent.'.format(bone['name']))
        seen = {index}
        while parent != -1:
            if parent in seen:
                raise ValueError('The skeleton contains a parent cycle.')
            seen.add(parent)
            parent = bones[parent]['parent_index']
            if not isinstance(parent, int) or parent < -1 or parent >= len(bones):
                raise ValueError('The skeleton contains an invalid parent.')
    return bones


#######################################################
def read_xml_geometry(item, model_index, geometry_index, lod, mapping):
    layout = item.find('VertexLayout')
    if layout is None:
        raise ValueError('This is not an RDR2 drawable XML vertex layout.')
    semantics = ''.join((layout.findtext('Semantics') or '').split()).upper()
    formats = ''.join((layout.findtext('Formats') or '').split()).upper()
    if not semantics or (formats and len(formats) != len(semantics)):
        raise ValueError('Vertex semantics and formats do not match.')
    counts = {}
    fields = []
    for index, semantic in enumerate(semantics):
        if semantic not in XML_SEMANTICS:
            raise ValueError('Unsupported RDR2 vertex semantic {}.'.format(semantic))
        name, components, kind = XML_SEMANTICS[semantic]
        if formats:
            if formats[index] not in XML_FORMAT_COMPONENTS:
                raise ValueError('Unsupported RDR2 vertex format {}.'.format(formats[index]))
            components = XML_FORMAT_COMPONENTS[formats[index]]
        number = counts.get(name, 0)
        counts[name] = number + 1
        fields.append((name + str(number), components, kind))
    if counts.get('position') != 1 or fields[[field[0] for field in fields].index('position0')][1] < 3:
        raise ValueError('A geometry needs one position with at least three components.')
    width = sum(field[1] for field in fields)
    vertices = []
    for line in (item.findtext('Vertices') or '').splitlines():
        row = line.split()
        if not row:
            continue
        if len(row) != width:
            raise ValueError('Vertex {} has {} values; the layout requires {}.'.format(len(vertices), len(row), width))
        values = {}
        offset = 0
        try:
            for name, count, kind in fields:
                value = tuple(kind(token) for token in row[offset:offset + count])
                if kind is float and not all(math.isfinite(component) for component in value):
                    raise ValueError('A vertex contains a non-finite value.')
                if kind is int and any(component < 0 or component > 0xffffffff for component in value):
                    raise ValueError('A vertex integer is out of range.')
                values[name] = value
                offset += count
        except ValueError as error:
            raise ValueError('Invalid vertex {}: {}.'.format(len(vertices), error)) from error
        vertices.append(values)
    if not vertices:
        raise ValueError('A drawable geometry has no vertices.')
    try:
        indices = [int(token) for token in (item.findtext('Indices') or '').replace(',', ' ').split()]
    except ValueError as error:
        raise ValueError('A drawable geometry has an invalid index.') from error
    if not indices or len(indices) % 3 or min(indices) < 0 or max(indices) >= len(vertices):
        raise ValueError('Drawable indices must be complete triangles within the vertex list.')
    for name, count, kind in fields:
        if name.startswith('uv') and count < 2:
            raise ValueError('A UV coordinate has fewer than two components.')
        if name.startswith('color') and (count != 4 or any(max(vertex[name]) > 255 for vertex in vertices)):
            raise ValueError('The vertex color format is not supported.')
    return {'lod': lod, 'model_index': model_index, 'geometry_index': geometry_index,
            'shader_index': xml_element_value(item, 'ShaderID', 0),
            'bone_index': xml_element_value(item, 'BoneIndex', -1),
            'bone_mapping': mapping, 'semantics': semantics, 'formats': formats,
            'fields': fields, 'vertices': vertices,
            'triangles': [tuple(indices[index:index + 3]) for index in range(0, len(indices), 3)]}


#######################################################
def read_xml_drawable(item, source, fallback):
    name = (item.findtext('Name') or fallback).strip()
    shaders = [xml_element_data(shader) for shader in item.findall('./ShaderGroup/Shaders/Item')]
    bones = read_xml_bones(item)
    geometries = []
    for lod_tag, lod in XML_LOD_TAGS:
        for model_index, model in enumerate(item.findall('./{}/Models/Item'.format(lod_tag))):
            try:
                mapping = [int(token, 0) for token in (model.findtext('BoneMapping') or '').replace(',', ' ').split()]
            except ValueError as error:
                raise ValueError('Invalid bone mapping in {}.'.format(name)) from error
            for geometry_index, geometry in enumerate(model.findall('./Geometries/Item')):
                data = read_xml_geometry(geometry, model_index, geometry_index, lod, mapping)
                data['has_skin'] = xml_element_value(model, 'HasSkin', 0)
                data['model_bone_index'] = xml_element_value(model, 'BoneIndex', 0)
                geometries.append(data)
    if not geometries:
        raise ValueError('{} has no supported RDR2 drawable geometry.'.format(name))
    return {'name': name, 'source': source, 'hash': (item.findtext('Hash') or '').strip(),
            'bones': bones, 'geometries': geometries, 'shaders': shaders}


#######################################################
def read_xml_file(filepath):
    source = os.fspath(filepath)
    try:
        root = ET.parse(filepath).getroot()
    except (ET.ParseError, OSError) as error:
        raise ValueError('Could not read drawable XML: {}'.format(error)) from error
    fallback = os.path.basename(source).split('.')[0]
    if root.tag == 'Drawable':
        items = [root]
    elif root.tag == 'DrawableDictionary':
        items = root.findall('Item')
    else:
        raise ValueError('Expected an RDR2 Drawable or DrawableDictionary XML file.')
    if not items:
        raise ValueError('The drawable dictionary is empty.')
    return [read_xml_drawable(item, source, fallback) for item in items]
