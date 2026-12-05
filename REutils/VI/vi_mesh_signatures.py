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

import hashlib
import struct


#######################################################
def mesh_geometry_signature(mesh):
    # Keep the positions, face order, and material slots in the signature
    digest = hashlib.sha256()
    digest.update(b'BlenDR VI geometry 1\0')
    digest.update(struct.pack('<II', len(mesh.vertices), len(mesh.polygons)))
    for vertex in mesh.vertices:
        digest.update(struct.pack('<3f', *vertex.co))
    for polygon in mesh.polygons:
        digest.update(struct.pack('<II', len(polygon.vertices), polygon.material_index))
        for vertex_index in polygon.vertices:
            digest.update(struct.pack('<I', vertex_index))
    return digest.hexdigest()


#######################################################
def stamp_geometry_signature(mesh):
    signature = mesh_geometry_signature(mesh)
    mesh['blendr_vi_geometry_signature'] = signature
    return signature


#######################################################
def geometry_matches_source(mesh):
    signature = mesh.get('blendr_vi_geometry_signature')
    return bool(signature) and mesh_geometry_signature(mesh) == signature
