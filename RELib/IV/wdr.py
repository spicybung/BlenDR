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

from . import resource as rh
from .ide import get_name_hash
from .wtd import get_texture_name, read_texture_name
from .skeleton import read_skeleton
from .effects import read_lights
from .wdd import read_dictionary
from .write_resource import ResourcePage, make_resource
from .resource import GRAPHICS_BASE, SYSTEM_BASE
from .shader_metadata import validate_shader_description


MODEL_LIMIT = 256
GEOMETRY_LIMIT = 4096
MATERIAL_LIMIT = 4096
PARAMETER_LIMIT = 256
VERTEX_LIMIT = 4000000
TRIANGLE_LIMIT = 4000000
DICTIONARY_LIMIT = 4096

ELEMENT_SIZES = {5: 8, 6: 12, 7: 16, 9: 4}


#######################################################

def read_string(system, offset, label='String'):
    rh.read_bytes(system, offset, 1, label)
    end = system.find(b'\0', offset, min(len(system), offset + 1024))
    if end < 0:
        raise ValueError(f"{label} has no terminator.")
    try:
        value = system[offset:end].decode('utf-8')
    except UnicodeDecodeError as error:
        raise ValueError(f"{label} has unsupported text bytes.") from error
    if any(ord(character) < 32 for character in value):
        raise ValueError(f"{label} contains control characters.")
    return value


#######################################################
def read_bounds(system, offset, label='Bounds'):
    rh.read_bytes(system, offset, 32, label)
    minimum = struct.unpack_from('<3f', system, offset)
    maximum = struct.unpack_from('<3f', system, offset + 16)
    if not all(math.isfinite(value) for value in minimum + maximum):
        raise ValueError(f"{label} contains a non-finite coordinate.")
    if any(low > high for low, high in zip(minimum, maximum)):
        raise ValueError(f"{label} has its minimum above its maximum.")
    return minimum, maximum


#######################################################
def get_drawable_name(resource, name='', offset=0):
    if name:
        return os.path.splitext(os.path.basename(name))[0]
    source = resource.get('source_path', '')
    if source:
        return os.path.splitext(os.path.basename(source))[0]
    return f'IV_Drawable_{offset:08X}'


#######################################################
def get_available_lods(system, offset):
    rh.read_bytes(system, offset, 0x80, "Drawable header")
    lods = []
    for lod in range(4):
        pointer = rh.read_u32(system, offset + 0x40 + lod * 4)
        if pointer:
            rh.read_system_offset(system, offset + 0x40 + lod * 4, 8, label="Model collection")
            lods.append(lod)
    return lods


#######################################################
def check_drawable_header(resource, offset=0):
    system = resource['system_data']
    try:
        read_bounds(system, offset + 0x20, "Drawable bounds")
        rh.read_system_offset(system, offset + 8, 16, label="Shader group")
        return bool(get_available_lods(system, offset))
    except ValueError:
        return False


#######################################################

def read_vertex_declaration(system, offset):
    # Read vertex declaration - the flags select the attributes stored in each vertex
    data = rh.read_bytes(system, offset, 16, "Vertex declaration")
    flags, stride, decoder, element_count, types = struct.unpack('<IHBBQ', data)
    if flags & 0xFFFF0000 or flags & 1 == 0:
        raise ValueError("This IV vertex declaration has no supported position element.")
    if decoder != 0:
        raise ValueError(f"IV vertex decoder {decoder} has not been confirmed yet.")
    if not 12 <= stride <= 512:
        raise ValueError("The IV vertex declaration has an invalid stride.")

    # Each enabled attribute has a 4-bit type; its size advances the vertex offset
    elements = []
    position = 0
    for semantic in range(16):
        if flags & (1 << semantic) == 0:
            continue
        element_type = (types >> (semantic * 4)) & 15
        if element_type not in ELEMENT_SIZES:
            raise ValueError(f"IV vertex element type {element_type} has not been confirmed yet.")
        size = ELEMENT_SIZES[element_type]
        elements.append({'semantic': semantic, 'type': element_type, 'offset': position, 'size': size})
        position += size
    if len(elements) != element_count or position != stride:
        raise ValueError("The IV vertex declaration disagrees with its element count or stride.")
    if elements[0]['semantic'] != 0 or elements[0]['type'] != 6:
        raise ValueError("This IV position format has not been confirmed yet.")
    return {'flags': flags, 'stride': stride, 'decoder': decoder, 'types': types, 'elements': elements}


#######################################################
def read_vertex_element(data, offset, element_type):
    if element_type == 5:
        return struct.unpack_from('<2f', data, offset)
    if element_type == 6:
        return struct.unpack_from('<3f', data, offset)
    if element_type == 7:
        return struct.unpack_from('<4f', data, offset)
    if element_type == 9:
        return struct.unpack_from('<4B', data, offset)
    raise ValueError(f"IV vertex element type {element_type} is unsupported.")


