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

from . import binary as rh
from .resource import read_resource


VERTEX_LIMIT = 1000000
TRIANGLE_LIMIT = 2000000
CLUSTER_LIMIT = 32767
FORMAT_SIZE = 0x13C


#######################################################

def read_buffer(system, graphics, offset, label):
    # Buffer header is in system memory; the data itself is in graphics memory
    count = rh.read_u32(system, offset + 8, f"{label} count")
    stride = rh.read_u16(system, offset + 12, f"{label} stride") & 0x0FFF
    if count == 0 or stride == 0:
        raise ValueError(f"{label} is empty.")
    size = count * stride
    data_offset = rh.read_graphics_offset(
        system, graphics, offset + 24, size, f"{label} data"
    )
    return {
        'offset': data_offset,
        'size': size,
        'count': count,
        'stride': stride,
        'data': memoryview(graphics)[data_offset:data_offset + size],
    }


#######################################################
def read_vertex_format(system, offset, buffer_size):
    rh.read_bytes(system, offset, FORMAT_SIZE, "Vertex format")
    # Vertex count sits above the lower ten flag bits
    flags = rh.read_u32(system, offset + 0x138)
    vertex_count = flags >> 10
    if not 0 < vertex_count <= VERTEX_LIMIT:
        raise ValueError(f"Vertex count {vertex_count} is outside the supported range.")
    if not flags & 1:
        raise ValueError("This vertex format uses a layout that is not supported yet.")

    position_offset = rh.read_u32(system, offset)
    position_size = rh.read_u8(system, offset + 0xD0)
    position_type = rh.read_u8(system, offset + 0x104)
    element_size = {6: 12, 16: 8}.get(position_type, 1)
    if position_size < element_size:
        raise ValueError("The vertex position stride is smaller than its stored value.")
    required_size = (vertex_count - 1) * position_size + element_size
    if position_offset > buffer_size - required_size:
        raise ValueError("The vertex positions run past their buffer.")
    return {
        'vertex_count': vertex_count,
        'position_offset': position_offset,
        'position_size': position_size,
        'position_type': position_type,
        'flags': flags,
    }


#######################################################
def read_positions(data, declaration):
    count = declaration['vertex_count']
    offset = declaration['position_offset']
    size = declaration['position_size']
    position_type = declaration['position_type']
    vertices = []

    if size >= 12 and position_type == 6:
        for index in range(count):
            vertices.append(rh.read_vector(data, offset + index * size, "Vertex position"))
        return vertices

    if size < 8 or position_type != 16:
        raise ValueError(
            f"Position type {position_type} with {size} bytes is not supported yet."
        )

    # Packed positions need their bias, scale, and axis order applied
    bias = rh.read_vector(data, 0x60, "Position bias")
    scale = rh.read_vector(data, 0x70, "Position scale")
    axis = rh.read_u32(data, 0x6C, "Position axis")
    if axis > 2 or any(value < 0 for value in scale):
        raise ValueError("The packed positions have an invalid scale or axis.")

    for index in range(count):
        low, high = rh.read_values(data, offset + index * size, '<II', "Packed position")
        first = (low >> 8) * scale[0] + bias[0]
        second = (((high & 0xFFFF) << 8) | (low & 0xFF)) * scale[1] + bias[1]
        third = (high >> 16) * scale[2] + bias[2]
        if axis == 0:
            position = (third, second, first)
        elif axis == 1:
            position = (second, third, first)
        else:
            position = (first, second, third)
        if not all(math.isfinite(value) for value in position):
            raise ValueError(f"Vertex {index} contains an invalid coordinate.")
        vertices.append(position)

    return vertices


#######################################################

