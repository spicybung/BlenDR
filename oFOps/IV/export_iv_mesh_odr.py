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

# BlenDR - GTA IV OpenIV openFormats drawable export
# Copyright (C) 2024-2025 SpicyBung
# SPDX-License-Identifier: GPL-3.0-or-later

import math
import os
import re
import struct

import bpy
from bpy.props import BoolProperty, StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ExportHelper

from .iv_export_geometry import collect_indexed_geometry
from .iv_skeleton_export import get_armature, make_skeleton, vertex_influences
from ...REops.IV.wdr_material import load_default_shader_description, validate_source_material

LOD_NAMES = ('high', 'med', 'low', 'vlow')


from ...oFLib.IV.iv_openformat_lights import serialize_light_file
from ...REops.IV.effects import collect_lights

def format_vector(values):
    return ' '.join(f'{float(value):.8f}' for value in values)


def safe_name(name):
    cleaned = re.sub(r'[^A-Za-z0-9_.-]+', '_', name).strip('.')
    return cleaned or 'drawable'


def get_lod(obj):
    value = obj.get('openiv_lod', None)
    if value is None and 'blendr_lod' in obj:
        try:
            index = int(obj['blendr_lod'])
            if 0 <= index < len(LOD_NAMES):
                return LOD_NAMES[index]
        except (ValueError, TypeError):
            raise ValueError(f"Invalid LOD on {obj.name}")
        raise ValueError(f"Invalid LOD on {obj.name}")
    if value is not None:
        name = str(value).lower()
        if name in LOD_NAMES:
            return name
        raise ValueError(f"Invalid LOD on {obj.name}: {value}")
    name = obj.name.lower()
    for lod in ('vlow', 'med', 'low', 'high'):
        if name.endswith('_' + lod):
            return lod
    return 'high'


def bounds_for_geometries(geometries):
    positions = [vertex['position'] for geometry in geometries for vertex in geometry['vertices']]
    if not positions:
        raise ValueError('Cannot calculate bounds for empty geometry')
    minimum = tuple(min(position[axis] for position in positions) for axis in range(3))
    maximum = tuple(max(position[axis] for position in positions) for axis in range(3))
    center = tuple((minimum[axis] + maximum[axis]) * 0.5 for axis in range(3))
    radius = math.sqrt(sum((maximum[axis] - center[axis]) ** 2 for axis in range(3)))
    return minimum, maximum, center, radius


def add_texture_sidecar(textures, preferred_name, data):
    if not data.startswith(b'DDS '):
        raise ValueError('Embedded IV texture does not contain packed DDS data')
    base = safe_name(preferred_name)
    filename = base + '.dds'
    suffix = 2
    while filename.casefold() in textures and textures[filename.casefold()]['data'] != data:
        filename = f'{base}_{suffix}.dds'
        suffix += 1
    textures[filename.casefold()] = {'filename': filename, 'data': data}
    return filename