#######################################################
def read_vertices(data, count, declaration):
    stride = declaration['stride']
    if len(data) != count * stride:
        raise ValueError("The IV vertex buffer has the wrong byte length.")
    attributes = {}
    warnings = []
    diagnostics = []
    for element in declaration['elements']:
        semantic = element['semantic']
        element_type = element['type']
        if semantic in (0, 3) and element_type != 6:
            raise ValueError("This IV position or normal encoding has not been confirmed yet.")
        if semantic in (1, 2, 4, 5) and element_type != 9:
            raise ValueError("This IV weight, bone-index or colour encoding has not been confirmed yet.")
        if 6 <= semantic <= 13 and element_type != 5:
            raise ValueError("This IV texture-coordinate encoding has not been confirmed yet.")

        # Read this attribute for every vertex using the declaration and stride
        values = []
        invalid_count = 0
        invalid_samples = []
        for index in range(count):
            offset = index * stride + element['offset']
            value = read_vertex_element(data, offset, element_type)
            if element_type != 9 and not all(math.isfinite(component) for component in value):
                if semantic == 0:
                    raise ValueError(f"IV vertex {index} contains a non-finite position.")
                invalid_count += 1
                if len(invalid_samples) < 16:
                    invalid_samples.append({
                        'vertex_index': index,
                        'buffer_byte_offset': offset,
                        'source_bytes_hex': data[offset:offset + element['size']].hex(),
                    })
                continue
            if semantic == 0 and any(abs(component) > 100000000 for component in value):
                raise ValueError("An IV vertex position is outside the supported coordinate range.")
            if semantic == 3:
                length = math.sqrt(sum(component * component for component in value))
                if length:
                    value = tuple(component / length for component in value)
            elif semantic in (1, 4, 5):
                value = tuple(component / 255.0 for component in value)
            values.append(value)
        # A bad optional attribute shouldn't make the positions disappear
        if invalid_count:
            if 6 <= semantic <= 13:
                label = f'UV map {semantic - 6}'
            elif semantic == 3:
                label = 'Stored normals'
            else:
                label = f'Vertex attribute {semantic}'
            warnings.append(f"{label} was skipped because the source contains {invalid_count} non-finite value(s).")
            diagnostics.append({
                'semantic': semantic,
                'uv_layer_index': semantic - 6 if 6 <= semantic <= 13 else None,
                'invalid_count': invalid_count,
                'action': 'layer_skipped',
                'samples': invalid_samples,
                'samples_truncated': invalid_count > len(invalid_samples),
            })
            continue
        attributes[semantic] = values

    uv_indices = [semantic - 6 for semantic in range(6, 14) if semantic in attributes]
    color_indices = [semantic - 4 for semantic in (4, 5) if semantic in attributes]
    return {
        'vertices': attributes[0],
        'normals': attributes.get(3, []),
        'uv_layers': [attributes[index + 6] for index in uv_indices],
        'uv_layer_indices': uv_indices,
        'color_layers': [attributes[index + 4] for index in color_indices],
        'color_layer_indices': color_indices,
        'color_byte_order': 'file_order',
        'blend_weights': attributes.get(1, []),
        'blend_indices': attributes.get(2, []),
        'tangents': attributes.get(14, []),
        'binormals': attributes.get(15, []),
        'warnings': warnings,
        'attribute_diagnostics': diagnostics,
    }


#######################################################

def read_geometry(resource, offset, name, material_index, vertex_budget, triangle_budget):
    system = resource['system_data']
    # Read geometry header
    rh.read_bytes(system, offset, 0x50, "Geometry header")
    vertex_buffer = rh.read_system_offset(system, offset + 0x0C, 0x20, label="Vertex buffer")
    index_buffer = rh.read_system_offset(system, offset + 0x1C, 16, label="Index buffer")
    index_count = rh.read_u32(system, offset + 0x2C)
    triangle_count = rh.read_u32(system, offset + 0x30)
    vertex_count = rh.read_u16(system, offset + 0x34)
    primitive = rh.read_u16(system, offset + 0x36)
    stride = rh.read_u16(system, offset + 0x3C)
    bone_palette_count = rh.read_u16(system, offset + 0x3E)
    if primitive != 3:
        raise ValueError(f"IV primitive type {primitive} has not been confirmed yet.")
    if not vertex_count or not index_count or index_count % 3:
        raise ValueError("The IV geometry has an invalid vertex or triangle-list count.")
    if triangle_count != index_count // 3:
        raise ValueError("The IV geometry triangle count disagrees with its indices.")
    if vertex_count > vertex_budget or triangle_count > triangle_budget:
        raise ValueError("The IV drawable exceeds the supported mesh size.")

    # Read vertex buffer and declaration
    buffer_count = rh.read_u16(system, vertex_buffer + 4)
    buffer_stride = rh.read_u32(system, vertex_buffer + 0x0C)
    declaration_offset = rh.read_system_offset(system, vertex_buffer + 0x10, 16, label="Vertex declaration")
    declaration = read_vertex_declaration(system, declaration_offset)
    if buffer_count != vertex_count or buffer_stride != stride or declaration['stride'] != stride:
        raise ValueError("The IV geometry and vertex buffer disagree on their count or stride.")
    buffer_indices = rh.read_u32(system, index_buffer + 4)
    if buffer_indices != index_count:
        raise ValueError("The IV geometry and index buffer disagree on their index count.")

    # Read vertex data - the pointer selects system or graphics memory
    vertex_pointer = rh.read_u32(system, vertex_buffer + 8)
    if vertex_pointer == 0:
        vertex_pointer = rh.read_u32(system, vertex_buffer + 0x18)
    vertex_data = rh.read_pointer_data(resource, vertex_pointer, vertex_count * stride, "Vertex data")
    result = read_vertices(vertex_data, vertex_count, declaration)
    bone_palette = []
    bone_palette_offset = None
    if bone_palette_count:
        bone_palette_offset = rh.read_system_offset(system, offset + 0x38, bone_palette_count * 2, label="Bone palette")
        bone_palette = [rh.read_u16(system, bone_palette_offset + index * 2) for index in range(bone_palette_count)]
        # Some streams leave unused influence slots populated with sentinel
        # indices. Only indices carrying a non-zero weight refer to the palette.
        blend_indices = result['blend_indices']
        blend_weights = result['blend_weights']
        if blend_weights:
            if len(blend_indices) != len(blend_weights):
                raise ValueError("IV blend indices and weights have different vertex counts.")
            for indices, weights in zip(blend_indices, blend_weights):
                if len(indices) != len(weights):
                    raise ValueError("IV blend indices and weights have different influence counts.")
                if any(weight > 0.0 and index >= bone_palette_count
                       for index, weight in zip(indices, weights)):
                    raise ValueError("A weighted IV blend index points outside its geometry's bone palette.")
        elif any(index >= bone_palette_count for indices in blend_indices for index in indices):
            raise ValueError("An IV blend index points outside its geometry's bone palette.")
    vertex_region = 'system' if vertex_pointer >> 28 == 5 else 'graphics'
    vertex_base = vertex_pointer & 0x0FFFFFFF
    for diagnostic in result['attribute_diagnostics']:
        diagnostic['memory_region'] = vertex_region
        diagnostic['vertex_buffer_pointer'] = vertex_pointer
        diagnostic['vertex_stride'] = stride
        for sample in diagnostic['samples']:
            sample['memory_byte_offset'] = vertex_base + sample['buffer_byte_offset']
            sample['source_pointer'] = vertex_pointer + sample['buffer_byte_offset']
    # Read index data - three 16-bit indices make one triangle
    index_pointer = rh.read_u32(system, index_buffer + 8)
    index_data = rh.read_pointer_data(resource, index_pointer, index_count * 2, "Index data")
    faces = list(struct.iter_unpack('<3H', index_data))
    if any(vertex >= vertex_count for face in faces for vertex in face):
        raise ValueError("An IV triangle points outside its vertex buffer.")
    result.update({
        'name': name,
        'faces': faces,
        'material_index': material_index,
        'source_offset': offset,
        'vertex_format': declaration,
        'vertex_buffer_offset': vertex_buffer,
        'index_buffer_offset': index_buffer,
        'bone_palette': bone_palette,
        'bone_palette_offset': bone_palette_offset,
    })
    return result