def read_indices(system, graphics, description, vertex_count):
    buffer_offset = rh.read_system_offset(system, description, 32, label="Index buffer")
    buffer = read_buffer(system, graphics, buffer_offset, "Index buffer")
    if buffer['stride'] != 4:
        raise ValueError(f"Index buffer stride {buffer['stride']} is not supported yet.")
    data = buffer['data']

    # The index counts are packed here and repeated in the buffer header
    binding = rh.read_u64(system, description + 8, "Index counts")
    cluster_count = binding & 0x7FFF
    short_references = not bool(binding & 0x8000)
    triangle_count = (binding >> 16) & 0x7FFFFF
    reference_count = (binding >> 40) & 0x7FFFFF
    if not 0 < cluster_count <= CLUSTER_LIMIT:
        raise ValueError(f"Invalid triangle group count: {cluster_count}.")
    if not 0 < triangle_count <= TRIANGLE_LIMIT:
        raise ValueError(f"Invalid triangle count: {triangle_count}.")
    if not short_references:
        raise ValueError("Four-byte vertex references are not supported yet.")

    flags, stored_triangles, stored_references = rh.read_values(
        data, 0, '<III', "Index header"
    )
    if flags & 0x40000000:
        raise ValueError("BlenDR cannot read this model's triangle format yet.")
    stored_clusters = flags & 0x7FFFFFFF
    if stored_clusters != cluster_count:
        raise ValueError("The triangle group counts do not agree.")
    if stored_triangles != triangle_count or stored_references != reference_count:
        raise ValueError("The triangle or vertex reference counts do not agree.")
    if bool(flags & 0x80000000) != short_references:
        raise ValueError("The vertex reference sizes do not agree.")

    # Group headers come first, then triangles, then vertex references
    triangle_offset = 12 + cluster_count * 16
    reference_offset = triangle_offset + triangle_count * 4
    reference_data = rh.read_bytes(
        data, reference_offset, reference_count * 2, "Vertex references"
    )
    references = [value[0] for value in struct.iter_unpack('<H', reference_data)]
    if not references or max(references) >= vertex_count:
        raise ValueError("An index points past the last vertex.")

    faces = []
    expected_reference = 0
    expected_triangle = 0
    for cluster in range(cluster_count):
        header_offset = 12 + cluster * 16
        counts, starts = rh.read_values(data, header_offset, '<II', "Triangle group")
        local_vertices = (counts & 0x7F) + 1
        local_triangles = ((counts >> 7) & 0x7F) + 1
        reference_start = (starts & 0xFFFF) | ((counts & 0x4000) << 2)
        triangle_start = (starts >> 16) | ((counts & 0x8000) << 1)
        if reference_start != expected_reference or triangle_start != expected_triangle:
            raise ValueError("The triangle groups are not stored in the expected order.")
        if reference_start + local_vertices > reference_count:
            raise ValueError("A triangle group runs past its vertex references.")
        if triangle_start + local_triangles > triangle_count:
            raise ValueError("A triangle group runs past its triangles.")

        # The triangle indices point into this group's references, not the full vertex list
        for index in range(triangle_start, triangle_start + local_triangles):
            triangle = rh.read_u32(data, triangle_offset + index * 4, "Triangle")
            if triangle >> 21 != cluster:
                raise ValueError(f"Triangle {index} points to the wrong group.")
            first = triangle & 0x7F
            second = (triangle >> 7) & 0x7F
            third = (triangle >> 14) & 0x7F
            if max(first, second, third) >= local_vertices:
                raise ValueError(f"Triangle {index} points outside its group.")
            faces.append((
                references[reference_start + first],
                references[reference_start + second],
                references[reference_start + third],
            ))

        expected_reference += local_vertices
        expected_triangle += local_triangles

    if expected_reference != reference_count or expected_triangle != triangle_count:
        raise ValueError("The triangle groups do not cover the whole index buffer.")
    return faces, buffer['offset'], cluster_count


#######################################################
def check_vertex_bounds(vertices, faces, bounds):
    minimum, maximum = bounds
    size = max(maximum[axis] - minimum[axis] for axis in range(3))
    tolerance = 0.011 + size * 0.00001
    used_vertices = set()
    for face in faces:
        used_vertices.update(face)
    for index in used_vertices:
        vertex = vertices[index]
        for axis in range(3):
            if vertex[axis] < minimum[axis] - tolerance:
                raise ValueError(f"Vertex {index} falls below the stored model bounds.")
            if vertex[axis] > maximum[axis] + tolerance:
                raise ValueError(f"Vertex {index} falls above the stored model bounds.")


