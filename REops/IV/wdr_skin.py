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

# BlenDR - IV skin export
# Copyright (C) 2024-2026 SpicyBung
# SPDX-License-Identifier: GPL-3.0-or-later

import json

import bpy

from ...oFOps.IV.iv_export_geometry import collect_indexed_geometry
from ...oFOps.IV.iv_skeleton_export import bone_setting, make_skeleton
from ...oFOps.IV.iv_skeleton_import import create_skeleton


#######################################################

def source_skeleton_values(source, structure):
    if source.type != 'ARMATURE':
        raise ValueError('The selected skeleton source must be an armature.')
    original = source.get('blendr_skeleton_structure')
    if original is None:
        raise ValueError('The selected skeleton source has no imported IV skeleton data.')
    try:
        saved = json.loads(original)
        signature = int(source['blendr_skeleton_signature'])
        hierarchy_value = int(source['blendr_skeleton_hierarchy_value'])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError('The selected skeleton source has incomplete IV data.') from error
    if not 0 <= signature <= 0xFFFFFFFF or not 0 <= hierarchy_value <= 0xFFFFFFFF:
        raise ValueError('The selected skeleton source has invalid IV data.')
    description = make_skeleton(source)
    indices = description['index_by_name']
    ids = description['id_by_name']
    current = sorted([[indices[bone.name], ids[bone.name],
                       None if bone.parent is None else indices[bone.parent.name]]
                      for bone in source.data.bones], key=lambda item: item[0])
    if saved != structure or current != saved:
        raise ValueError('The selected skeleton source must have the same unchanged bone IDs, order and parents.')
    return signature, hierarchy_value


#######################################################
def prepare_skin_rig(rig):
    # Validate the rig and read its bone indices and IDs.
    description = make_skeleton(rig)
    if description['bone_count'] > 255:
        raise ValueError('A WDR skeleton supports at most 255 bones in this exporter')
    default_flags = 8 if description['bone_count'] == 1 else 14
    if int(rig.get('blendr_skeleton_flags_raw', default_flags)) & ~15:
        raise ValueError('The WDR skeleton has unsupported header flags')
    source_indices = description['index_by_name']
    ordered = []

    def visit(bone):
        ordered.append(bone)
        for child in bone.children:
            visit(child)

    roots = [bone for bone in rig.data.bones if bone.parent is None]
    visit(roots[0])
    # The native bone array needs each parent before its children. Keep the
    # original order where possible and change the indices only when needed.
    if any(bone.parent and source_indices[bone.parent.name] >= source_indices[bone.name]
           for bone in ordered):
        remaining = set(ordered)
        written = set()
        output_order = []
        while remaining:
            ready = sorted((bone for bone in remaining if bone.parent is None or bone.parent in written),
                           key=lambda bone: source_indices[bone.name])
            if not ready:
                raise ValueError('The armature has an invalid bone hierarchy')
            bone = ready[0]
            output_order.append(bone)
            written.add(bone)
            remaining.remove(bone)
        index_by_name = {bone.name: index for index, bone in enumerate(output_order)}
    else:
        index_by_name = dict(source_indices)
    old_to_new = {source_indices[name]: index for name, index in index_by_name.items()}
    bones = []
    for bone in ordered:
        if ('blendr_source_bone_flags_raw' in bone and
                (int(bone.get('blendr_bone_flags_raw', 0)) != int(bone['blendr_source_bone_flags_raw']) or
                 tuple(bone.get('blendr_bone_flag_counts', (0, 0, 0))) != tuple(bone['blendr_source_bone_flag_counts']))):
            raise ValueError('Bone {} has changed IV flags that cannot yet be exported.'.format(bone.name))
        local = bone.matrix_local.copy()
        if bone.parent:
            local = bone.parent.matrix_local.inverted() @ local
        position, rotation, scale = local.decompose()
        world_position, world_rotation, world_scale = bone.matrix_local.decompose()
        index = index_by_name[bone.name]
        mirror = bone_setting(bone, 'mirror', 'blendr_bone_mirror_index')
        if mirror is None:
            mirror = source_indices[bone.name]
        if mirror not in old_to_new:
            raise ValueError('Bone {} has an invalid mirror index'.format(bone.name))
        bones.append({
            'name': bone.name,
            'index': index,
            'id': description['id_by_name'][bone.name],
            'mirror': old_to_new[mirror],
            'parent_index': None if bone.parent is None else index_by_name[bone.parent.name],
            'offset': tuple(position),
            'quaternion': (rotation.x, rotation.y, rotation.z, rotation.w),
            'world_offset': tuple(world_position),
            'world_quaternion': (world_rotation.x, world_rotation.y, world_rotation.z, world_rotation.w),
            'euler': tuple(rotation.to_euler('XYZ')),
            'flags': str(bone.get('blendr_bone_flags', '')).split(),
            'fields': {field: ' '.join(str(value) for value in bone['blendr_bone_' + field])
                       for field in ('orient', 'sorient', 'transmin', 'transmax', 'rotmin', 'rotmax')
                       if 'blendr_bone_' + field in bone},
            'flags_raw': int(bone.get('blendr_bone_flags_raw', 0x80000)),
            'flag_counts': tuple(bone.get('blendr_bone_flag_counts', (0, 0, 0))),
        })
        # The orientation matches the current local rotation in IV models.
        bones[-1]['fields']['orient'] = ' '.join(str(value) for value in rotation.to_euler('XYZ'))
    structure = [[bone['index'], bone['id'], bone['parent_index']]
                 for bone in sorted(bones, key=lambda item: item['index'])]
    original = rig.get('blendr_skeleton_structure')
    settings = getattr(rig, 'blendr_wdr_object', None)
    source = settings.skeleton_source if settings is not None else None
    if source is not None:
        if source == rig:
            raise ValueError('Choose a different armature as the skeleton source.')
        signature, hierarchy_value = source_skeleton_values(source, structure)
    elif original is not None:
        try:
            if json.loads(original) != structure:
                raise ValueError('The bone IDs, order or parents changed; this IV skeleton cannot be exported yet.')
            signature = int(rig['blendr_skeleton_signature'])
            hierarchy_value = int(rig['blendr_skeleton_hierarchy_value'])
        except (KeyError, TypeError, json.JSONDecodeError) as error:
            raise ValueError('The IV skeleton metadata is incomplete. Reimport its source model.') from error
    elif structure == [[0, 0, None]]:
        # The same one-bone skeleton values occur in the supplied IV models.
        signature = 0x89715D04
        hierarchy_value = 1
    elif structure == [[0, 0, None], [1, 41922, 0]]:
        # Several supplied IV weapons use these two bone IDs and parents.
        signature = 0x34CB12BA
        hierarchy_value = 1
    else:
        raise ValueError('This armature needs an imported IV skeleton with unchanged bone IDs and parents.')
    lock_counts = tuple(sum(bone['flag_counts'][index] for bone in bones) for index in range(3))
    if any(value > 65535 for value in lock_counts):
        raise ValueError('The skeleton has too many locked bone settings.')
    return {'bones': bones, 'flags': [], 'index_by_name': index_by_name,
            'old_to_new': old_to_new,
            'signature': signature, 'hierarchy_value': hierarchy_value,
            'flags_raw': int(rig.get('blendr_skeleton_flags_raw', default_flags)),
            'lock_counts': lock_counts}


