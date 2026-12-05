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

# BlenDR - IV material identity
# Copyright (C) 2024-2026 SpicyBung
# SPDX-License-Identifier: GPL-3.0-or-later

import hashlib
import json


#######################################################

def material_value(value):
    # Read socket values without keeping Blender property references.
    if isinstance(value, (str, bool, int, float)) or value is None:
        return value
    try:
        return tuple(material_value(item) for item in value)
    except TypeError:
        if hasattr(value, 'as_pointer'):
            return ('object', value.as_pointer())
        return repr(value)


#######################################################
def image_identity(image):
    # Compare the current packed bytes, not the image's stored digest.
    if image is None:
        return None
    if image.is_dirty:
        return ('edited', image.as_pointer())
    packed = image.packed_file
    if packed is None:
        return ('external', image.as_pointer())
    return ('packed', hashlib.sha256(bytes(packed.data)).digest(),
            tuple(image.size), image.colorspace_settings.name, image.alpha_mode)


#######################################################
def node_tree_identity(material):
    if not material.use_nodes or material.node_tree is None:
        return None
    tree = material.node_tree
    nodes = []
    for node in tree.nodes:
        inputs = tuple((socket.name, material_value(getattr(socket, 'default_value', None)))
                       for socket in node.inputs)
        image = image_identity(node.image) if node.type == 'TEX_IMAGE' else None
        texture_settings = tuple(getattr(node, name, None) for name in
                                 ('interpolation', 'projection', 'extension')) if image else None
        nodes.append((node.name, node.bl_idname, node.label, bool(node.mute), inputs,
                      image, texture_settings,
                      node.get('blendr_parameter_index'), node.get('blendr_texture_name')))
    links = sorted((link.from_node.name, link.from_socket.name,
                    link.to_node.name, link.to_socket.name) for link in tree.links)
    return tuple(sorted(nodes, key=lambda item: item[0])), tuple(links)


#######################################################
def source_material_identity(obj, material):
    # Reuse a source material only when its origin and current data agree.
    source = obj.get('blendr_source')
    name = obj.get('blendr_name')
    index = material.get('blendr_material_index')
    metadata = material.get('blendr_source_material')
    if not source or not name or index is None or not metadata:
        return ('material', material.as_pointer())
    if material.use_nodes and material.node_tree is not None:
        for node in material.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and node.image is not None and node.image.is_dirty:
                return ('material', material.as_pointer())
    try:
        description = json.dumps(json.loads(metadata), sort_keys=True, separators=(',', ':'))
        return ('source', str(source), str(name), int(obj.get('blendr_offset', 0)),
                int(index), description, material_value(material.diffuse_color),
                node_tree_identity(material))
    except (TypeError, ValueError, OverflowError):
        return ('material', material.as_pointer())
