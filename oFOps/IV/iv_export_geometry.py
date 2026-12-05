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

# Indexed geometry collection shared by the IV exporters.
# Blender stores UVs and some normals and colors per corner. RAGE stores them
# per vertex, so corners only share an index when every exported value matches.

import math
import bpy
from mathutils import Vector
from ...REutils import iter_point_attribute_values, mesh_attribute_domain
from ...REutils.IV.iv_mesh_signature import tangent_layers, mesh_tangent_input_hash


def checked_tuple(values, label):
    result = tuple(float(value) for value in values)
    if not all(math.isfinite(value) for value in result):
        raise ValueError(f"{label} contains a non-finite value")
    return result


def point_attribute_values(mesh, vertex_index):
    return tuple(iter_point_attribute_values(mesh, vertex_index))


def get_corner_normal(mesh, loop_index, polygon_index=None):
    if hasattr(mesh, 'corner_normals') and len(mesh.corner_normals) > loop_index:
        return mesh.corner_normals[loop_index].vector.copy()
    loop = mesh.loops[loop_index]
    if hasattr(loop, 'normal'):
        return loop.normal.copy()
    if polygon_index is not None and not mesh.polygons[polygon_index].use_smooth:
        return mesh.polygons[polygon_index].normal.copy()
    return mesh.vertices[loop.vertex_index].normal.copy()


def get_color_value(attribute, vertex_index, loop_index):
    if getattr(attribute, 'domain', 'CORNER') == 'POINT':
        return attribute.data[vertex_index].color
    if getattr(attribute, 'domain', 'CORNER') == 'CORNER':
        return attribute.data[loop_index].color
    raise ValueError(f"Unsupported color attribute domain: {attribute.domain}")


def get_unchanged_source_normals(mesh):
    # Compare the live corner normals against Blender's own stored result.
    # Do not replace a normal if any corner at that vertex was edited.
    if hasattr(mesh, 'calc_normals_split'):
        mesh.calc_normals_split()
    names = ('blendr_normals_0', 'blendr_normals_1', 'blendr_normals_2')
    layers = getattr(mesh, 'attributes', None)
    if layers is None:
        layers = getattr(mesh, 'vertex_layers_float', None)
    if layers is None:
        return {}
    components = [layers.get(name) for name in names]
    if any(layer is None for layer in components):
        return {}
    if any(mesh_attribute_domain(getattr(layer, 'domain', 'POINT')) != 'POINT' for layer in components):
        return {}
    source = [Vector(tuple(float(layer.data[index].value) for layer in components))
              for index in range(len(mesh.vertices))]
    if any(not all(math.isfinite(value) for value in normal) for normal in source):
        return {}
    reference = mesh.copy()
    try:
        if hasattr(reference, 'use_auto_smooth'):
            reference.use_auto_smooth = True
        reference.normals_split_custom_set_from_vertices(source)
        if hasattr(reference, 'calc_normals_split'):
            reference.calc_normals_split()
        unchanged = [normal.length_squared > 0 for normal in source]
        for polygon in mesh.polygons:
            for loop_index in polygon.loop_indices:
                index = mesh.loops[loop_index].vertex_index
                live = get_corner_normal(mesh, loop_index, polygon.index)
                expected = get_corner_normal(reference, loop_index, polygon.index)
                if tuple(live) != tuple(expected):
                    unchanged[index] = False
        return {index: source[index] for index in range(len(source)) if unchanged[index]}
    finally:
        bpy.data.meshes.remove(reference)