def material_shader_line(material, output_name, textures):
    if material is None:
        return 'gta_default.sps default'
    line = str(material.get('openiv_shader_line', '')).strip()
    if line:
        if '\n' in line or '\r' in line or '{' in line or '}' in line:
            raise ValueError(f"Material {material.name} has an invalid OpenIV shader line")
        parts = line.split()
        # Copy every DDS used by the shader and keep all other parameters in place.
        for index in range(1, len(parts)):
            reference = parts[index]
            if not reference.lower().endswith('.dds'):
                continue
            nodes = []
            if material.use_nodes and material.node_tree:
                nodes = [node for node in material.node_tree.nodes if node.type == 'TEX_IMAGE' and
                         node.image is not None and node.get('openiv_texture_token_index') == index and
                         node.get('openiv_texture_reference', reference) == reference]
                # Older BlenDR imports only marked the default diffuse texture.
                if not nodes and index == 1 and parts[0].lower() == 'gta_default.sps':
                    nodes = [node for node in material.node_tree.nodes if node.type == 'TEX_IMAGE' and
                             node.image is not None and node.get('openiv_diffuse_texture')]
            if len(nodes) > 1:
                raise ValueError(f"Material {material.name} has ambiguous texture nodes for parameter {index}")
            if nodes:
                image = nodes[0].image
                if image.is_dirty:
                    raise ValueError(f"Save the edited texture {image.name} before OpenFormats export")
                if image.packed_file:
                    data = bytes(image.packed_file.data)
                else:
                    with open(bpy.path.abspath(image.filepath), 'rb') as stream:
                        data = stream.read()
                name = os.path.splitext(image.name)[0]
            else:
                directory = material.get('openiv_shader_source_directory', '')
                if not directory:
                    raise ValueError(f"Material {material.name} needs its referenced DDS texture: {reference}")
                image_path = os.path.normpath(os.path.join(directory, reference.replace('\\', os.sep)))
                with open(image_path, 'rb') as stream:
                    data = stream.read()
                name = os.path.splitext(os.path.basename(image_path))[0]
            filename = add_texture_sidecar(textures, name, data)
            parts[index] = output_name + '\\' + filename
        return ' '.join(parts)
    if material.get('blendr_source_material'):
        source = validate_source_material(material, allow_embedded=True)
        expected = load_default_shader_description()
        for index, values in source['constants'].items():
            defaults = expected[index]['values']
            fmt = '<' + str(len(values)) + 'f'
            if struct.pack(fmt, *values) != struct.pack(fmt, *defaults):
                raise ValueError(
                    f"Material {material.name} has non-default IV shader constants that "
                    "the OpenFormats default shader line cannot represent"
                )
        texture = source['texture_name'].replace('\\', '/').rsplit('/', 1)[-1]
        texture = os.path.splitext(texture)[0]
        if not texture or any(character.isspace() for character in texture):
            raise ValueError(f"Material {material.name} has an invalid OpenFormats texture name")
        if source['embedded']:
            nodes = []
            if material.use_nodes and material.node_tree:
                nodes = [node for node in material.node_tree.nodes
                         if node.type == 'TEX_IMAGE' and node.image is not None and
                         node.get('blendr_parameter_index') == source['texture_parameter_index']]
            if len(nodes) != 1 or nodes[0].image.packed_file is None:
                raise ValueError(f"Material {material.name} needs its packed embedded DDS image")
            data = bytes(nodes[0].image.packed_file.data)
            filename = add_texture_sidecar(textures, texture, data)
            return 'gta_default.sps ' + output_name + '\\' + filename
        return 'gta_default.sps ' + texture
    texture_name = None
    if material.use_nodes and material.node_tree:
        for node in material.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and node.image is not None:
                texture_name = os.path.splitext(os.path.basename(node.image.filepath or node.image.name))[0]
                break
    return 'gta_default.sps ' + safe_name(texture_name or material.name)


def serialize_mesh(geometries, skinned=False):
    lines = ['Version 11 13', '{', '\tSkinned ' + ('1' if skinned else '0')]
    if not skinned:
        bounds = [bounds_for_geometries([geometry]) for geometry in geometries]
        lines.extend([f'\tBounds {len(bounds) + (1 if len(bounds) > 1 else 0)}', '\t{'])
        if len(bounds) > 1:
            _, _, center, radius = bounds_for_geometries(geometries)
            lines.append('\t\t' + format_vector((*center, radius)))
        for _, _, center, radius in bounds:
            lines.append('\t\t' + format_vector((*center, radius)))
        lines.append('\t}')
    for geometry in geometries:
        vertices = geometry['vertices']
        indices = geometry['indices']
        if len(vertices) > 65535:
            raise ValueError('A material geometry exceeds the IV 65,535 vertex limit; split the mesh first')
        uv_limit = 2 if skinned else 6
        if len(geometry['uv_names']) > uv_limit:
            raise ValueError(f'IV openFormats supports at most {uv_limit} UV layers for this mesh')
        if len(geometry['color_names']) > 1:
            raise ValueError('IV openFormats stores one color layer; remove extra color layers before exporting')
        lines.extend([f"\tMtl {geometry['shader_index']}", '\t{', '\t\tPrim 0', '\t\t{',
                      f'\t\t\tIdx {len(indices)}', '\t\t\t{'])
        for index in range(0, len(indices), 15):
            lines.append('\t\t\t\t' + ' '.join(str(value) for value in indices[index:index + 15]))
        lines.extend(['\t\t\t}', f'\t\t\tVerts {len(vertices)}', '\t\t\t{'])
        for vertex in vertices:
            color = vertex['colors'][0] if vertex['colors'] else (1.0, 1.0, 1.0, 1.0)
            channels = [max(0, min(255, round(value * 255.0))) for value in color]
            color_text = ' '.join(str(channels[index]) for index in (2, 1, 0, 3))
            uvs = list(vertex['uvs'])
            uvs.extend([(0.0, 0.0)] * (uv_limit - len(uvs)))
            fields = [format_vector(vertex['position']), format_vector(vertex['normal'])]
            if skinned:
                weights = tuple(vertex['skin_weights'])
                indices = tuple(vertex['skin_indices'])
                weights += (0.0,) * (4 - len(weights))
                indices += (0,) * (4 - len(indices))
                fields.extend([format_vector(weights), ' '.join(str(index) for index in indices)])
            fields.extend([color_text, format_vector(vertex['tangent'])])
            fields.extend(format_vector(uv) for uv in uvs)
            lines.append('\t\t\t\t' + ' / '.join(fields))
        lines.extend(['\t\t\t}', '\t\t}', '\t}'])
    lines.append('}')
    return '\n'.join(lines) + '\n'


