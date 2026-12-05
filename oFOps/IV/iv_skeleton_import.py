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

# BlenDR - IV OpenFormats skeleton import
# Copyright (C) 2024-2026 SpicyBung
# SPDX-License-Identifier: GPL-3.0-or-later

import bpy
from mathutils import Matrix, Quaternion, Vector


#######################################################
def create_skeleton(context, collection, name, skeleton):
    # Build each bone in armature space from its parent's rest transform.
    armature = bpy.data.armatures.new(name)
    obj = bpy.data.objects.new(name, armature)
    collection.objects.link(obj)
    selected = list(context.selected_objects)
    previous_active = context.view_layer.objects.active
    matrices = {}
    edit_bones = {}
    try:
        for item in selected:
            item.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode='EDIT')
        for bone in skeleton['bones']:
            x, y, z, w = bone['quaternion']
            rotation = Quaternion((w, x, y, z))
            rotation.normalize()
            local = Matrix.Translation(Vector(bone['offset'])) @ rotation.to_matrix().to_4x4()
            parent_index = bone['parent_index']
            world = matrices[parent_index] @ local if parent_index is not None else local
            edit_bone = armature.edit_bones.new(bone['name'])
            edit_bone.head = (0.0, 0.0, 0.0)
            edit_bone.tail = (0.0, 0.1, 0.0)
            edit_bone.matrix = world
            if parent_index is not None:
                edit_bone.parent = edit_bones[parent_index]
                edit_bone.use_connect = False
            matrices[bone['index']] = world
            edit_bones[bone['index']] = edit_bone
        bpy.ops.object.mode_set(mode='OBJECT')
        # Keep the source bone settings alongside the editable rest transforms.
        for source in skeleton['bones']:
            target = armature.bones[source['name']]
            target['blendr_bone_index'] = source['index']
            target['blendr_bone_id'] = source['id']
            target['blendr_bone_mirror_index'] = source['mirror']
            target['blendr_bone_flags'] = ' '.join(source['flags'])
            for field in ('orient', 'sorient', 'transmin', 'transmax', 'rotmin', 'rotmax'):
                value = source['fields'].get(field)
                if value is not None:
                    values = tuple(float(component) for component in value.split())
                    if len(values) != 3:
                        raise ValueError('Bone {} has invalid {} values.'.format(source['name'], field))
                    target['blendr_bone_' + field] = values
        obj['blendr_skeleton_flags'] = ' '.join(skeleton['flags'])
        obj['blendr_source_format'] = 'skel'
        return obj
    except Exception:
        if obj.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.data.objects.remove(obj, do_unlink=True)
        if armature.users == 0:
            bpy.data.armatures.remove(armature)
        raise
    finally:
        for item in context.selected_objects:
            item.select_set(False)
        for item in selected:
            if item.name in context.view_layer.objects:
                item.select_set(True)
        if previous_active and previous_active.name in context.view_layer.objects:
            context.view_layer.objects.active = previous_active


#######################################################
def attach_skin(obj, geometry, rig, skeleton):
    weights = geometry.get('blend_weights', [])
    indices = geometry.get('blend_indices', [])
    if not weights:
        return
    if len(weights) != len(obj.data.vertices) or len(indices) != len(weights):
        raise ValueError('The skin data does not match the mesh vertex count.')
    groups = {}
    for bone in skeleton['bones']:
        groups[bone['index']] = obj.vertex_groups.new(name=bone['name'])

    # Blender stores one weight per bone, so combine repeated source slots.
    unweighted = 0
    for vertex_index, (bone_indices, bone_weights) in enumerate(zip(indices, weights)):
        combined = {}
        for index, weight in zip(bone_indices, bone_weights):
            if weight < 0 or weight > 1:
                raise ValueError('Vertex {} has an invalid skin weight.'.format(vertex_index))
            if weight == 0:
                continue
            if index not in groups:
                raise ValueError('Vertex {} references missing bone {}.'.format(vertex_index, index))
            combined[index] = combined.get(index, 0.0) + weight
        if not combined:
            unweighted += 1
        if any(weight > 1.000001 for weight in combined.values()):
            raise ValueError('Vertex {} has invalid combined skin weights.'.format(vertex_index))
        for index, weight in combined.items():
            groups[index].add([vertex_index], min(weight, 1.0), 'REPLACE')
    modifier = obj.modifiers.new(name='Armature', type='ARMATURE')
    modifier.object = rig
    obj['blendr_unweighted_vertex_count'] = unweighted