#######################################################
def read_texture_reference(resource, offset):
    system = resource['system_data']
    rh.read_bytes(system, offset, 0x20, "Texture reference")
    texture_type = rh.read_u16(system, offset + 8)
    if texture_type not in (0, 2):
        raise ValueError(f"IV texture reference type {texture_type} has not been confirmed yet.")
    source_name = read_texture_name(system, offset + 0x14)
    name = get_texture_name(source_name)
    item = {
        'texture_name': name,
        'texture_source_name': source_name,
        'texture_name_hash': get_name_hash(name),
        'texture_offset': offset,
        'texture_type': texture_type,
        'embedded': texture_type == 0,
        'semantic': None,
    }
    # Embedded textures have their own header and point to graphics memory
    if texture_type == 0:
        rh.read_bytes(system, offset, 0x50, "Embedded texture")
        width = rh.read_u16(system, offset + 0x1C)
        height = rh.read_u16(system, offset + 0x1E)
        if not width or not height:
            raise ValueError("An embedded IV texture has an empty image size.")
        pixel_pointer = rh.read_u32(system, offset + 0x48)
        if pixel_pointer >> 28 != 6:
            raise ValueError("An embedded IV texture does not point into graphics memory.")
        rh.read_pointer_data(resource, pixel_pointer, 1, "Embedded texture pixels")
        item.update({
            'width': width,
            'height': height,
            'format_code': rh.read_u32(system, offset + 0x20),
            'row_stride': rh.read_u16(system, offset + 0x24),
            'layout': system[offset + 0x26],
            'mip_count': system[offset + 0x27],
            'texture_link_present': rh.read_u32(system, offset + 0x40) != 0,
            'texture_link_pointer': rh.read_u32(system, offset + 0x40),
            'graphics_pointer': pixel_pointer,
        })
    return item


#######################################################
def read_material_parameters(resource, offset):
    system = resource['system_data']
    count = rh.read_u32(system, offset + 0x1C)
    if count > PARAMETER_LIMIT:
        raise ValueError("The IV material has too many parameters.")
    result = {'parameter_count': count, 'parameter_types': [], 'parameter_values': [],
              'texture_references': [], 'unbound_texture_parameters': []}
    if not count:
        return result
    # Shader parameters have separate pointer, type, and hash arrays
    pointers = rh.read_system_offset(system, offset + 0x14, count * 4, label="Material parameters")
    types = rh.read_system_offset(system, offset + 0x24, count, label="Material parameter types")
    hashes = rh.read_system_offset(system, offset + 0x34, count * 4, label="Material parameter hashes")
    result['parameter_types'] = list(system[types:types + count])
    for index, parameter_type in enumerate(result['parameter_types']):
        parameter_hash = rh.read_u32(system, hashes + index * 4)
        if parameter_type in (1, 4, 6, 14, 15, 16):
            pointer_offset = pointers + index * 4
            value_offset = rh.read_system_offset(system, pointer_offset, parameter_type * 16,
                                                 allow_null=True, label="Material constant")
            values = None
            value_bits = None
            if value_offset is not None:
                values = list(struct.unpack_from('<' + str(parameter_type * 4) + 'f', system, value_offset))
                # Keep the component bits when a shader uses a packed mask.
                if any(not math.isfinite(value) for value in values):
                    value_bits = list(struct.unpack_from('<' + str(parameter_type * 4) + 'I', system, value_offset))
            result['parameter_values'].append({
                'parameter_index': index,
                'parameter_hash': parameter_hash,
                'parameter_type': parameter_type,
                'values': values,
                'value_bits': value_bits,
            })
        if parameter_type != 0:
            continue
        pointer_offset = pointers + index * 4
        binding = {
            'parameter_index': index,
            'parameter_hash': parameter_hash,
            'parameter_hash_hex': f'{parameter_hash:08X}',
            'pointer_offset': pointer_offset,
            'parameter_hash_offset': hashes + index * 4,
        }
        texture_offset = rh.read_system_offset(system, pointer_offset, 0x20,
                                              allow_null=True, label="Material texture")
        if texture_offset is None:
            result['unbound_texture_parameters'].append(binding)
        else:
            binding.update(read_texture_reference(resource, texture_offset))
            result['texture_references'].append(binding)
    return result


#######################################################
def read_materials(resource, offset):
    system = resource['system_data']
    group = rh.read_system_offset(system, offset + 8, 16, label="Shader group")
    count = rh.read_u16(system, group + 0x0C)
    capacity = rh.read_u16(system, group + 0x0E)
    if count > MATERIAL_LIMIT or count > capacity:
        raise ValueError("The IV shader group has an invalid material count.")
    materials = []
    if count:
        array = rh.read_system_offset(system, group + 8, count * 4, label="Material list")
        for index in range(count):
            material = rh.read_system_offset(system, array + index * 4, 0x60, label="Material")
            item = {'index': index, 'source_offset': material,
                    'draw_bucket': system[material + 9],
                    'shader_index': rh.read_u16(system, material + 0x0E),
                    'shader_hash': rh.read_u32(system, material + 0x28),
                    'shader_flags': rh.read_u32(system, material + 0x54)}
            for key, field in (('shader_name', 0x44), ('shader_path', 0x48)):
                target = rh.read_system_offset(system, material + field, allow_null=True, label="Shader name")
                item[key] = read_string(system, target, "Shader name") if target is not None else ''
            item.update(read_material_parameters(resource, material))
            materials.append(item)
    return materials