def collect_skinned_geometry(context, obj, rig, index_by_name, include_tangents=True, allow_unweighted=False,
                             material_uv_counts=None, material_tangents=None):
    for modifier in obj.modifiers:
        if modifier.show_viewport and modifier.type != 'ARMATURE':
            raise ValueError(f'Apply the {modifier.name} modifier on {obj.name} before skin export')
    if abs(rig.matrix_world.determinant()) < 1e-12:
        raise ValueError(f'The armature {rig.name} has a singular transform')
    local_matrix = rig.matrix_world.inverted() @ obj.matrix_world
    temporary = obj.copy()
    try:
        temporary.parent = None
        for constraint in list(temporary.constraints):
            temporary.constraints.remove(constraint)
        for modifier in list(temporary.modifiers):
            temporary.modifiers.remove(modifier)
        temporary.animation_data_clear()
        context.scene.collection.objects.link(temporary)
        temporary.matrix_world = local_matrix
        context.view_layer.update()
        geometries = collect_indexed_geometry(temporary, context.evaluated_depsgraph_get(), include_tangents=include_tangents,
                                              material_uv_counts=material_uv_counts, material_tangents=material_tangents)
        for geometry in geometries:
            for vertex in geometry['vertices']:
                indices, weights = vertex_influences(obj, vertex['source_index'], index_by_name,
                                                      allow_unweighted=allow_unweighted)
                vertex['skin_indices'] = indices
                vertex['skin_weights'] = weights
        return geometries
    finally:
        bpy.data.objects.remove(temporary, do_unlink=True)


def prepare_export(context, objects, output_name):
    rigs = [get_armature(obj) for obj in objects]
    used_rigs = {rig for rig in rigs if rig is not None}
    if len(used_rigs) > 1 or (used_rigs and any(rig is None for rig in rigs)):
        raise ValueError('Export meshes with one shared armature, or export static meshes separately')
    rig = next(iter(used_rigs)) if used_rigs else None
    skeleton = make_skeleton(rig) if rig else None
    shaders = []
    shader_lookup = {}
    meshes = []
    textures = {}
    used_filenames = set()
    for obj in sorted(objects, key=lambda item: item.name):
        if not rig and (obj.get('blendr_has_skin_data') or
                        (obj.parent and obj.parent.type == 'ARMATURE') or
                        any(modifier.type == 'ARMATURE' for modifier in obj.modifiers)):
            raise ValueError(f"{obj.name} has skin data but no armature for IV openFormats export")
        lod = get_lod(obj)
        if rig:
            geometries = collect_skinned_geometry(context, obj, rig, skeleton['index_by_name'])
        else:
            geometries = collect_indexed_geometry(obj, context.evaluated_depsgraph_get())
        for geometry in geometries:
            for vertex in geometry['vertices']:
                if not rig and any(name.startswith('blendr_blend_weights_') for name in vertex['attributes']):
                    raise ValueError(f"{obj.name} contains skin weights but has no armature")
            index = geometry['material_index']
            material = obj.material_slots[index].material if index < len(obj.material_slots) else None
            key = material.as_pointer() if material else 0
            if key not in shader_lookup:
                shader_lookup[key] = len(shaders)
                shaders.append(material_shader_line(material, output_name, textures))
            geometry['shader_index'] = shader_lookup[key]
        base = safe_name(obj.name)
        candidate = base + '.mesh'
        suffix = 2
        while candidate.lower() in used_filenames:
            candidate = f'{base}_{suffix}.mesh'
            suffix += 1
        used_filenames.add(candidate.lower())
        distance = float(obj.get('openiv_lod_distance', 9999.0))
        if not math.isfinite(distance) or distance < 0:
            raise ValueError(f"Invalid LOD distance on {obj.name}")
        bone_id = obj.get('openiv_bone_id', 0)
        if isinstance(bone_id, bool) or not isinstance(bone_id, int):
            raise ValueError(f"Invalid OpenIV bone ID on {obj.name}")
        meshes.append({'filename': candidate, 'lod': lod, 'distance': distance, 'bone_id': bone_id,
                       'geometries': geometries, 'content': serialize_mesh(geometries, bool(rig))})
    all_geometries = [geometry for mesh in meshes for geometry in mesh['geometries']]
    minimum, maximum, center, radius = bounds_for_geometries(all_geometries)
    lines = ['Version 110 12', 'shadinggroup', '{', f'\tShaders {len(shaders)}', '\t{']
    lines.extend('\t\t' + shader for shader in shaders)
    lines.extend(['\t}', '}'])
    if skeleton:
        lines.extend(['skel', '{', f'\tskel {output_name}\\{output_name}.skel', '}'])
    lines.extend(['lodgroup', '{'])
    for lod in LOD_NAMES:
        entries = [mesh for mesh in meshes if mesh['lod'] == lod]
        if not entries:
            lines.append(f'\t{lod} none 9999.00000000')
            continue
        # The final distance belongs to the whole LOD, so reject disagreements.
        distances = {entry['distance'] for entry in entries}
        if len(distances) != 1:
            raise ValueError(f"All {lod} objects must have the same LOD distance")
        refs = ' '.join(f"{output_name}\\{entry['filename']} {entry['bone_id']}" for entry in entries)
        lines.append(f'\t{lod} {len(entries)} {refs} {entries[0]["distance"]:.8f}')
    lines.extend(['\tcenter ' + format_vector(center), '\tAABBMin ' + format_vector(minimum),
                  '\tAABBMax ' + format_vector(maximum), f'\tradius {radius:.8f}', '}'])
    return '\n'.join(lines) + '\n', meshes, list(textures.values()), skeleton


