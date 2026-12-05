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
from pathlib import Path

import bpy
from bpy.props import EnumProperty, StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ImportHelper
from mathutils import Matrix, Quaternion, Vector

from ...RELib.RDR2.drawable import read_xml_file
from ...REutils import create_color_layer, set_vertex_normals, write_scalar_attribute
from ..IV.scene import new_data_list, remove_created_data, restore_selection, select_objects


DETAIL_LEVELS = (
    ('high', 'High', 'Import the highest detail model'),
    ('medium', 'Medium', 'Import the medium detail model'),
    ('low', 'Low', 'Import the low detail model'),
    ('very_low', 'Very Low', 'Import the lowest detail model'),
    ('all', 'All', 'Import all available detail levels'),
)


#######################################################
def get_child(element, name):
    return next((child for child in element.get('children', []) if child['name'] == name), None)


#######################################################
def get_text(element, name, default=''):
    child = get_child(element, name)
    return child.get('value', default) if child else default


#######################################################
def find_images(texture_name, source):
    found = [image for image in bpy.data.images if image.get('blendr_game') == 'RDR2' and
             str(image.get('blendr_texture_name', '')).casefold() == texture_name.casefold()]
    if len(found) == 1:
        return found[0], False
    if len(found) > 1:
        return None, False
    path = Path(source)
    base = path.name
    if base.lower().endswith('.xml'):
        base = base[:-4]
    base = Path(base).stem
    for folder in (path.parent / base, path.parent):
        if not folder.is_dir():
            continue
        matches = [item for item in folder.iterdir() if item.is_file() and
                   item.stem.casefold() == texture_name.casefold() and
                   item.suffix.lower() in ('.dds', '.png', '.tga', '.jpg', '.jpeg')]
        if len(matches) == 1:
            existing = set(bpy.data.images)
            image = bpy.data.images.load(str(matches[0]), check_existing=True)
            is_new = image not in existing
            if is_new:
                image['blendr_game'] = 'RDR2'
                image['blendr_texture_name'] = texture_name
                image.pack()
            return image, is_new
        if len(matches) > 1:
            return None, False
    return None, False


#######################################################
def create_material(shader, index, source, created):
    name = get_text(shader, 'Name', 'RDR2 Material {}'.format(index))
    material = bpy.data.materials.new(name=name)
    created['materials'].append(material)
    material['blendr_game'] = 'RDR2'
    material['blendr_shader_index'] = index
    material['blendr_rdr2_shader'] = json.dumps(shader, ensure_ascii=False)
    material.use_nodes = True
    parameters = get_child(shader, 'Parameters') or {}
    items = get_child(parameters, 'Items') or parameters
    principled = next((node for node in material.node_tree.nodes if node.type == 'BSDF_PRINCIPLED'), None)
    connected = False
    for entry in items.get('children', []):
        attributes = entry.get('attributes', {})
        if attributes.get('type', '').lower() != 'texture':
            continue
        parameter = attributes.get('name', 'Texture')
        texture_name = attributes.get('texture', '')
        node = material.node_tree.nodes.new('ShaderNodeTexImage')
        node.name = parameter
        node.label = parameter
        node['blendr_texture_name'] = texture_name
        if texture_name:
            image, is_new = find_images(texture_name, source)
            if image is not None:
                node.image = image
                if is_new:
                    created['images'].append(image)
        if principled and not connected and parameter.lower() in (
                'diffusetex', 'diffusesampler', 'diffusetexture',
                'diffusetexture_layer0', 'lyr0diffusetex'):
            material.node_tree.links.new(node.outputs['Color'], principled.inputs['Base Color'])
            connected = True
    return material