#######################################################
def read_geometry(system, graphics, offset, bounds, name, material_index,
                  vertex_budget=VERTEX_LIMIT, triangle_budget=TRIANGLE_LIMIT):
    vertex_buffer_offset = rh.read_system_offset(
        system, offset + 8, 72, label="Vertex buffer"
    )
    vertex_buffer = read_buffer(system, graphics, vertex_buffer_offset, "Vertex buffer")
    format_offset = rh.read_system_offset(
        system, vertex_buffer_offset + 64, FORMAT_SIZE, label="Vertex format"
    )
    declaration = read_vertex_format(system, format_offset, vertex_buffer['size'])
    description = rh.read_system_offset(system, offset + 64, 16, label="Index description")
    triangle_count = (rh.read_u64(system, description + 8) >> 16) & 0x7FFFFF
    if declaration['vertex_count'] > vertex_budget or triangle_count > triangle_budget:
        raise ValueError("The drawable exceeds the supported model size.")
    vertices = read_positions(vertex_buffer['data'], declaration)
    faces, index_offset, cluster_count = read_indices(
        system, graphics, description, len(vertices)
    )
    check_vertex_bounds(vertices, faces, bounds)
    return {
        'name': name,
        'vertices': vertices,
        'faces': faces,
        'material_index': material_index,
        'source_offset': offset,
        'vertex_offset': vertex_buffer['offset'],
        'index_offset': index_offset,
        'cluster_count': cluster_count,
        'bounds': bounds,
        'vertex_format': declaration,
    }


DRAWABLE_HEADER_SIZE = 0xB0
MODEL_LIMIT = 256
GEOMETRY_LIMIT = 4096
TOTAL_VERTEX_LIMIT = 4000000
TOTAL_TRIANGLE_LIMIT = 4000000


#######################################################

def read_drawable_name(system):
    name_offset = rh.read_system_offset(system, 0xA8, label="Drawable name")
    name = rh.read_string(system, name_offset)
    if not name.lower().endswith(('.#dr', '.zdr', '.idr')):
        raise ValueError("The resource does not contain a recognized drawable name.")
    return name


#######################################################
def drawable_format(name):
    extension = os.path.splitext(name)[1].lower()
    formats = {'.zdr': 'zdr', '.idr': 'idr', '.#dr': '#dr'}
    if extension not in formats:
        raise ValueError(f'Unrecognized VI drawable extension: {extension or name}')
    return formats[extension]


#######################################################
def check_drawable_header(data):
    if len(data) < DRAWABLE_HEADER_SIZE:
        return False
    for field in (8, 16, 0xA8):
        value = rh.read_u64(data, field)
        if not rh.SYSTEM_BASE <= value < rh.SYSTEM_BASE + rh.MEMORY_RANGE:
            return False
    try:
        minimum, maximum = rh.read_bounds(data, 0x30, "Drawable bounds")
    except ValueError:
        return False
    if any(abs(value) > 10000000 for value in minimum + maximum):
        return False

    # Four pointers for the drawable's detail levels
    has_models = False
    for lod in range(4):
        value = rh.read_u64(data, 0x50 + lod * 8)
        if value == 0:
            continue
        if not rh.SYSTEM_BASE <= value < rh.SYSTEM_BASE + rh.MEMORY_RANGE:
            return False
        has_models = True
    return has_models


#######################################################
def read_model(system, graphics, offset, drawable_name, model_index,
               vertex_budget=TOTAL_VERTEX_LIMIT, triangle_budget=TOTAL_TRIANGLE_LIMIT):
    rh.read_bytes(system, offset, 0x38, "Model header")
    geometry_count = rh.read_u16(system, offset + 0x10)
    geometry_capacity = rh.read_u16(system, offset + 0x12)
    material_count = rh.read_u16(system, offset + 0x36)
    if not 0 < geometry_count <= GEOMETRY_LIMIT or geometry_count > geometry_capacity:
        raise ValueError(f"Model {model_index} has an invalid geometry count.")
    if material_count != geometry_count:
        raise ValueError(f"Model {model_index} does not have one material binding per geometry.")

    geometry_list = rh.read_system_offset(
        system, offset + 8, geometry_count * 8, label="Geometry list"
    )
    # Multiple geometries have a model bound before their individual bounds
    bounds_count = geometry_count + 1 if geometry_count > 1 else 1
    bounds_offset = rh.read_system_offset(
        system, offset + 0x18, bounds_count * 32, label="Geometry bounds"
    )
    material_offset = rh.read_system_offset(
        system, offset + 0x20, material_count * 2, label="Material bindings"
    )

    base_name = os.path.splitext(drawable_name)[0]
    for geometry_index in range(geometry_count):
        geometry_offset = rh.read_system_offset(
            system, geometry_list + geometry_index * 8, 72, label="Geometry"
        )
        bounds_index = geometry_index + 1 if geometry_count > 1 else 0
        bounds = rh.read_bounds(system, bounds_offset + bounds_index * 32, "Geometry bounds")
        material_index = rh.read_u16(system, material_offset + geometry_index * 2)
        name = f"{base_name}_Model_{model_index}_Geometry_{geometry_index}"
        geometry = read_geometry(
            system, graphics, geometry_offset, bounds, name, material_index,
            vertex_budget, triangle_budget
        )
        vertex_budget -= len(geometry['vertices'])
        triangle_budget -= len(geometry['faces'])
        geometry['model_index'] = model_index
        geometry['geometry_index'] = geometry_index
        yield geometry


