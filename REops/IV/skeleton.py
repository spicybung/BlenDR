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

# BlenDR - IV skeleton import
# Copyright (C) 2024-2026 SpicyBung
# SPDX-License-Identifier: GPL-3.0-or-later

import json

from ...oFOps.IV.iv_skeleton_import import create_skeleton, attach_skin


#######################################################

def prepare_skeleton(source):
    bones = source['bones']
    ordered = []
    remaining = {bone['array_index']: bone for bone in bones}
    written = set()

    # Add parents first without changing the native bone indices.
    while remaining:
        ready = [bone for bone in remaining.values()
                 if bone['parent_array_index'] is None or bone['parent_array_index'] in written]
        if not ready:
            raise ValueError('The IV skeleton has an invalid parent chain.')
        for bone in sorted(ready, key=lambda item: item['array_index']):
            parent = bone['parent_array_index']
            if any(abs(component) > 1e-6 for component in bone['scale']):
                raise ValueError('Scaled IV skeleton bones are not supported yet.')
            quaternion = bone['rotation_quaternion']
            if sum(component * component for component in quaternion) < 1e-12:
                raise ValueError('An IV skeleton bone has a zero-length rotation.')
            ordered.append({
                'name': bone['name'],
                'index': bone['index'],
                'id': bone['id'],
                'mirror': bone['mirror'],
                'parent_index': None if parent is None else bones[parent]['index'],
                'offset': bone['local_offset'],
                'quaternion': quaternion,
                'flags': [],
                'fields': {name: ' '.join(str(component) for component in values)
                           for name, values in bone.get('extra_fields', {}).items()},
                'flags_raw': bone['flags'],
                'flag_counts': bone.get('flag_counts', (0, 0, 0)),
            })
            written.add(bone['array_index'])
            del remaining[bone['array_index']]
    return {'bones': ordered, 'flags': [], 'flags_raw': source['flags'],
            'lock_counts': source.get('lock_counts', (0, 0, 0))}


#######################################################

def create_native_skeleton(context, collection, name, source):
    skeleton = prepare_skeleton(source)
    rig = create_skeleton(context, collection, name, skeleton)
    rig['blendr_source_format'] = 'wdr'
    rig['blendr_skeleton_flags_raw'] = skeleton['flags_raw']
    rig['blendr_skeleton_lock_counts'] = skeleton['lock_counts']
    if 'signature' in source and 'hierarchy_value' in source:
        rig['blendr_skeleton_signature'] = int(source['signature'])
        rig['blendr_skeleton_hierarchy_value'] = int(source['hierarchy_value'])
        rig['blendr_skeleton_structure'] = json.dumps([
            [bone['index'], bone['id'], bone['parent_index']]
            for bone in sorted(skeleton['bones'], key=lambda item: item['index'])
        ], separators=(',', ':'))
    for bone in skeleton['bones']:
        target = rig.data.bones[bone['name']]
        target['blendr_bone_flags_raw'] = bone['flags_raw']
        target['blendr_bone_flag_counts'] = bone['flag_counts']
        target['blendr_source_bone_flags_raw'] = bone['flags_raw']
        target['blendr_source_bone_flag_counts'] = bone['flag_counts']
    return rig, skeleton


#######################################################

def attach_native_skin(obj, geometry, rig, skeleton):
    weights = geometry.get('blend_weights', [])
    if not weights:
        return
    palette = geometry.get('bone_palette', [])
    if not palette:
        raise ValueError('The IV skin has no bone palette.')
    mapped = []
    for vertex_indices, vertex_weights in zip(geometry.get('blend_indices', []), weights):
        if len(vertex_indices) != len(vertex_weights):
            raise ValueError('An IV vertex has mismatched bone indices and weights.')
        slots = []
        for index, weight in zip(vertex_indices, vertex_weights):
            if not weight:
                slots.append(0)
            elif not 0 <= index < len(palette):
                raise ValueError('An IV skin influence points outside the bone palette.')
            else:
                slots.append(palette[index])
        mapped.append(tuple(slots))
    attach_skin(obj, {'blend_weights': weights, 'blend_indices': mapped}, rig, skeleton)