#######################################################
def create_rig(context, collection, name, bones, created):
    if not bones:
        return None
    if any(any(abs(value - 1.0) > 1e-5 for value in bone['scale']) for bone in bones):
        collection['blendr_rdr2_skeleton_warning'] = 'Scaled rest bones were retained as metadata; the rig was not created.'
        return None
    if any(sum(component * component for component in bone['rotation']) < 1e-20 for bone in bones):
        collection['blendr_rdr2_skeleton_warning'] = 'A bone has a zero rotation; the rig was not created.'
        return None
    if len({bone['name'] for bone in bones}) != len(bones):
        collection['blendr_rdr2_skeleton_warning'] = 'Bone names repeat; the rig was not created.'
        return None
    data = bpy.data.armatures.new(name + '_Skeleton')
    created['armatures'].append(data)
    rig = bpy.data.objects.new(name + '_Skeleton', data)
    created['objects'].append(rig)
    collection.objects.link(rig)
    rig['blendr_game'] = 'RDR2'
    context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        edits = []
        matrices = [None] * len(bones)
        for bone in bones:
            edit = data.edit_bones.new(bone['name'])
            edit.head = (0, 0, 0)
            edit.tail = (0, 0.05, 0)
            edits.append(edit)
        def bone_matrix(index):
            if matrices[index] is None:
                bone = bones[index]
                x, y, z, w = bone['rotation']
                rotation = Quaternion((w, x, y, z)).normalized().to_matrix().to_4x4()
                local = Matrix.Translation(bone['position']) @ rotation
                parent = bone['parent_index']
                matrices[index] = bone_matrix(parent) @ local if parent != -1 else local
            return matrices[index]
        for index, bone in enumerate(bones):
            if bone['parent_index'] != -1:
                edits[index].parent = edits[bone['parent_index']]
            edits[index].matrix = bone_matrix(index)
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
    for bone in bones:
        target = data.bones[bone['name']]
        target['blendr_rdr2_tag'] = int(bone['tag'])
        target['blendr_rdr2_index'] = int(bone['index'])
        target['blendr_rdr2_flags'] = bone['flags']
    rig.select_set(False)
    return rig


#######################################################
def create_groups(obj, geometry, bones, rig):
    vertices = geometry['vertices']
    fields = {field[0] for field in geometry['fields']}
    pairs = []
    for index in range(8):
        weights = 'blend_weights{}'.format(index)
        indices = 'blend_indices{}'.format(index)
        if (weights in fields) != (indices in fields):
            raise ValueError('Vertex weights and bone indices must appear together.')
        if weights in fields:
            pairs.append((weights, indices))
    if not pairs:
        if geometry['has_skin']:
            obj['blendr_rdr2_skin_warning'] = 'The model is marked as skinned but has no vertex weights.'
        elif rig:
            bone_index = geometry['model_bone_index']
            if not isinstance(bone_index, int) or not 0 <= bone_index < len(bones):
                obj['blendr_rdr2_skin_warning'] = 'The rigid model references an invalid bone.'
                return
            obj.parent = rig
            constraint = obj.constraints.new(type='COPY_TRANSFORMS')
            constraint.target = rig
            constraint.subtarget = bones[bone_index]['name']
            constraint.target_space = 'POSE'
            constraint.owner_space = 'LOCAL'
            modes = {item.identifier for item in constraint.bl_rna.properties['mix_mode'].enum_items}
            constraint.mix_mode = 'BEFORE_FULL' if 'BEFORE_FULL' in modes else 'BEFORE' if 'BEFORE' in modes else 'REPLACE'
        return
    tags = {}
    for bone in bones:
        tags.setdefault(int(bone['tag']), []).append(bone['name'])
    groups = {}
    mapping = geometry['bone_mapping']
    unresolved = set()
    for vertex_index, vertex in enumerate(vertices):
        for weights, indices in pairs:
            if len(vertex[weights]) != len(vertex[indices]):
                raise ValueError('Vertex weight and bone index counts differ.')
            for weight, index in zip(vertex[weights], vertex[indices]):
                if weight == 0:
                    continue
                if weight > 255:
                    raise ValueError('A vertex weight is outside the supported byte range.')
                if mapping:
                    if index >= len(mapping):
                        raise ValueError('A vertex index is outside its bone mapping.')
                    tag = mapping[index]
                    names = tags.get(tag, [])
                    name = names[0] if len(names) == 1 else 'BONE.{}'.format(tag)
                    if len(names) != 1:
                        unresolved.add(name)
                else:
                    name = bones[index]['name'] if index < len(bones) else 'BONE.{}'.format(index)
                    if index >= len(bones):
                        unresolved.add(name)
                group = groups.get(name)
                if group is None:
                    group = obj.vertex_groups.new(name=name)
                    groups[name] = group
                group.add([vertex_index], weight / 255.0, 'ADD')
    if rig:
        obj.parent = rig
        modifier = obj.modifiers.new(name='Armature', type='ARMATURE')
        modifier.object = rig
    if unresolved:
        obj['blendr_rdr2_skin_warning'] = 'Some vertex groups have no matching bone: ' + ', '.join(sorted(unresolved))


