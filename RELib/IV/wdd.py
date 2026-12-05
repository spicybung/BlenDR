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

from . import resource as rh


#######################################################
def read_dictionary(resource, name='', lod=0):
    # gtaDrawable Dictionaries skip the ModelCollection selection
    # As such, for Windows Drawable Dictionaries, the WDR struct varies.
    
    # Here the dictionary holds pointers to drawables; each drawable selects its own detail level.
    from .wdr import DICTIONARY_LIMIT, VERTEX_LIMIT, TRIANGLE_LIMIT, get_drawable_name, read_drawable
    if resource.get('version') != 110:
        raise ValueError("This resource is not a supported IV drawable dictionary version.")
    system = resource['system_data']
    rh.read_bytes(system, 0, 0x20, "Drawable dictionary")
    hash_count = rh.read_u16(system, 0x14)
    hash_capacity = rh.read_u16(system, 0x16)
    drawable_count = rh.read_u16(system, 0x1C)
    drawable_capacity = rh.read_u16(system, 0x1E)
    if not 0 < hash_count == drawable_count <= DICTIONARY_LIMIT:
        raise ValueError("The IV drawable dictionary counts are invalid or disagree.")
    if hash_count > hash_capacity or drawable_count > drawable_capacity:
        raise ValueError("The IV drawable dictionary counts exceed their capacities.")
    # Hash and WDR arrays line up - one hash for each drawable
    hashes = rh.read_system_offset(system, 0x10, hash_count * 4, label="Drawable hashes")
    drawables = rh.read_system_offset(system, 0x18, drawable_count * 4, label="Drawable pointers")
    base_name = get_drawable_name(resource, name)
    results = []
    total_vertices = 0
    total_triangles = 0
    # Match each drawable pointer to the hash at the same index
    for index in range(drawable_count):
        name_hash = rh.read_u32(system, hashes + index * 4)
        offset = rh.read_system_offset(system, drawables + index * 4, 0x80, label="Dictionary drawable")
        drawable_name = f'{base_name}_{name_hash:08X}'
        drawable = read_drawable(resource, offset=offset, name=drawable_name, lod=lod,
                                 vertex_budget=VERTEX_LIMIT - total_vertices,
                                 triangle_budget=TRIANGLE_LIMIT - total_triangles)
        total_vertices += drawable['vertex_count']
        total_triangles += drawable['triangle_count']
        if total_vertices > VERTEX_LIMIT or total_triangles > TRIANGLE_LIMIT:
            raise ValueError("The IV drawable dictionary exceeds the supported mesh size.")
        drawable['name_hash'] = name_hash
        drawable['dictionary_index'] = index
        drawable['source_type'] = 'wdd'
        drawable['resource_kind'] = 'wdd'
        results.append(drawable)
    return results
