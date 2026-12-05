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

import json
import math
import os
import tempfile

import bpy
from bpy.props import StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ExportHelper

from ...RELib.IV.wdr import read_drawable
from ...RELib.IV.resource import read_resource
from ...RELib.IV.shader_metadata import make_default_shader, validate_shader_description
from ...RELib.IV.wdr import write_drawable
from ...oFOps.IV.iv_export_geometry import collect_indexed_geometry
from ...oFOps.IV.iv_skeleton_export import get_armature
from ...oFOps.IV.export_iv_mesh_odr import collect_skinned_geometry
from . import wdr_properties
from .effects import collect_lights
from .wdr_geometry import split_geometry
from .wdr_skin import prepare_skin_rig, collect_rigid_geometry
from .material_identity import source_material_identity
from . import material_authoring


DETAIL_LEVELS = {'high': 0, 'med': 1, 'medium': 1, 'low': 2, 'vlow': 3,
                 '0': 0, '1': 1, '2': 2, '3': 3}
WDR_VERTEX_LIMIT = 65535


#######################################################
def shader_identity(value):
    if isinstance(value, dict):
        return tuple((key, shader_identity(item)) for key, item in sorted(value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(shader_identity(item) for item in value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    if isinstance(value, float):
        return value.hex()
    return value


#######################################################
def keep_source_layer_slots(obj, geometry):
    source = obj.data.get('blendr_vertex_format')
    if not source or source == '{}':
        return
    try:
        semantics = [int(item['semantic']) for item in json.loads(source)['elements']]
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError('{} has invalid source vertex metadata.'.format(obj.name)) from error
    for key, first, last, base in (('uv', 6, 13, 'UVMap'), ('color', 4, 5, 'Color')):
        names = geometry[key + '_names']
        slots = [value for value in semantics if first <= value <= last]
        if not names:
            continue
        # Imported layer names include their original slot when it is not zero.
        original = {base if slot == first else '{}_{}'.format(base, slot - first): slot for slot in slots}
        if all(name in original for name in names):
            chosen = [original[name] for name in names]
        elif len(names) == len(slots):
            chosen = slots
        else:
            raise ValueError('{} has changed {} layers; their original slots cannot be identified.'.format(obj.name, key))
        if chosen != sorted(set(chosen)):
            raise ValueError('{} has reordered {} layers; restore their original order before exporting.'.format(obj.name, key))
        geometry[key + '_semantics'] = chosen


#######################################################
# Use the shader data stored on an imported material.
#######################################################
def material_shader(material):
    if material.get('blendr_iv_material_settings'):
        if not material.get('blendr_iv_layout_confirmed', False):
            raise ValueError('Choose and apply the UV and tangent settings for {}.'.format(material.name))
        return material_authoring.read_authored_material(material)
    source = material.get('blendr_source_material')
    if source:
        description = validate_shader_description(source)
        if 'shader_flags' not in description:
            raise ValueError('The shader flags are missing on {}. Reimport its source model.'.format(material.name))
        for reference in description.get('texture_references', []):
            if reference.get('embedded'):
                continue
            if not material.use_nodes or material.node_tree is None:
                continue
            expected = reference.get('texture_name', '')
            for node in material.node_tree.nodes:
                if (node.type != 'TEX_IMAGE' or node.get('blendr_parameter_index') != reference['parameter_index']
                        or node.image is None):
                    continue
                actual = node.image.get('blendr_texture_name') or node.image.name
                actual = os.path.splitext(str(actual).replace('\\', '/').split('/')[-1])[0]
                if actual.casefold() != str(expected).casefold():
                    raise ValueError('The texture on {} has changed. Reimport the source or restore its texture.'.format(material.name))
        from .write_embedded_texture import prepare_embedded_images
        return prepare_embedded_images(material, description)
    if material.get('openiv_shader_line') or material.get('blendr_shader_name'):
        from .openformat_wdr_material import openformat_shader
        return openformat_shader(material)[0]
    settings = material.blendr_wdr_drawable
    if settings.embed_bump_texture or settings.embed_specular_texture or settings.embed_environment_texture:
        raise ValueError('The default shader only uses a diffuse texture.')
    if settings.shader_category != 'general' or settings.shaders_general != 'gta_default.sps':
        raise ValueError('Only the default shader can be created for a new WDR material.')
    name = settings.diffuse_texture_name.strip()
    diffuse_image = None
    if material.use_nodes and material.node_tree:
        for link in material.node_tree.links:
            is_surface = (link.from_node.type == 'BSDF_PRINCIPLED' and link.to_node.type == 'OUTPUT_MATERIAL'
                          and link.to_socket.name == 'Surface')
            is_diffuse = (link.from_node.type == 'TEX_IMAGE' and link.to_node.type == 'BSDF_PRINCIPLED'
                          and link.to_socket.name == 'Base Color')
            if not (is_surface or is_diffuse):
                raise ValueError('The material {} has unsupported node connections.'.format(material.name))
            if is_diffuse:
                if link.from_node.image is None:
                    raise ValueError('The diffuse texture on {} has no image.'.format(material.name))
                diffuse_image = link.from_node.image
                image_name = link.from_node.image.get('blendr_texture_name') or link.from_node.image.name
                node_name = os.path.splitext(str(image_name).replace('\\', '/').split('/')[-1])[0]
                if name and node_name.casefold() != name.casefold():
                    raise ValueError('The texture name and image on {} do not match.'.format(material.name))
                name = node_name
    description = make_default_shader(name)
    if settings.embed_diffuse_texture:
        if diffuse_image is None or not diffuse_image.packed_file:
            raise ValueError('Choose and pack a DDS image connected to the diffuse color.')
        if diffuse_image.is_dirty:
            raise ValueError('Save and pack the edited image before exporting.')
        from .openformat_wdr_material import read_openformat_dds
        data = bytes(diffuse_image.packed_file.data)
        metadata = read_openformat_dds(material, 2, data=data)
        pixels = data[128:]
        if diffuse_image.get('blendr_alpha_preview'):
            if metadata['format_code'] != 21 or any(value != 255 for channel in range(3) for value in pixels[channel::4]):
                raise ValueError('The alpha preview has colour data that cannot be saved in A8.')
            pixels = pixels[3::4]
            metadata['format_code'] = 28
            metadata['row_stride'] = metadata['width']
        reference = description['texture_references'][0]
        reference.update(metadata)
        reference['embedded'] = True
        reference['pixel_data'] = pixels
    return description


#######################################################
def source_uses_tangent(obj):
    authored_tangent = any(slot.material and slot.material.get('blendr_iv_material_settings') and
                           slot.material.get('blendr_iv_has_tangent', False) for slot in obj.material_slots)
    source = obj.data.get('blendr_vertex_format')
    # OpenFormats has a fixed mesh layout rather than an IV vertex declaration.
    if obj.get('openiv_lod') and (not source or source == '{}'):
        from .openformat_wdr_material import openformat_shader
        return authored_tangent or any(openformat_shader(slot.material)[1]['has_tangent']
                   for slot in obj.material_slots
                   if slot.material and slot.material.get('openiv_shader_line'))
    if not source:
        return authored_tangent
    try:
        declaration = json.loads(source)
        elements = declaration['elements']
        semantics = [int(item['semantic']) for item in elements]
        types = {int(item['semantic']): int(item['type']) for item in elements}
    except (TypeError, ValueError, KeyError) as error:
        raise ValueError('{} has invalid source vertex metadata.'.format(obj.name)) from error
    supported = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14}
    if any(value not in supported for value in semantics):
        raise ValueError('{} uses vertex attributes not yet supported by the new WDR exporter.'.format(obj.name))
    for semantic in semantics:
        expected = 6 if semantic in (0, 3) else 9 if semantic in (1, 2, 4, 5) else 7 if semantic == 14 else 5
        if types[semantic] != expected:
            raise ValueError('{} uses a vertex format not yet supported by the new WDR exporter.'.format(obj.name))
    if 0 not in semantics or 3 not in semantics:
        raise ValueError('{} has no supported source position or normal.'.format(obj.name))
    return authored_tangent or 14 in semantics


#######################################################
def collect_drawable_lights(context, meshes, reference_matrix=None):
    lights = [obj for obj in context.selected_objects if obj.type == 'LIGHT']
    if any(not obj.get('blendr_iv_light') for obj in lights):
        raise ValueError('Add the IV light settings to selected lights before exporting.')
    result = {obj.as_pointer(): obj for obj in lights}
    for obj in meshes:
        for collection in obj.users_collection:
            if collection.get('blendr_iv_light_error'):
                raise ValueError(str(collection['blendr_iv_light_error']))
            if collection.get('blendr_iv_odr') or (collection.get('blendr_game') == 'IV' and 'blendr_offset' in collection):
                for light in collection.objects:
                    if light.type == 'LIGHT' and light.get('blendr_iv_light'):
                        result[light.as_pointer()] = light
    return collect_lights(result.values(), reference_matrix)


#######################################################
# Export selected meshes without changing the scene.
#######################################################
class EXPORT_OT_wdr(Operator, ExportHelper):
    bl_idname = 'export_scene.blendr_wdr'
    bl_label = 'Export RAGE IV Drawable'
    filename_ext = '.wdr'
    filter_glob: StringProperty(default='*.wdr', options={'HIDDEN'})

    def draw(self, context):
        self.layout.label(text='Meshes, imported skeletons, shaders and lights')

    def execute(self, context):
        objects = [obj for obj in context.selected_objects if obj.type == 'MESH']
        if not objects or any(obj.type not in {'MESH', 'ARMATURE', 'LIGHT'} for obj in context.selected_objects):
            self.report({'ERROR'}, 'Select meshes, their armature and any drawable lights.')
            return {'CANCELLED'}
        temp_path = None
        try:
            object_rigs = [get_armature(obj) for obj in objects]
            rigs = {rig for rig in object_rigs if rig is not None}
            if len(rigs) > 1 or (rigs and any(rig is None for rig in object_rigs)):
                raise ValueError('Select meshes using one shared armature, or export static meshes separately.')
            rig = next(iter(rigs)) if rigs else None
            prepared = prepare_skin_rig(rig) if rig else None
            if rig and abs(rig.matrix_world.determinant()) < 1e-12:
                raise ValueError('The armature has a singular transform.')
            light_records = collect_drawable_lights(context, objects, rig.matrix_world.inverted() if rig else None)
            geometries = []
            shaders = []
            shader_indices = {}
            groups = []
            lod_distances = [None] * 4
            depsgraph = context.evaluated_depsgraph_get()
            for obj in objects:
                if rig is None and (obj.get('blendr_has_skin_data') or obj.get('blendr_has_skeleton_data') or
                                    any(modifier.type == 'ARMATURE' for modifier in obj.modifiers)):
                    raise ValueError('{} has skin or skeleton data but no usable armature.'.format(obj.name))
                value = str(obj.get('openiv_lod', obj.get('blendr_lod', 'high'))).lower()
                if value not in DETAIL_LEVELS:
                    raise ValueError('{} has an invalid detail level.'.format(obj.name))
                lod = DETAIL_LEVELS[value]
                distance = float(obj.get('blendr_lod_distance', obj.get('openiv_lod_distance', 9999.0)))
                if not math.isfinite(distance) or distance < 0:
                    raise ValueError('{} has an invalid draw distance.'.format(obj.name))
                if lod_distances[lod] is not None and lod_distances[lod] != distance:
                    raise ValueError('Meshes in the same detail level have different draw distances.')
                lod_distances[lod] = distance
                model_index = int(obj.get('blendr_model_index', 0))
                if model_index < 0:
                    raise ValueError('{} has an invalid model number.'.format(obj.name))
                model_key = (str(obj.get('blendr_source', '')), str(obj.get('blendr_name', '')), model_index)
                evaluated = obj.evaluated_get(depsgraph)
                slots = [slot.material for slot in evaluated.material_slots]
                tangent = source_uses_tangent(obj)
                uv_counts = {}
                tangents = {}
                for index, slot_material in enumerate(slots):
                    if slot_material is None:
                        continue
                    slot_material = getattr(slot_material, 'original', slot_material)
                    if slot_material.get('blendr_iv_material_settings'):
                        uv_counts[index] = int(slot_material.get('blendr_iv_uv_count', 1))
                        tangents[index] = bool(slot_material.get('blendr_iv_has_tangent', False))
                    elif slot_material.get('openiv_shader_line') and not slot_material.get('blendr_source_material'):
                        from .openformat_wdr_material import openformat_shader
                        definition = openformat_shader(slot_material)[1]
                        uv_counts[index] = definition['uv_count']
                        tangents[index] = definition['has_tangent']
                tangent = tangent or any(tangents.values())
                weighted = bool(rig and (obj.get('blendr_model_skinned') or obj.get('blendr_has_skin_data') or
                                (obj.vertex_groups and any(modifier.type == 'ARMATURE' and modifier.show_viewport
                                                           for modifier in obj.modifiers))))
                if weighted:
                    collected = collect_skinned_geometry(context, obj, rig, prepared['index_by_name'],
                                                         include_tangents=tangent, allow_unweighted=True,
                                                         material_uv_counts=uv_counts, material_tangents=tangents)
                elif rig:
                    collected = collect_rigid_geometry(context, obj, rig, include_tangents=tangent,
                                                       material_uv_counts=uv_counts, material_tangents=tangents)
                else:
                    collected = collect_indexed_geometry(obj, depsgraph, include_tangents=tangent,
                                                         material_uv_counts=uv_counts, material_tangents=tangents)
                for geometry in collected:
                    slot = geometry['material_index']
                    if slot >= len(slots) or slots[slot] is None:
                        raise ValueError('{} has a geometry part without a material.'.format(obj.name))
                    material = slots[slot]
                    material = getattr(material, 'original', material)
                    if material.get('blendr_iv_material_settings'):
                        count = int(material.get('blendr_iv_uv_count', 1))
                        if not 1 <= count <= 8 or len(geometry['uv_names']) < count:
                            raise ValueError('{} needs the UV maps specified by its IV material.'.format(obj.name))
                        geometry['uv_names'] = geometry['uv_names'][:count]
                        for vertex in geometry['vertices']:
                            vertex['uvs'] = vertex['uvs'][:count]
                    if material.get('openiv_shader_line') and not material.get('blendr_source_material'):
                        # OpenFormats stores six UV fields even when the shader uses fewer.
                        from .openformat_wdr_material import openformat_shader
                        definition = openformat_shader(material)[1]
                        count = definition['uv_count']
                        if len(geometry['uv_names']) < count:
                            raise ValueError('{} does not have the UV maps required by its shader.'.format(obj.name))
                        geometry['uv_names'] = geometry['uv_names'][:count]
                        for vertex in geometry['vertices']:
                            vertex['uvs'] = vertex['uvs'][:count]
                    description = material_shader(material)
                    identity = (source_material_identity(obj, material), shader_identity(description))
                    if identity not in shader_indices:
                        shader_indices[identity] = len(shaders)
                        shaders.append(description)
                    shader_index = shader_indices[identity]
                    keep_source_layer_slots(obj, geometry)
                    geometry['has_tangent'] = tangents.get(slot, tangent)
                    geometry['skinned'] = weighted
                    bone = int(obj.get('blendr_model_bone_index', 0))
                    if prepared:
                        if bone not in prepared['old_to_new']:
                            raise ValueError('{} has an invalid model bone number.'.format(obj.name))
                        bone = prepared['old_to_new'][bone]
                    geometry['model_bone_index'] = bone
                    if weighted and obj.get('blendr_bone_palette'):
                        try:
                            geometry['bone_palette'] = [prepared['old_to_new'][int(index)]
                                                        for index in obj['blendr_bone_palette']]
                        except (ValueError, KeyError, TypeError) as error:
                            raise ValueError('{} has an invalid source bone palette.'.format(obj.name)) from error
                    for part in split_geometry(geometry, WDR_VERTEX_LIMIT):
                        geometries.append(part)
                        groups.append((lod, model_key, shader_index))
            payload = write_drawable(geometries, shaders, groups, light_records, lod_distances, skeleton=prepared)
            path = os.path.abspath(self.filepath)
            handle, temp_path = tempfile.mkstemp(prefix='.blendr_wdr_', suffix='.wdr', dir=os.path.dirname(path))
            with os.fdopen(handle, 'wb') as stream:
                stream.write(payload)
            resource = read_resource(temp_path)
            for lod in sorted(set(group[0] for group in groups)):
                drawable = read_drawable(resource, lod=lod)
                parts = [geometry for geometry, group in zip(geometries, groups) if group[0] == lod]
                vertex_count = sum(len(part['vertices']) for part in parts)
                triangle_count = sum(len(part['indices']) // 3 for part in parts)
                if (len(drawable['geometries']) != len(parts) or
                        drawable['vertex_count'] != vertex_count or
                        drawable['triangle_count'] != triangle_count):
                    raise ValueError('The exported WDR did not retain all of its geometry.')
            os.replace(temp_path, path)
            temp_path = None
        except (ValueError, RuntimeError, OSError, TypeError, KeyError, OverflowError) as error:
            self.report({'ERROR'}, 'WDR export failed: {}'.format(error))
            return {'CANCELLED'}
        finally:
            if temp_path and os.path.exists(temp_path):
                os.unlink(temp_path)
        self.report({'INFO'}, 'Exported WDR drawable.')
        return {'FINISHED'}


#######################################################
def register():
    wdr_properties.register()
    material_authoring.register()
    bpy.utils.register_class(EXPORT_OT_wdr)


#######################################################
def unregister():
    bpy.utils.unregister_class(EXPORT_OT_wdr)
    material_authoring.unregister()
    wdr_properties.unregister()