#######################################################
def create_geometry(collection, drawable, geometry, materials, bones, rig, created):
    name = '{}_{}_{}_{}'.format(drawable['name'], geometry['lod'], geometry['model_index'], geometry['geometry_index'])
    mesh = bpy.data.meshes.new(name)
    created['meshes'].append(mesh)
    mesh.from_pydata([vertex['position0'][:3] for vertex in geometry['vertices']], [], geometry['triangles'])
    mesh.update()
    if len(mesh.polygons) != len(geometry['triangles']):
        raise ValueError('Blender could not create all of the drawable triangles.')
    obj = bpy.data.objects.new(name, mesh)
    created['objects'].append(obj)
    collection.objects.link(obj)
    obj['blendr_game'] = 'RDR2'
    obj['blendr_rdr2_lod'] = geometry['lod']
    obj['blendr_rdr2_model_index'] = geometry['model_index']
    obj['blendr_rdr2_geometry_index'] = geometry['geometry_index']
    obj['blendr_rdr2_bone_index'] = int(geometry['bone_index'])
    obj['blendr_rdr2_model_bone_index'] = int(geometry['model_bone_index'])
    obj['blendr_rdr2_has_skin'] = bool(geometry['has_skin'])
    obj['blendr_rdr2_bone_mapping'] = geometry['bone_mapping']
    mesh['blendr_rdr2_semantics'] = geometry['semantics']
    mesh['blendr_rdr2_formats'] = geometry['formats']
    shader = geometry['shader_index']
    if not isinstance(shader, int) or shader < 0 or (materials and shader >= len(materials)):
        raise ValueError('The drawable geometry references an invalid shader.')
    if materials:
        mesh.materials.append(materials[shader])
    obj['blendr_rdr2_shader_index'] = shader
    fields = geometry['fields']
    vertices = geometry['vertices']
    for field, count, kind in fields:
        if field.startswith('uv'):
            layer = mesh.uv_layers.new(name='UVMap' + field[2:])
            for loop in mesh.loops:
                u, v = vertices[loop.vertex_index][field][:2]
                layer.data[loop.index].uv = (u, 1.0 - v)
        elif field.startswith('color'):
            layer = create_color_layer(mesh, 'Color' + field[5:])
            for loop in mesh.loops:
                layer.data[loop.index].color = tuple(value / 255.0 for value in vertices[loop.vertex_index][field])
        preserve_from = None
        if field.startswith(('normal', 'tangent', 'binormal', 'blend_weights', 'blend_indices')):
            preserve_from = 0
        elif field.startswith('position') and count > 3:
            preserve_from = 3
        elif field.startswith('uv') and count > 2:
            preserve_from = 2
        if preserve_from is not None:
            for component in range(preserve_from, count):
                values = [vertex[field][component] for vertex in vertices]
                if kind is int and any(value > 0x7fffffff for value in values):
                    raise ValueError('A vertex attribute is too large for Blender integer storage.')
                write_scalar_attribute(mesh, 'blendr_rdr2_{}_{}'.format(field, component),
                                       'INT' if kind is int else 'FLOAT', 'POINT', values)
    normal_fields = [field for field, count, kind in fields if field == 'normal0' and count >= 3]
    if normal_fields:
        normals = [Vector(vertex['normal0'][:3]) for vertex in vertices]
        if all(normal.length_squared > 1e-20 for normal in normals):
            for polygon in mesh.polygons:
                polygon.use_smooth = True
            set_vertex_normals(mesh, [normal.normalized() for normal in normals])
        else:
            obj['blendr_rdr2_normal_warning'] = 'Zero-length normals were not applied.'
    create_groups(obj, geometry, bones, rig)
    return obj