#######################################################

def create_export_rig(context, scene, prepared):
    rig = create_skeleton(context, scene.collection, 'WDR export skeleton', prepared)
    for bone in prepared['bones']:
        target = rig.data.bones[bone['name']]
        settings = target.blendr_wdr_bone
        settings.index = bone['index']
        settings.id = bone['id']
        settings.mirror = bone['mirror']
        target['blendr_bone_flags_raw'] = bone['flags_raw']
        target['blendr_bone_flag_counts'] = bone['flag_counts']
    rig['blendr_skeleton_flags_raw'] = prepared['flags_raw']
    rig['blendr_skeleton_lock_counts'] = prepared['lock_counts']
    return rig


#######################################################

def collect_rigid_geometry(context, obj, rig, include_tangents, material_uv_counts=None, material_tangents=None):
    # Write rigid mesh coordinates in the same space as the skeleton.
    if abs(rig.matrix_world.determinant()) < 1e-12:
        raise ValueError('The armature has a singular transform')
    temporary = obj.copy()
    try:
        temporary.parent = None
        for constraint in list(temporary.constraints):
            temporary.constraints.remove(constraint)
        for modifier in list(temporary.modifiers):
            temporary.modifiers.remove(modifier)
        temporary.animation_data_clear()
        context.scene.collection.objects.link(temporary)
        temporary.matrix_world = rig.matrix_world.inverted() @ obj.matrix_world
        context.view_layer.update()
        return collect_indexed_geometry(temporary, context.evaluated_depsgraph_get(),
                                        include_tangents=include_tangents,
                                        material_uv_counts=material_uv_counts, material_tangents=material_tangents)
    finally:
        bpy.data.objects.remove(temporary, do_unlink=True)
