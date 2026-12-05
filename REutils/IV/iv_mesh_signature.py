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

# BlenDR - IV mesh change checks
# Copyright (C) 2024-2026 SpicyBung
# SPDX-License-Identifier: GPL-3.0-or-later

import hashlib
import struct

from .. import mesh_attribute_domain


#######################################################

def tangent_layers(mesh):
    layers = getattr(mesh, 'attributes', None)
    if layers is None:
        layers = getattr(mesh, 'vertex_layers_float', None)
    if layers is None:
        return []
    result = [layers.get('blendr_tangents_{}'.format(index)) for index in range(4)]
    if any(layer is None or mesh_attribute_domain(getattr(layer, 'domain', 'POINT')) != 'POINT' for layer in result):
        return []
    return result


#######################################################

def mesh_tangent_input_hash(mesh):
    # Track only the mesh data that affects the tangent basis.
    digest = hashlib.sha256()
    digest.update(struct.pack('<IIII', len(mesh.vertices), len(mesh.polygons),
                              len(mesh.loops), len(mesh.uv_layers)))
    for vertex in mesh.vertices:
        digest.update(struct.pack('<3f', *vertex.co))
    for polygon in mesh.polygons:
        digest.update(struct.pack('<II?', polygon.loop_start, polygon.loop_total, polygon.use_smooth))
    if hasattr(mesh, 'calc_normals_split'):
        mesh.calc_normals_split()
    corner_normals = getattr(mesh, 'corner_normals', None)
    for loop in mesh.loops:
        digest.update(struct.pack('<I', loop.vertex_index))
        if corner_normals is not None and len(corner_normals) > loop.index:
            normal = corner_normals[loop.index].vector
        else:
            normal = loop.normal
        digest.update(struct.pack('<3f', *normal))
    for layer in mesh.uv_layers:
        for loop in layer.data:
            digest.update(struct.pack('<2f', *loop.uv))
    return digest.hexdigest()


#######################################################

def stamp_tangent_input_hash(mesh):
    # Keep a checksum, not another copy of the source mesh.
    if tangent_layers(mesh):
        mesh['blendr_tangent_input_hash'] = mesh_tangent_input_hash(mesh)