#######################################################
def import_drawables(context, drawables, lod):
    if context.mode != 'OBJECT':
        raise ValueError('Switch to Object Mode before importing.')
    selected = list(context.selected_objects)
    active = context.view_layer.objects.active
    created = new_data_list()
    count = 0
    try:
        for drawable in drawables:
            geometries = [geometry for geometry in drawable['geometries'] if lod == 'all' or geometry['lod'] == lod]
            if not geometries:
                continue
            collection = bpy.data.collections.new(drawable['name'])
            created['collections'].append(collection)
            context.scene.collection.children.link(collection)
            collection['blendr_game'] = 'RDR2'
            collection['blendr_rdr2_drawable_name'] = drawable['name']
            collection['blendr_rdr2_source'] = drawable['source']
            collection['blendr_rdr2_hash'] = drawable['hash']
            collection['blendr_rdr2_skeleton'] = json.dumps(drawable['bones'], ensure_ascii=False)
            for field in ('dictionary_index', 'fragment_index', 'fragment_part', 'fragment_group_name',
                          'fragment_bone_name', 'fragment_bone_tag'):
                if field in drawable and drawable[field] is not None:
                    collection['blendr_rdr2_' + field] = drawable[field]
            if drawable.get('fragment_part') in ('physics', 'cloth'):
                collection['blendr_rdr2_fragment_warning'] = 'This part was imported separately; attachment and physics were not reconstructed.'
            materials = [create_material(shader, index, drawable['source'], created)
                         for index, shader in enumerate(drawable['shaders'])]
            rig = create_rig(context, collection, drawable['name'], drawable['bones'], created)
            for geometry in geometries:
                create_geometry(collection, drawable, geometry, materials, drawable['bones'], rig, created)
                count += 1
        if not count:
            raise ValueError('No drawable geometry exists at the selected detail level.')
        select_objects(context, created['objects'])
        return count
    except Exception:
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        remove_created_data(created)
        restore_selection(context, selected, active)
        raise


#######################################################
class IMPORT_OT_rdr2_drawable_xml(Operator, ImportHelper):
    """Import an RDR2 drawable or drawable dictionary XML"""
    bl_idname = 'import_scene.blendr_rdr2_drawable_xml'
    bl_label = 'Import RDR2 Drawable XML'
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.xml'
    filter_glob: StringProperty(default='*.ydr.xml;*.ydd.xml;*.xml', options={'HIDDEN'})
    detail_level: EnumProperty(name='Detail Level', items=DETAIL_LEVELS, default='high')

    def execute(self, context):
        try:
            previous_collections = set(bpy.data.collections)
            previous_objects = set(bpy.data.objects)
            drawables = read_xml_file(self.filepath)
            count = import_drawables(context, drawables, self.detail_level)
        except (OSError, ValueError, TypeError, RuntimeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        warnings = [item['blendr_rdr2_skeleton_warning'] for item in set(bpy.data.collections) - previous_collections
                    if item.get('blendr_rdr2_skeleton_warning')]
        warnings.extend(item['blendr_rdr2_normal_warning'] for item in set(bpy.data.objects) - previous_objects
                        if item.get('blendr_rdr2_normal_warning'))
        warnings.extend(item['blendr_rdr2_skin_warning'] for item in set(bpy.data.objects) - previous_objects
                        if item.get('blendr_rdr2_skin_warning'))
        if warnings:
            self.report({'WARNING'}, ' '.join(warnings))
        self.report({'INFO'}, 'Imported {} drawable geometry parts'.format(count))
        return {'FINISHED'}


classes = (IMPORT_OT_rdr2_drawable_xml,)


#######################################################
def register():
    for cls in classes:
        bpy.utils.register_class(cls)


#######################################################
def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