#######################################################
def read_drawable(resource, lod=0):
    if lod not in range(4):
        raise ValueError("Choose detail level 0, 1, 2 or 3.")
    system = resource['system_data']
    graphics = resource['graphics_data']
    if not check_drawable_header(system):
        raise ValueError("This resource does not have the confirmed VI drawable layout.")

    name = read_drawable_name(system)
    bounds = rh.read_bounds(system, 0x30, "Drawable bounds")
    available_lods = []
    for detail in range(4):
        if rh.read_u64(system, 0x50 + detail * 8):
            available_lods.append(detail)
    if lod not in available_lods:
        available = ', '.join(str(detail) for detail in available_lods)
        raise ValueError(f"{name} has no detail level {lod}. Available levels: {available}.")

    collection = rh.read_system_offset(system, 0x50 + lod * 8, 12, label="Model collection")
    model_count = rh.read_u16(system, collection + 8)
    model_capacity = rh.read_u16(system, collection + 10)
    if not 0 < model_count <= MODEL_LIMIT or model_count > model_capacity:
        raise ValueError("The drawable has an invalid model count.")
    model_list = rh.read_system_offset(system, collection, model_count * 8, label="Model list")

    geometries = []
    vertex_count = 0
    triangle_count = 0
    for model_index in range(model_count):
        model_offset = rh.read_system_offset(
            system, model_list + model_index * 8, 0x38, label="Model"
        )
        for geometry in read_model(
            system, graphics, model_offset, name, model_index,
            TOTAL_VERTEX_LIMIT - vertex_count, TOTAL_TRIANGLE_LIMIT - triangle_count
        ):
            vertex_count += len(geometry['vertices'])
            triangle_count += len(geometry['faces'])
            if vertex_count > TOTAL_VERTEX_LIMIT or triangle_count > TOTAL_TRIANGLE_LIMIT:
                raise ValueError("The drawable exceeds the supported model size.")
            geometries.append(geometry)

    # Let the importer know what this model still needs
    warnings = []
    if rh.read_u64(system, 0x18):
        warnings.append("This model has skeleton data. The mesh is imported without a rig.")
    warnings.append("Original textures and shaders are not imported yet.")
    return {
        'name': name,
        'format': drawable_format(name),
        'geometries': geometries,
        'source_path': resource.get('source_path', ''),
        'source_offset': resource.get('source_offset', 0),
        'source_end': resource.get('source_end', 0),
        'lod': lod,
        'available_lods': available_lods,
        'bounds': bounds,
        'model_count': model_count,
        'vertex_count': vertex_count,
        'triangle_count': triangle_count,
        'warnings': warnings,
        'resource': resource,
    }



#######################################################
def read_drawable_file(filepath, graphics_path='', lod=0, expected_format=None):
    resource = read_resource(filepath, graphics_path=graphics_path)
    drawable = read_drawable(resource, lod=lod)
    if expected_format is not None and drawable['format'] not in (expected_format, '#dr'):
        raise ValueError(
            f"The drawable identifies itself as .{drawable['format']}, "
            f"but the selected importer expects .{expected_format}."
        )
    return drawable


#######################################################
def read_zdr(filepath, graphics_path='', lod=0, expected_format=None):
    return read_drawable_file(filepath, graphics_path, lod, expected_format)