class ExportODR(Operator, ExportHelper):
    bl_idname = 'export_scene.odr'
    bl_label = 'Export OpenIV ODR'
    filename_ext = '.odr'
    filter_glob: StringProperty(default='*.odr', options={'HIDDEN'})

    def execute(self, context):
        objects = [obj for obj in context.selected_objects if obj.type == 'MESH']
        if not objects:
            self.report({'ERROR'}, 'Select at least one mesh object')
            return {'CANCELLED'}
        filepath = self.filepath
        if not filepath.lower().endswith('.odr'):
            filepath += '.odr'
        output_name = safe_name(os.path.splitext(os.path.basename(filepath))[0])
        try:
            descriptor, meshes, textures, skeleton = prepare_export(context, objects, output_name)
            selected_lights = [obj for obj in context.selected_objects if obj.type == 'LIGHT']
            if any(not obj.get('blendr_iv_light') for obj in selected_lights):
                raise ValueError('Add the IV light settings to selected lights before exporting.')
            light_objects = {obj.as_pointer(): obj for obj in selected_lights}
            for obj in objects:
                for collection in obj.users_collection:
                    if collection.get('blendr_iv_light_error'):
                        raise ValueError(collection['blendr_iv_light_error'])
                    if collection.get('blendr_iv_odr') or (collection.get('blendr_game') == 'IV' and 'blendr_offset' in collection):
                        for light in collection.objects:
                            if light.type == 'LIGHT' and light.get('blendr_iv_light'):
                                light_objects[light.as_pointer()] = light
            rig = get_armature(objects[0]) if skeleton else None
            records = collect_lights(light_objects.values(), rig.matrix_world.inverted() if rig else None)
            light_text = serialize_light_file(records) if records else None
            if light_text is not None:
                descriptor += 'light\n{\n\tlight ' + output_name + '\\' + output_name + '.light\n}\n'
            mesh_directory = os.path.join(os.path.dirname(filepath), output_name)
            os.makedirs(mesh_directory, exist_ok=True)
            if light_text is not None:
                with open(os.path.join(mesh_directory, output_name + '.light'), 'w', encoding='utf-8', newline='\n') as stream:
                    stream.write(light_text)
            if skeleton:
                with open(os.path.join(mesh_directory, output_name + '.skel'), 'w', encoding='utf-8', newline='\n') as stream:
                    stream.write(skeleton['text'])
            for texture in textures:
                with open(os.path.join(mesh_directory, texture['filename']), 'wb') as stream:
                    stream.write(texture['data'])
            for mesh in meshes:
                with open(os.path.join(mesh_directory, mesh['filename']), 'w', encoding='utf-8', newline='\n') as stream:
                    stream.write(mesh['content'])
            with open(filepath, 'w', encoding='utf-8', newline='\n') as stream:
                stream.write(descriptor)
        except (OSError, ValueError, RuntimeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.report({'INFO'}, f'Exported ODR and {len(meshes)} mesh file(s)')
        return {'FINISHED'}


def menu_func_export(self, context):
    self.layout.operator(ExportODR.bl_idname, text='OpenIV openFormat Drawable (.odr)')


def register():
    bpy.utils.register_class(ExportODR)


def unregister():
    bpy.utils.unregister_class(ExportODR)
