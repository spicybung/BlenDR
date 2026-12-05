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

# BlenDR - IV drawable geometry
# Copyright (C) 2024-2026 SpicyBung
# SPDX-License-Identifier: GPL-3.0-or-later


#######################################################
def split_geometry(geometry, vertex_limit=65535):
    # WDR indices are 16-bit, so give large meshes more than one part.
    if vertex_limit < 3 or vertex_limit > 65535:
        raise ValueError('The WDR vertex limit must be between 3 and 65535.')

    vertices = geometry['vertices']
    indices = geometry['indices']
    if not indices or len(indices) % 3:
        raise ValueError('The WDR geometry must have complete triangles.')
    if any(not isinstance(index, int) or index < 0 or index >= len(vertices) for index in indices):
        raise ValueError('A WDR triangle references an invalid vertex.')
    if len(vertices) <= vertex_limit:
        return [geometry]

    parts = []
    vertex_maps = []
    used = set()

    def add_part():
        part = dict(geometry)
        part['vertices'] = []
        part['indices'] = []
        part['loose_vertex_count'] = 0
        parts.append(part)
        vertex_maps.append({})

    add_part()
    for offset in range(0, len(indices), 3):
        face = indices[offset:offset + 3]
        vertex_map = vertex_maps[-1]
        missing = {index for index in face if index not in vertex_map}
        if len(parts[-1]['vertices']) + len(missing) > vertex_limit:
            add_part()
            vertex_map = vertex_maps[-1]
        part = parts[-1]
        for source_index in face:
            used.add(source_index)
            if source_index not in vertex_map:
                vertex_map[source_index] = len(part['vertices'])
                part['vertices'].append(vertices[source_index])
            part['indices'].append(vertex_map[source_index])

    # Keep loose vertices in the available space of the generated parts.
    part_index = 0
    for source_index, vertex in enumerate(vertices):
        if source_index in used:
            continue
        while part_index < len(parts) and len(parts[part_index]['vertices']) >= vertex_limit:
            part_index += 1
        if part_index == len(parts):
            raise ValueError('The loose WDR vertices do not fit into any part that has triangles.')
        parts[part_index]['vertices'].append(vertex)
        parts[part_index]['loose_vertex_count'] += 1

    return parts