def collect_indexed_geometry(obj, depsgraph, apply_transform=True, include_tangents=True,
                             material_uv_counts=None, material_tangents=None):
    """Return one indexed geometry per used material from the evaluated mesh.

    Each geometry has material_index, vertices, indices, uv_names and color_names.
    Vertices carry source_index, position, normal, uvs, colors and attributes.
    Separate Blender vertices are never welded together, and corner seams split
    only when their exported values differ. Evaluated mesh data is always freed.
    """
    # Read the evaluated mesh without changing the original.
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
    if mesh is None:
        raise ValueError(f"Could not evaluate mesh {obj.name}")
    try:
        mesh.calc_loop_triangles()
        if hasattr(mesh, 'calc_normals_split'):
            mesh.calc_normals_split()
        if not mesh.loop_triangles:
            raise ValueError(f"Mesh {obj.name} has no triangles")
        transform = obj.matrix_world.copy() if apply_transform else obj.matrix_world.Identity(4)
        linear = transform.to_3x3()
        if abs(linear.determinant()) < 1e-15:
            raise ValueError(f"Mesh {obj.name} has a singular transform")
        # A negative scale flips the faces, so their order needs to be reversed.
        normal_matrix = linear.inverted().transposed()
        reverse_winding = linear.determinant() < 0.0
        uv_layers = list(mesh.uv_layers)
        have_tangents = False
        # Tangents need a usable UV map.
        if uv_layers and include_tangents:
            try:
                mesh.calc_tangents(uvmap=uv_layers[0].name)
                have_tangents = True
            except RuntimeError:
                pass
        source_tangents = []
        if include_tangents and obj.data.get('blendr_tangent_input_hash'):
            layers = tangent_layers(mesh)
            if layers and mesh_tangent_input_hash(mesh) == obj.data['blendr_tangent_input_hash']:
                # Reuse editable source tangents only while their mesh inputs match.
                source_tangents = [tuple(float(layer.data[index].value) for layer in layers)
                                   for index in range(len(mesh.vertices))]
                if any(not all(math.isfinite(value) for value in tangent) for tangent in source_tangents):
                    source_tangents = []
        uv_layers = list(mesh.uv_layers)
        color_layers = list(mesh.color_attributes) if hasattr(mesh, 'color_attributes') else list(mesh.vertex_colors)
        unchanged_normals = get_unchanged_source_normals(mesh)
        grouped = {}
        vertex_maps = {}
        used_vertices = set()
        point_attributes = {}
        # Keep the triangles for each material together.
        for triangle in mesh.loop_triangles:
            material_index = int(triangle.material_index)
            uv_count = material_uv_counts.get(material_index, len(uv_layers)) if material_uv_counts else len(uv_layers)
            if not isinstance(uv_count, int) or uv_count < 0 or uv_count > len(uv_layers):
                raise ValueError('A material requires unavailable UV maps')
            current_uv_layers = uv_layers[:uv_count]
            use_tangents = material_tangents.get(material_index, include_tangents) if material_tangents else include_tangents
            if material_index not in grouped:
                grouped[material_index] = {
                    'material_index': material_index,
                    'vertices': [],
                    'indices': [],
                    'uv_names': [layer.name for layer in current_uv_layers],
                    'color_names': [layer.name for layer in color_layers],
                }
                vertex_maps[material_index] = {}
            geometry = grouped[material_index]
            vertex_map = vertex_maps[material_index]
            corners = list(triangle.loops)
            if reverse_winding:
                corners[1], corners[2] = corners[2], corners[1]
            for loop_index in corners:
                vertex_index = mesh.loops[loop_index].vertex_index
                used_vertices.add(vertex_index)
                position = checked_tuple(transform @ mesh.vertices[vertex_index].co, 'Position')
                local_normal = unchanged_normals.get(vertex_index)
                if local_normal is None:
                    local_normal = get_corner_normal(mesh, loop_index, triangle.polygon_index)
                normal = normal_matrix @ local_normal
                if normal.length_squared:
                    normal.normalize()
                normal = checked_tuple(normal, 'Normal')
                if source_tangents:
                    source_tangent = source_tangents[vertex_index]
                    original_tangent = Vector(source_tangent[:3])
                    tangent_vector = linear @ original_tangent
                    if tangent_vector.length_squared and tangent_vector.length != original_tangent.length:
                        tangent_vector *= original_tangent.length / tangent_vector.length
                    tangent = checked_tuple((*tangent_vector, source_tangent[3] * (-1.0 if reverse_winding else 1.0)), 'Tangent')
                elif have_tangents:
                    tangent_vector = linear @ mesh.loops[loop_index].tangent
                    tangent_vector.normalize()
                    tangent = checked_tuple((*tangent_vector, mesh.loops[loop_index].bitangent_sign * (-1.0 if reverse_winding else 1.0)), 'Tangent')
                else:
                    tangent_vector = get_corner_normal(mesh, loop_index, triangle.polygon_index).orthogonal().normalized()
                    tangent_vector = (linear @ tangent_vector).normalized()
                    tangent = checked_tuple((*tangent_vector, 1.0), 'Tangent')
                uvs = tuple(checked_tuple(layer.data[loop_index].uv, 'UV') for layer in current_uv_layers)
                colors = tuple(checked_tuple(get_color_value(layer, vertex_index, loop_index), 'Color') for layer in color_layers)
                if vertex_index not in point_attributes:
                    point_attributes[vertex_index] = point_attribute_values(mesh, vertex_index)
                attributes = point_attributes[vertex_index]
                # A shared vertex needs its own entry when its corner data differs.
                key = (vertex_index, position, normal, uvs, colors, attributes)
                if use_tangents:
                    key += (tangent,)
                export_index = vertex_map.get(key)
                if export_index is None:
                    export_index = len(geometry['vertices'])
                    vertex_map[key] = export_index
                    geometry['vertices'].append({
                        'source_index': vertex_index,
                        'position': position,
                        'normal': normal,
                        'tangent': tangent,
                        'uvs': uvs,
                        'colors': colors,
                        'attributes': dict(attributes),
                    })
                geometry['indices'].append(export_index)
        # Loose vertices have no face corners. Keep their positions and use
        # neutral UV and color values for the missing corner data.
        first = grouped[sorted(grouped)[0]]
        first['loose_vertex_count'] = 0
        for vertex in mesh.vertices:
            if vertex.index in used_vertices:
                continue
            normal = normal_matrix @ vertex.normal
            if normal.length_squared:
                normal.normalize()
            else:
                normal = normal_matrix @ type(vertex.co)((0.0, 0.0, 1.0))
                normal.normalize()
            tangent = normal.orthogonal().normalized()
            colors = tuple(checked_tuple(get_color_value(layer, vertex.index, 0), 'Color') if getattr(layer, 'domain', 'CORNER') == 'POINT' else (1.0, 1.0, 1.0, 1.0) for layer in color_layers)
            first['vertices'].append({
                'source_index': vertex.index,
                'position': checked_tuple(transform @ vertex.co, 'Position'),
                'normal': checked_tuple(normal, 'Normal'),
                'tangent': checked_tuple((*tangent, 1.0), 'Tangent'),
                'uvs': tuple((0.0, 0.0) for name in first['uv_names']),
                'colors': colors,
                'attributes': dict(point_attribute_values(mesh, vertex.index)),
            })
            first['loose_vertex_count'] += 1
        return [grouped[index] for index in sorted(grouped)]
    finally:
        # Free the evaluated mesh when the export is finished.
        evaluated.to_mesh_clear()