#######################################################
def read_model(resource, offset, name, model_index, material_count, vertex_budget, triangle_budget):
    system = resource['system_data']
    # Read model section and its geometry and material arrays
    rh.read_bytes(system, offset, 0x20, "Model header")
    geometry_count = rh.read_u16(system, offset + 8)
    capacity = rh.read_u16(system, offset + 0x0A)
    binding_count = rh.read_u16(system, offset + 0x1A)
    if not 0 < geometry_count <= GEOMETRY_LIMIT or geometry_count > capacity:
        raise ValueError("The IV model has an invalid geometry count.")
    if binding_count != geometry_count:
        raise ValueError("The IV model does not have one material binding per geometry.")
    geometry_list = rh.read_system_offset(system, offset + 4, geometry_count * 4, label="Geometry list")
    material_list = rh.read_system_offset(system, offset + 0x10, binding_count * 2, label="Material bindings")
    for geometry_index in range(geometry_count):
        geometry_offset = rh.read_system_offset(system, geometry_list + geometry_index * 4, 0x50, label="Geometry")
        material_index = rh.read_u16(system, material_list + geometry_index * 2)
        if material_index >= material_count:
            raise ValueError("An IV geometry names a material outside its shader group.")
        geometry_name = f'{name}_Model_{model_index}_Geometry_{geometry_index}'
        geometry = read_geometry(resource, geometry_offset, geometry_name, material_index, vertex_budget, triangle_budget)
        vertex_budget -= len(geometry['vertices'])
        triangle_budget -= len(geometry['faces'])
        geometry['model_index'] = model_index
        geometry['geometry_index'] = geometry_index
        geometry['model_offset'] = offset
        geometry['model_skinned'] = bool(system[offset + 0x15])
        geometry['model_bone_index'] = int(system[offset + 0x17])
        yield geometry


#######################################################
def read_drawable(resource, offset=0, name='', lod=0,
                  vertex_budget=VERTEX_LIMIT, triangle_budget=TRIANGLE_LIMIT):
    if lod not in range(4):
        raise ValueError("Choose IV detail level 0, 1, 2 or 3.")
    if resource.get('version') not in (110, 112):
        raise ValueError("This IV resource version is not a supported drawable or fragment.")
    system = resource['system_data']
    if not check_drawable_header(resource, offset):
        raise ValueError("This resource does not contain a supported IV drawable at the requested offset.")
    # Read WDR header and select the requested model collection
    available_lods = get_available_lods(system, offset)
    if lod not in available_lods:
        available = ', '.join(str(value) for value in available_lods)
        raise ValueError(f"The IV drawable has no detail level {lod}. Available levels: {available}.")

    drawable_name = get_drawable_name(resource, name, offset)
    materials = read_materials(resource, offset)
    collection = rh.read_system_offset(system, offset + 0x40 + lod * 4, 8, label="Model collection")
    model_count = rh.read_u16(system, collection + 4)
    capacity = rh.read_u16(system, collection + 6)
    if not 0 < model_count <= MODEL_LIMIT or model_count > capacity:
        raise ValueError("The IV model collection has an invalid model count.")
    model_list = rh.read_system_offset(system, collection, model_count * 4, label="Model list")

    geometries = []
    vertex_count = 0
    triangle_count = 0
    # Read every model and geometry in this detail level
    for model_index in range(model_count):
        model = rh.read_system_offset(system, model_list + model_index * 4, 0x20, label="Model")
        for geometry in read_model(resource, model, drawable_name, model_index, len(materials),
                                   vertex_budget - vertex_count, triangle_budget - triangle_count):
            vertex_count += len(geometry['vertices'])
            triangle_count += len(geometry['faces'])
            geometries.append(geometry)

    warnings = []
    for geometry in geometries:
        warnings.extend(f"{geometry['name']}: {warning}" for warning in geometry['warnings'])
    skeleton = rh.read_system_offset(system, offset + 0x0C, allow_null=True, label="Skeleton")
    skeleton_data = None
    if skeleton is not None:
        try:
            skeleton_data = read_skeleton(resource, skeleton)
        except ValueError as error:
            warnings.append(f"The skeleton could not be decoded: {error}")
        warnings.append("The mesh is imported in its stored pose; its skeleton is not animated.")
    warnings.append("Original material indices, shader names and texture references are kept. Shader socket roles are not assigned.")
    known_name = resource.get('source_name_known')
    if known_name is None:
        known_name = os.path.splitext(name or resource.get('source_path', ''))[1].lower() in ('.wdr', '.wdd', '.wft')
    return {
        'name': drawable_name,
        'name_hash': None,
        'source_name_known': bool(known_name),
        'geometries': geometries,
        'lights': read_lights(resource, offset),
        'materials': materials,
        'bounds': read_bounds(system, offset + 0x20, "Drawable bounds"),
        'lod': lod,
        'lod_distances': list(struct.unpack_from('<4f', system, offset + 0x50)),
        'available_lods': available_lods,
        'model_count': model_count,
        'vertex_count': vertex_count,
        'triangle_count': triangle_count,
        'root_offset': offset,
        'skeleton_offset': skeleton,
        'skeleton': skeleton_data,
        'source_type': 'wdr',
        'resource_kind': 'wdr',
        'resource_version': resource['version'],
        'source_path': resource.get('source_path', ''),
        'source_offset': resource.get('source_offset', 0),
        'warnings': warnings,
        'resource': resource,
    }


#######################################################



#######################################################
def read_fragment(resource, name='', lod=0):
    if resource.get('version') != 112:
        raise ValueError("This resource is not a supported IV fragment version.")
    system = resource['system_data']
    rh.read_bytes(system, 0, 0xB8, "Fragment header")
    name_offset = rh.read_system_offset(system, 0xB0, allow_null=True, label="Fragment name")
    authored_name = read_string(system, name_offset, "Fragment name") if name_offset is not None else ''
    if authored_name.startswith('pack:/'):
        drawable_name = authored_name[6:]
    else:
        drawable_name = name
    # Read the fragment's main drawable; separate physics parts are not read here
    offset = rh.read_system_offset(system, 0xB4, 0x80, label="Fragment main drawable")
    if not get_available_lods(system, offset):
        raise ValueError("This IV fragment has no main drawable geometry. Its separate physics parts are not supported yet.")
    drawable = read_drawable(resource, offset=offset, name=drawable_name, lod=lod)
    drawable['source_type'] = 'wft'
    drawable['resource_kind'] = 'wft'
    drawable['fragment_name'] = authored_name
    drawable['source_name_known'] = bool(authored_name.startswith('pack:/')) or drawable['source_name_known']
    drawable['warnings'].append("Only the fragment's main static drawable is imported. Separate physics parts and damage behavior are not reconstructed.")
    return drawable


#######################################################
def read_drawables(resource, name='', lod=0):
    if resource.get('version') == 112:
        return [read_fragment(resource, name=name, lod=lod)]
    if resource.get('version') != 110:
        raise ValueError("This IV resource version is not a drawable, drawable dictionary or fragment.")
    if check_drawable_header(resource):
        return [read_drawable(resource, name=name, lod=lod)]
    return read_dictionary(resource, name=name, lod=lod)


#######################################################

def read_wdr(filepath, lod=0):
    # Read RSC Header and resource data before reading the WDR
    return read_drawable(rh.read_resource(filepath), name=os.path.basename(filepath), lod=lod)


#######################################################
def read_wdr_bytes(data, name='', lod=0, version=None, flags=None):
    resource = rh.read_resource_bytes(data, source_name=name, version=version, flags=flags)
    return read_drawable(resource, name=name, lod=lod)


#######################################################
def read_wdd(filepath, lod=0):
    return read_dictionary(rh.read_resource(filepath), name=os.path.basename(filepath), lod=lod)


#######################################################
def read_wdd_bytes(data, name='', lod=0, version=None, flags=None):
    resource = rh.read_resource_bytes(data, source_name=name, version=version, flags=flags)
    return read_dictionary(resource, name=name, lod=lod)


#######################################################
def read_wft(filepath, lod=0):
    return read_fragment(rh.read_resource(filepath), name=os.path.basename(filepath), lod=lod)


#######################################################
def read_wft_bytes(data, name='', lod=0, version=None, flags=None):
    resource = rh.read_resource_bytes(data, source_name=name, version=version, flags=flags)
    return read_fragment(resource, name=name, lod=lod)


DRAWABLE_VTABLE = 0x00695254
SHADER_GROUP_VTABLE = 0x006B1644
SHADER_VTABLE = 0x006B223C
MODEL_VTABLE = 0x006B0234
GEOMETRY_VTABLE = 0x006B48F4
VERTEX_BUFFER_VTABLE = 0x006BBAD8
INDEX_BUFFER_VTABLE = 0x006BB870
TEXTURE_REFERENCE_VTABLE = 0x006B675C


#######################################################
# Write strings and pointer arrays into system memory.
#######################################################
def write_string(page, value):
    if not isinstance(value, str) or not value or '\0' in value:
        raise ValueError('A shader or texture name is invalid.')
    try:
        data = value.encode('ascii') + b'\0'
    except UnicodeEncodeError as error:
        raise ValueError('IV shader and texture names must be ASCII.') from error
    pointer = page.allocate(len(data), 1)
    page.write(pointer, data)
    return pointer


#######################################################
def write_texture_reference(system, graphics, reference):
    # Write either an embedded texture or a reference to an external texture
    if reference.get('embedded'):
        from .wtd import TEXTURE_FORMATS, get_texture_mips
        name = reference.get('texture_source_name') or reference.get('texture_name')
        width = reference.get('width')
        height = reference.get('height')
        mip_count = reference.get('mip_count')
        format_code = reference.get('format_code')
        pixels = reference.get('pixel_data')
        mips = get_texture_mips(width, height, mip_count, format_code)
        stride = mips[0]['row_pitch'] // 4 if TEXTURE_FORMATS[format_code]['block_size'] else mips[0]['row_pitch']
        if reference.get('layout') != 0 or reference.get('row_stride') != stride or stride > 65535:
            raise ValueError('The embedded texture has an unsupported row layout.')
        size = mips[-1]['offset'] + mips[-1]['size']
        if not isinstance(pixels, (bytes, bytearray)) or len(pixels) != size:
            raise ValueError('The embedded texture mip data has the wrong size.')
        pointer = system.allocate(0x50)
        pixel_pointer = graphics.allocate(size)
        graphics.write(pixel_pointer, pixels)
        system.pack(pointer, '<I', 0x006B1D94)
        system.pack(pointer + 8, '<HH', 0, 2)
        system.pack(pointer + 0x14, '<I', write_string(system, name))
        system.pack(pointer + 0x1C, '<HHIHBB', width, height, format_code, stride, 0, mip_count)
        system.pack(pointer + 0x28, '<3f', 1.0, 1.0, 1.0)
        # New textures start outside the runtime texture list.
        system.pack(pointer + 0x40, '<II', 0, 0)
        system.pack(pointer + 0x48, '<I', pixel_pointer)
        return pointer
    name = reference.get('texture_source_name') or reference.get('texture_name')
    pointer = system.allocate(0x20)
    system.pack(pointer, '<I', TEXTURE_REFERENCE_VTABLE)
    system.pack(pointer + 8, '<HH', 2, 1)
    system.pack(pointer + 0x14, '<I', write_string(system, name))
    return pointer


#######################################################
def write_shader(system, graphics, shader, textures):
    shader = validate_shader_description(shader)
    count = shader.get('parameter_count', 0)
    types = list(shader.get('parameter_types', []))
    if not isinstance(count, int) or not 0 <= count <= 256 or len(types) != count:
        raise ValueError('The shader has an invalid parameter list.')
    constants = {item['parameter_index']: item for item in shader.get('parameter_values', [])}
    references = {item['parameter_index']: item for item in shader.get('texture_references', [])}
    unbound = {item['parameter_index']: item for item in shader.get('unbound_texture_parameters', [])}
    indices = set(range(count))
    if (set(constants) & (set(references) | set(unbound)) or set(references) & set(unbound) or
            set(constants) | set(references) | set(unbound) != indices):
        raise ValueError('The shader parameters are incomplete or duplicated.')
    pointer = system.allocate(0x60)
    system.pack(pointer, '<I', SHADER_VTABLE)
    bucket = int(shader.get('draw_bucket', 0))
    index = int(shader.get('shader_index', 0))
    shader_hash = int(shader.get('shader_hash', 0))
    shader_flags = shader.get('shader_flags')
    if not isinstance(shader_flags, int) or not 0 <= shader_flags <= 0xFFFFFFFF:
        raise ValueError('The shader flags are missing. Reimport the source drawable.')
    if not 0 <= bucket <= 255 or not 0 <= index <= 65535 or not 0 <= shader_hash <= 0xFFFFFFFF:
        raise ValueError('The shader header contains an out-of-range value.')
    system.pack(pointer + 8, '<4B', 2, bucket, 1, 1)
    system.pack(pointer + 0x0E, '<H', index)
    system.pack(pointer + 0x1C, '<I', count)
    system.pack(pointer + 0x28, '<I', shader_hash)
    system.pack(pointer + 0x54, '<I', shader_flags)
    system.pack(pointer + 0x44, '<I', write_string(system, shader.get('shader_name')))
    system.pack(pointer + 0x48, '<I', write_string(system, shader.get('shader_path')))
    if not count:
        return pointer
    pointers = system.allocate(count * 4)
    type_array = system.allocate(count, 16)
    hashes = system.allocate(count * 4, 16)
    system.pack(pointer + 0x14, '<I', pointers)
    system.pack(pointer + 0x24, '<I', type_array)
    system.pack(pointer + 0x34, '<I', hashes)
    total = ((count * 4 + 15) // 16 + (count + 15) // 16 + (count * 4 + 15) // 16) * 16
    for param, kind in enumerate(types):
        if kind not in (0, 1, 4, 6, 14, 15, 16):
            raise ValueError('The shader uses an unsupported parameter type.')
        system.pack(type_array + param, '<B', kind)
        item = (references.get(param) or unbound.get(param)) if kind == 0 else constants.get(param)
        if not item or item.get('parameter_type', kind) != kind:
            raise ValueError('The shader parameter does not match its type.')
        value_hash = int(item.get('parameter_hash', -1))
        if not 0 <= value_hash <= 0xFFFFFFFF:
            raise ValueError('A shader parameter hash is invalid.')
        system.pack(hashes + param * 4, '<I', value_hash)
        if kind == 0:
            if param in references:
                if item.get('embedded'):
                    from .ide import get_name_hash
                    from .wtd import get_texture_name
                    name = get_texture_name(item.get('texture_source_name') or item.get('texture_name'))
                    name_hash = get_name_hash(name)
                    signature = (name.lower(), item.get('width'), item.get('height'), item.get('mip_count'),
                                 item.get('format_code'), item.get('row_stride'), item.get('layout'), item.get('pixel_data'))
                    if name_hash in textures:
                        old_signature, texture_pointer, usage_count = textures[name_hash]
                        if signature != old_signature:
                            raise ValueError('Different embedded textures share the same name or hash.')
                        if usage_count >= 65535:
                            raise ValueError('An embedded texture has too many references.')
                        textures[name_hash] = (signature, texture_pointer, usage_count + 1)
                    else:
                        texture_pointer = write_texture_reference(system, graphics, item)
                        textures[name_hash] = (signature, texture_pointer, 2)
                else:
                    texture_pointer = write_texture_reference(system, graphics, item)
                system.pack(pointers + param * 4, '<I', texture_pointer)
            continue
        values = item.get('values')
        if not isinstance(values, (list, tuple)) or len(values) != kind * 4:
            raise ValueError('A shader parameter has the wrong number of values.')
        data = bytearray(struct.pack('<{}f'.format(len(values)), *values))
        words = item.get('value_bits')
        for component, value in enumerate(values):
            if not math.isfinite(value):
                if not isinstance(words, (list, tuple)) or len(words) != len(values):
                    raise ValueError('A shader parameter has a non-finite value.')
                struct.pack_into('<I', data, component * 4, int(words[component]))
        destination = system.allocate(len(data), 16)
        system.write(destination, data)
        system.pack(pointers + param * 4, '<I', destination)
        total += len(data)
    system.pack(pointer + 0x20, '<I', total)
    return pointer


#######################################################
def write_shaders(system, graphics, shaders):
    if not shaders or len(shaders) > 65535:
        raise ValueError('A drawable needs at least one shader.')
    group = system.allocate(0x20)
    array = system.allocate(len(shaders) * 4)
    system.pack(group, '<I', SHADER_GROUP_VTABLE)
    system.pack(group + 8, '<IHH', array, len(shaders), len(shaders))
    textures = {}
    for index, shader in enumerate(shaders):
        system.pack(array + index * 4, '<I', write_shader(system, graphics, shader, textures))
    if textures:
        if len(textures) > 65535:
            raise ValueError('The drawable has too many embedded textures.')
        dictionary = system.allocate(0x20)
        hashes = system.allocate(len(textures) * 4)
        pointers = system.allocate(len(textures) * 4)
        system.pack(dictionary, '<I', 0x006A08A0)
        system.pack(dictionary + 0x0C, '<I', 1)
        system.pack(dictionary + 0x10, '<IHHIHH', hashes, len(textures), len(textures),
                    pointers, len(textures), len(textures))
        for index, (name_hash, (_, pointer, usage_count)) in enumerate(sorted(textures.items())):
            system.pack(hashes + index * 4, '<I', name_hash)
            system.pack(pointers + index * 4, '<I', pointer)
            system.pack(pointer + 0x0A, '<H', usage_count)
        system.pack(group + 4, '<I', dictionary)
    return group


#######################################################
# Keep a vertex only once when all its corner data agrees.
#######################################################
def encode_vertices(geometry):
    vertices = geometry['vertices']
    if not 1 <= len(vertices) <= 65535:
        raise ValueError('Each drawable part needs between 1 and 65535 vertices.')
    uv_count = len(geometry.get('uv_names', []))
    color_count = len(geometry.get('color_names', []))
    if not 1 <= uv_count <= 8 or color_count > 2:
        raise ValueError('This part needs one to eight UV maps and at most two color layers.')
    color_semantics = list(geometry.get('color_semantics', range(4, 4 + color_count)))
    uv_semantics = list(geometry.get('uv_semantics', range(6, 6 + uv_count)))
    if (len(color_semantics) != color_count or color_semantics != sorted(set(color_semantics)) or
            any(semantic not in (4, 5) for semantic in color_semantics)):
        raise ValueError('The vertex color slots are invalid.')
    if (len(uv_semantics) != uv_count or uv_semantics != sorted(set(uv_semantics)) or
            any(semantic < 6 or semantic > 13 for semantic in uv_semantics)):
        raise ValueError('The vertex UV slots are invalid.')
    skinned = bool(geometry.get('skinned'))
    palette = list(geometry.get('bone_palette', [])) if skinned else []
    if skinned:
        # Keep the source order, then add any newly assigned bone groups.
        for vertex in vertices:
            for index, weight in zip(vertex.get('skin_indices', ()), vertex.get('skin_weights', ())):
                if weight and index not in palette:
                    palette.append(index)
        if not palette:
            raise ValueError('An unweighted WDR part needs a source bone palette.')
        if len(palette) > 255 or len(set(palette)) != len(palette) or any(
                not isinstance(index, int) or index < 0 or index > 255 for index in palette):
            raise ValueError('The WDR bone palette is invalid.')
        geometry['bone_palette'] = palette
    tangent = bool(geometry.get('has_tangent'))
    # Build the vertex declaration from the attributes that will actually be written
    semantic_types = [(0, 6)] + ([(1, 9), (2, 9)] if skinned else []) + [(3, 6)]
    semantic_types += [(semantic, 9) for semantic in color_semantics]
    semantic_types += [(semantic, 5) for semantic in uv_semantics]
    if tangent:
        semantic_types.append((14, 7))
    flags = sum(1 << semantic for semantic, kind in semantic_types)
    types = sum(kind << (semantic * 4) for semantic, kind in semantic_types)
    stride = 12 + (8 if skinned else 0) + 12 + color_count * 4 + uv_count * 8 + (16 if tangent else 0)
    data = bytearray()
    positions = []
    for vertex in vertices:
        position = tuple(float(value) for value in vertex['position'])
        normal = tuple(float(value) for value in vertex['normal'])
        uvs = vertex['uvs']
        if len(position) != 3 or len(normal) != 3 or len(uvs) != uv_count:
            raise ValueError('A vertex has invalid positions, normals or UV maps.')
        if not all(math.isfinite(value) for value in position + normal):
            raise ValueError('A vertex contains a non-finite value.')
        positions.append(position)
        data.extend(struct.pack('<3f', *position))
        if skinned:
            indices = tuple(vertex.get('skin_indices', ()))
            weights = tuple(float(value) for value in vertex.get('skin_weights', ()))
            if len(indices) != len(weights) or len(indices) > 4 or any(
                    not math.isfinite(value) or value < 0 for value in weights):
                raise ValueError('A vertex has invalid skin weights.')
            total = sum(weights)
            if total:
                # Pack weights into bytes while keeping their total at 255
                scaled = [value * 255.0 / total for value in weights]
                packed_weights = [int(value) for value in scaled]
                remainder = 255 - sum(packed_weights)
                for weight_index in sorted(range(len(weights)), key=lambda i: scaled[i] - packed_weights[i], reverse=True)[:remainder]:
                    packed_weights[weight_index] += 1
                try:
                    packed_indices = [palette.index(index) if weight else 0 for index, weight in zip(indices, weights)]
                except ValueError as error:
                    raise ValueError('A vertex refers to a bone outside its palette.') from error
            else:
                packed_weights, packed_indices = [], []
            data.extend(bytes((packed_weights + [0] * 4)[:4]))
            data.extend(bytes((packed_indices + [0] * 4)[:4]))
        data.extend(struct.pack('<3f', *normal))
        if color_count:
            colors = vertex.get('colors', [])
            if len(colors) != color_count:
                raise ValueError('A vertex is missing its color.')
            for color in colors:
                if len(color) != 4 or any(not math.isfinite(float(value)) for value in color):
                    raise ValueError('A vertex color is invalid.')
                data.extend(bytes(max(0, min(255, round(float(value) * 255))) for value in color))
        for uv in uvs:
            if len(uv) != 2 or any(not math.isfinite(float(value)) for value in uv):
                raise ValueError('A vertex UV coordinate is invalid.')
            data.extend(struct.pack('<2f', *uv))
        if tangent:
            vector = tuple(float(value) for value in vertex['tangent'])
            if len(vector) != 4 or any(not math.isfinite(value) for value in vector):
                raise ValueError('A vertex tangent is invalid.')
            data.extend(struct.pack('<4f', *vector))
    return data, positions, flags, types, stride, len(semantic_types)


#######################################################
def write_geometry(system, graphics, geometry):
    # Write vertex and index data to graphics memory, then point to them from system memory
    vertices, positions, flags, types, stride, elements = encode_vertices(geometry)
    indices = geometry['indices']
    if not indices or len(indices) % 3 or min(indices) < 0 or max(indices) >= len(positions):
        raise ValueError('A drawable part has invalid triangle indices.')
    if any(not isinstance(value, int) for value in indices):
        raise ValueError('A triangle index is not a whole number.')
    vertex_data = graphics.allocate(len(vertices))
    graphics.write(vertex_data, vertices)
    index_data = graphics.allocate(len(indices) * 2)
    graphics.pack(index_data, '<{}H'.format(len(indices)), *indices)
    declaration = system.allocate(0x10)
    system.pack(declaration, '<IHBBQ', flags, stride, 0, elements, types)
    vertex_buffer = system.allocate(0x20)
    system.pack(vertex_buffer, '<IH', VERTEX_BUFFER_VTABLE, len(positions))
    system.pack(vertex_buffer + 8, '<III', vertex_data, stride, declaration)
    system.pack(vertex_buffer + 0x18, '<I', vertex_data)
    index_buffer = system.allocate(0x10)
    system.pack(index_buffer, '<III', INDEX_BUFFER_VTABLE, len(indices), index_data)
    pointer = system.allocate(0x50)
    system.pack(pointer, '<I', GEOMETRY_VTABLE)
    system.pack(pointer + 0x0C, '<I', vertex_buffer)
    system.pack(pointer + 0x1C, '<I', index_buffer)
    system.pack(pointer + 0x2C, '<IIHH', len(indices), len(indices) // 3, len(positions), 3)
    system.pack(pointer + 0x3C, '<H', stride)
    palette = geometry.get('bone_palette', []) if geometry.get('skinned') else []
    if palette:
        palette_pointer = system.allocate(len(palette) * 2)
        system.pack(palette_pointer, '<{}H'.format(len(palette)), *palette)
        system.pack(pointer + 0x38, '<IHH', palette_pointer, stride, len(palette))
    return pointer, positions


#######################################################
def bounds(positions):
    return tuple(min(value[axis] for value in positions) for axis in range(3)), tuple(max(value[axis] for value in positions) for axis in range(3))


#######################################################
def write_bounds(system, pointer, positions):
    minimum, maximum = bounds(positions)
    system.pack(pointer, '<3fI3fI', *(minimum + (0x7F800001,) + maximum + (0x7F800001,)))


#######################################################
# Write separate models and their geometry for each detail level.
#######################################################
def write_drawable(geometries, shaders, groups, light_records=(), lod_distances=None, skeleton=None):
    if not geometries or len(geometries) != len(groups):
        raise ValueError('Every drawable part needs a model and detail level.')
    if lod_distances is None:
        lod_distances = [9999.0] * 4
    if len(lod_distances) != 4 or any(value is not None and (not math.isfinite(value) or value < 0) for value in lod_distances):
        raise ValueError('Drawable detail distances are invalid.')
    if len(light_records) > 65535 or any(len(record) != 0x6C for record in light_records):
        raise ValueError('The drawable light records are invalid.')
    system = ResourcePage(SYSTEM_BASE, 0x90)
    graphics = ResourcePage(GRAPHICS_BASE)
    root = SYSTEM_BASE
    system.pack(root, '<I', DRAWABLE_VTABLE)
    system.pack(root + 4, '<I', system.allocate(0x10))
    system.pack(root + 8, '<I', write_shaders(system, graphics, shaders))
    if skeleton is not None:
        from .write_skeleton import write_skeleton
        system.pack(root + 0x0C, '<I', write_skeleton(system, skeleton))
    if light_records:
        lights = system.allocate(len(light_records) * 0x6C)
        system.write(lights, b''.join(light_records))
        system.pack(root + 0x80, '<IHH', lights, len(light_records), len(light_records))
    levels = {}
    all_positions = []
    bone_count = len(skeleton['bones']) if skeleton is not None else 0
    for geometry, group in zip(geometries, groups):
        lod, model_key, shader_index = group
        if lod not in range(4) or not 0 <= shader_index < len(shaders):
            raise ValueError('A drawable part has an invalid detail level or shader.')
        skin = bool(geometry.get('skinned'))
        bone = int(geometry.get('model_bone_index', 0))
        if not 0 <= bone <= 255:
            raise ValueError('A model bone number is outside the IV range.')
        if not bone_count:
            if skin or bone or geometry.get('rigid_bound'):
                raise ValueError('A skinned or bone-bound model needs a skeleton.')
        else:
            if bone >= bone_count:
                raise ValueError('A model bone number is outside its skeleton.')
            if skin:
                influences = list(geometry.get('bone_palette', []))
                for vertex in geometry['vertices']:
                    influences.extend(index for index, weight in zip(vertex.get('skin_indices', ()),
                                                                    vertex.get('skin_weights', ())) if weight)
                if any(not isinstance(index, int) or index < 0 or index >= bone_count for index in influences):
                    raise ValueError('A skin palette or weight points outside its skeleton.')
        pointer, positions = write_geometry(system, graphics, geometry)
        levels.setdefault(lod, {}).setdefault(model_key, []).append((pointer, shader_index, positions, skin, bone))
        all_positions.extend(positions)
    write_bounds(system, root + 0x20, all_positions)
    minimum, maximum = bounds(all_positions)
    center = tuple((low + high) / 2 for low, high in zip(minimum, maximum))
    radius = max(math.sqrt(sum((position[axis] - center[axis]) ** 2 for axis in range(3))) for position in all_positions)
    system.pack(root + 0x10, '<3fI', *(center + (0x7F800001,)))
    system.pack(root + 0x50, '<4f', *(9999.0 if value is None else value for value in lod_distances))
    system.pack(root + 0x60, '<I', sum(1 << lod for lod in levels))
    system.pack(root + 0x64, '<3I', *([0xFFFFFFFF] * 3))
    system.pack(root + 0x70, '<f', radius)
    # Write a model collection for every detail level with geometry
    for lod, models in levels.items():
        if len(models) > 256:
            raise ValueError('The detail level contains too many models.')
        model_list = system.allocate(len(models) * 4)
        collection = system.allocate(8)
        system.pack(collection, '<IHH', model_list, len(models), len(models))
        system.pack(root + 0x40 + lod * 4, '<I', collection)
        for model_index, entries in enumerate(models.values()):
            if len(entries) > 4096:
                raise ValueError('The model contains too many geometry parts.')
            model = system.allocate(0x20)
            geometry_list = system.allocate(len(entries) * 4)
            material_list = system.allocate(len(entries) * 2)
            geometry_bounds = system.allocate(len(entries) * 32)
            system.pack(model, '<IIHH', MODEL_VTABLE, geometry_list, len(entries), len(entries))
            system.pack(model + 0x0C, '<II', geometry_bounds, material_list)
            if len({(entry[3], entry[4]) for entry in entries}) != 1:
                raise ValueError('Parts in the same model must share its skin and bone settings.')
            system.pack(model + 0x15, '<B', int(entries[0][3]))
            system.pack(model + 0x17, '<B', entries[0][4])
            system.pack(model + 0x1A, '<H', len(entries))
            system.pack(model_list + model_index * 4, '<I', model)
            for part, (pointer, shader_index, positions, skin, bone) in enumerate(entries):
                system.pack(geometry_list + part * 4, '<I', pointer)
                system.pack(material_list + part * 2, '<H', shader_index)
                write_bounds(system, geometry_bounds + part * 32, positions)
    return make_resource(system, graphics)
